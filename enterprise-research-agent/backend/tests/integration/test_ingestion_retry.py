from __future__ import annotations

import hashlib
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from rq.registry import ScheduledJobRegistry
from rq.timeouts import TimerDeathPenalty
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.models import Collection, Document, DocumentStatus, User
from app.models.document import EMBEDDING_DIM, Chunk
from workers import queue as queue_module
from workers.ingestion import tasks
from workers.ingestion.tasks import EmbeddedChunk, process_document

pytestmark = pytest.mark.integration


@pytest.fixture
def factory(migrated_engine: Any, monkeypatch: pytest.MonkeyPatch) -> sessionmaker[Session]:
    maker = sessionmaker(bind=migrated_engine, expire_on_commit=False)
    monkeypatch.setattr(tasks, "get_sessionmaker", lambda: maker)
    return maker


@pytest.fixture
def make_document(factory: sessionmaker[Session], tmp_path: Path):
    def _make(status: DocumentStatus = DocumentStatus.QUEUED, attempts: int = 0) -> str:
        pdf = tmp_path / f"{uuid.uuid4().hex}.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        with factory() as db:
            user = User(email=f"{uuid.uuid4().hex[:8]}@example.com", password_hash=uuid.uuid4().hex)
            db.add(user)
            db.flush()
            collection = Collection(owner_id=user.id, name="Retry")
            db.add(collection)
            db.flush()
            doc = Document(
                owner_id=user.id,
                collection_id=collection.id,
                filename="a.pdf",
                content_type="application/pdf",
                size_bytes=8,
                sha256=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
                storage_path=str(pdf),
                status=status,
                attempts=attempts,
            )
            db.add(doc)
            db.commit()
            return str(doc.id)

    return _make


def _rq(monkeypatch: pytest.MonkeyPatch, retries_left: int | None) -> None:
    job = (
        None
        if retries_left is None
        else SimpleNamespace(
            should_retry=retries_left > 0,
            meta={},
        )
    )
    monkeypatch.setattr(tasks, "get_current_job", lambda: job)


def _set_step_timings(
    timings: dict[str, float] | None,
    *,
    completed: tuple[str, ...],
    current_step: str | None = None,
) -> None:
    if timings is None:
        return

    step_ids = {
        "parse": 1.0,
        "chunk": 2.0,
        "embed": 3.0,
        "persist": 4.0,
    }

    for name in completed:
        timings[f"_{name}_completed"] = 1.0
        timings[f"{name}_seconds"] = 0.001

    if current_step is not None:
        timings["_current_step"] = step_ids[current_step]
        timings[f"{current_step}_seconds"] = 0.002


def _assert_step_metrics(
    document: Document,
    expected: list[tuple[str, str]],
) -> None:
    actual = [(step["name"], step["status"]) for step in document.steps]

    assert actual == expected

    assert all(
        isinstance(step["duration_ms"], int) and step["duration_ms"] >= 0 for step in document.steps
    )


def _fail_with(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def boom(
        path: str,
        content_type: str,
        timings: dict[str, float] | None = None,
    ) -> list[EmbeddedChunk]:
        if isinstance(error, FileNotFoundError):
            _set_step_timings(
                timings,
                completed=(),
                current_step="parse",
            )
        elif isinstance(error, ValueError):
            _set_step_timings(
                timings,
                completed=("parse",),
                current_step="chunk",
            )
        else:
            _set_step_timings(
                timings,
                completed=("parse", "chunk"),
                current_step="embed",
            )

        time.sleep(0.01)
        raise error

    monkeypatch.setattr(tasks, "process_file", boom)


def _succeed_with(
    monkeypatch: pytest.MonkeyPatch,
    chunks: list[EmbeddedChunk],
) -> None:
    def succeed(
        path: str,
        content_type: str,
        timings: dict[str, float] | None = None,
    ) -> list[EmbeddedChunk]:
        _set_step_timings(
            timings,
            completed=("parse", "chunk", "embed"),
        )
        time.sleep(0.01)
        return chunks

    monkeypatch.setattr(tasks, "process_file", succeed)


def _row(factory: sessionmaker[Session], doc_id: str) -> tuple[DocumentStatus, int, str | None]:
    with factory() as db:
        doc = db.get(Document, uuid.UUID(doc_id))
        return doc.status, doc.attempts, doc.error


def test_retryable_error_with_retries_left_requeues_and_raises(
    factory, make_document, monkeypatch
) -> None:
    doc_id = make_document()
    _rq(monkeypatch, retries_left=2)
    _fail_with(monkeypatch, ConnectionError("embedding service down"))
    with pytest.raises(ConnectionError):
        process_document(doc_id)
    assert _row(factory, doc_id) == (
        DocumentStatus.QUEUED,
        1,
        "Processing failed temporarily and will be retried.",
    )


def test_last_attempt_marks_failed_without_raising(factory, make_document, monkeypatch) -> None:
    doc_id = make_document(attempts=2)
    _rq(monkeypatch, retries_left=1)
    _fail_with(monkeypatch, ConnectionError("embedding service down"))
    process_document(doc_id)
    assert _row(factory, doc_id) == (
        DocumentStatus.FAILED,
        3,
        "Processing failed because of an internal error.",
    )


@pytest.mark.parametrize("retries_left", [None, 0])
def test_no_rq_retry_left_marks_failed(factory, make_document, monkeypatch, retries_left) -> None:
    doc_id = make_document()
    _rq(monkeypatch, retries_left=retries_left)
    _fail_with(monkeypatch, ConnectionError("down"))
    process_document(doc_id)
    assert _row(factory, doc_id)[:2] == (DocumentStatus.FAILED, 1)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            tasks.UnprocessableDocumentError("No extractable text found in the document."),
            "No extractable text found in the document.",
        ),
        (
            FileNotFoundError("Document file not found: /srv/era/uploads/9f2c.pdf"),
            "The uploaded file is no longer available.",
        ),
        (
            ValueError("xref table at offset 18213 is broken"),
            "The document could not be processed.",
        ),
    ],
)
def test_permanent_error_fails_on_first_attempt_with_a_safe_message(
    factory, make_document, monkeypatch, error, expected
) -> None:
    doc_id = make_document()
    _rq(monkeypatch, retries_left=2)
    _fail_with(monkeypatch, error)
    process_document(doc_id)
    assert _row(factory, doc_id) == (DocumentStatus.FAILED, 1, expected)


def test_retry_after_requeue_succeeds_and_clears_error(
    factory,
    make_document,
    monkeypatch,
) -> None:
    doc_id = make_document()
    _rq(monkeypatch, retries_left=2)
    _fail_with(monkeypatch, ConnectionError("down"))

    with pytest.raises(ConnectionError):
        process_document(doc_id)

    # Verify metrics from the failed attempt.
    with factory() as db:
        document = db.get(Document, uuid.UUID(doc_id))
        assert document is not None

        assert document.status == DocumentStatus.QUEUED
        assert document.processing_ms > 0

        first_processing_ms = document.processing_ms

        _assert_step_metrics(
            document,
            [
                ("parse", "completed"),
                ("chunk", "completed"),
                ("embed", "failed"),
            ],
        )

    # Retry successfully.
    chunk = EmbeddedChunk(
        0,
        "AC-2 account management",
        1,
        None,
        [0.0] * EMBEDDING_DIM,
    )
    _succeed_with(monkeypatch, [chunk])

    process_document(doc_id)

    with factory() as db:
        document = db.get(Document, uuid.UUID(doc_id))
        assert document is not None

        assert document.status == DocumentStatus.READY
        assert document.attempts == 2
        assert document.error is None

        # Processing time must accumulate across both attempts.
        assert document.processing_ms > first_processing_ms

        _assert_step_metrics(
            document,
            [
                ("parse", "completed"),
                ("chunk", "completed"),
                ("embed", "completed"),
                ("persist", "completed"),
            ],
        )

        count = db.scalar(select(func.count()).where(Chunk.document_id == uuid.UUID(doc_id)))

    assert count == 1


@pytest.mark.parametrize(
    "status", [DocumentStatus.PROCESSING, DocumentStatus.READY, DocumentStatus.FAILED]
)
def test_only_queued_documents_are_claimed(factory, make_document, monkeypatch, status) -> None:
    doc_id = make_document(status=status, attempts=1)
    _rq(monkeypatch, retries_left=2)
    _fail_with(monkeypatch, AssertionError("must not run"))
    process_document(doc_id)
    assert _row(factory, doc_id) == (status, 1, None)


def test_queued_document_over_attempt_budget_is_failed(factory, make_document, monkeypatch) -> None:
    doc_id = make_document(attempts=3)
    _rq(monkeypatch, retries_left=2)
    _fail_with(monkeypatch, AssertionError("must not run"))
    process_document(doc_id)
    assert _row(factory, doc_id) == (
        DocumentStatus.FAILED,
        3,
        "Ingestion did not finish after 3 attempts.",
    )


def test_superseded_claim_does_not_overwrite_newer_attempt(
    factory, make_document, monkeypatch
) -> None:
    doc_id = make_document()
    _rq(monkeypatch, retries_left=2)

    def reclaimed_meanwhile(
        path: str,
        content_type: str,
        timings: dict[str, float] | None = None,
    ) -> list[EmbeddedChunk]:
        with factory() as db:
            db.execute(update(Document).where(Document.id == uuid.UUID(doc_id)).values(attempts=2))
            db.commit()
        return [EmbeddedChunk(0, "late result", 1, None, [0.0] * EMBEDDING_DIM)]

    monkeypatch.setattr(tasks, "process_file", reclaimed_meanwhile)
    process_document(doc_id)
    assert _row(factory, doc_id) == (DocumentStatus.PROCESSING, 2, None)
    with factory() as db:
        count = db.scalar(select(func.count()).where(Chunk.document_id == uuid.UUID(doc_id)))
    assert count == 0


@pytest.fixture
def rq_queue(monkeypatch: pytest.MonkeyPatch):
    connection = Redis.from_url(get_settings().redis_url)
    queue = Queue(f"s313-ingestion-{uuid.uuid4().hex}", connection=connection)
    monkeypatch.setattr(queue_module, "get_redis", lambda: connection)
    monkeypatch.setattr(queue_module, "Queue", lambda *args, **kwargs: queue)
    yield queue
    queue.delete(delete_jobs=True)
    connection.close()


@pytest.mark.parametrize(
    ("failures", "expected"), [(2, DocumentStatus.READY), (3, DocumentStatus.FAILED)]
)
def test_rq_retries_ingestion_at_most_twice(
    factory, make_document, monkeypatch, rq_queue, failures, expected
) -> None:
    doc_id, calls = make_document(), []
    chunk = EmbeddedChunk(0, "AC-2 account management", 1, None, [0.0] * EMBEDDING_DIM)

    def flaky(path: str, content_type: str, timings=None) -> list[EmbeddedChunk]:
        calls.append(path)
        if len(calls) <= failures:
            raise ConnectionError("embedding service down")
        return [chunk]

    monkeypatch.setattr(tasks, "process_file", flaky)
    queue_module.enqueue("ingestion", process_document, doc_id, job_id=doc_id)
    registry = ScheduledJobRegistry(queue=rq_queue)
    for _ in range(4):
        worker = SimpleWorker([rq_queue], connection=rq_queue.connection)
        worker.death_penalty_class = TimerDeathPenalty
        worker.work(burst=True, logging_level="WARNING")
        if doc_id in registry.get_job_ids():
            registry.remove(doc_id)
            rq_queue.enqueue_job(rq_queue.fetch_job(doc_id))

    assert len(calls) == 3
    assert _row(factory, doc_id)[:2] == (expected, 3)
    assert rq_queue.fetch_job(doc_id).get_status().value == "finished"
    rq_queue.fetch_job(doc_id).delete()
