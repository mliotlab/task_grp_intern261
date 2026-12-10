"""Integration tests for PDF and Markdown ingestion through API, Redis/RQ, and PostgreSQL."""

from __future__ import annotations

import contextlib
import io
import json
import logging
import math
import secrets
import uuid
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest
from docx import Document as WordDocument
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue, SimpleWorker
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq.timeouts import TimerDeathPenalty
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.api.v1.documents as documents_router
from app.core.config import get_settings
from app.core.logging import JsonFormatter, job_id_var, request_id_var
from app.models import Chunk, Document, DocumentStatus
from app.models.document import EMBEDDING_DIM
from workers.ingestion import tasks
from workers.queue import get_redis

pytestmark = pytest.mark.integration

INGEST_PATH = "workers.ingestion.tasks.process_document"


def _make_markdown(marker: str) -> bytes:
    intro = "Introduction content for ingestion testing. " * 60
    architecture = "Architecture content for ingestion testing. " * 60

    content = f"""# Introduction

{marker} INTRODUCTION

{intro}

## Architecture

{marker} ARCHITECTURE

{architecture}
"""
    return content.encode("utf-8")


def _make_pdf(marker: str) -> bytes:
    """Create a two-page PDF whose page markers survive parsing and chunking."""
    with pymupdf.open() as pdf:
        for page_number in (1, 2):
            page = pdf.new_page()
            for row in range(18):
                page.insert_text(
                    (54, 60 + row * 28),
                    (
                        f"{marker} PAGE={page_number} ROW={row:02d}: "
                        "This text verifies PDF extraction, chunk persistence, "
                        "and source-page metadata preservation."
                    ),
                    fontsize=9,
                )
        return pdf.tobytes()


def _register_and_login(client: TestClient) -> dict[str, str]:
    """Create an isolated test account and return its bearer header."""
    run_id = uuid.uuid4().hex
    email = f"era41-{run_id}@example.com"
    password = secrets.token_urlsafe(18)

    register = client.post(
        "/v1/auth/register",
        json={"email": email, "password": password},
    )
    assert register.status_code == 201, register.text

    login = client.post(
        "/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text

    token = login.json().get("access_token")
    assert isinstance(token, str) and token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def ingestion_factory(
    migrated_engine: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> sessionmaker[Session]:
    """Make the actual RQ task use the same isolated DB as the API test client."""
    factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
    monkeypatch.setattr(tasks, "get_sessionmaker", lambda: factory)
    return factory


@pytest.fixture
def ingestion_upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep uploaded documents inside pytest's temporary directory."""
    real_settings = get_settings()
    upload_dir = tmp_path / "uploads"
    test_settings = SimpleNamespace(
        upload_dir=upload_dir,
        max_upload_mb=real_settings.max_upload_mb,
    )
    monkeypatch.setattr(documents_router, "get_settings", lambda: test_settings)
    return upload_dir


@pytest.fixture
def ingestion_redis() -> Iterator[tuple[Redis, list[str]]]:
    """Use the configured Redis service and remove this test's RQ job afterward."""
    connection = get_redis()
    used_job_ids: list[str] = []
    yield connection, used_job_ids

    for job_id in used_job_ids:
        with contextlib.suppress(NoSuchJobError):
            Job.fetch(job_id, connection=connection).delete()
        connection.lrem("rq:queue:ingestion", 0, job_id)


def test_ingestion_persists_chunks_with_pages(
    db_client: Any,
    ingestion_factory: sessionmaker[Session],
    ingestion_upload_dir: Path,
    ingestion_redis: tuple[Any, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upload a generated PDF, execute its real RQ task, and verify persisted chunks."""
    connection, used_job_ids = ingestion_redis

    # Keep the real PDF parser, chunker, RQ task, and PostgreSQL persistence, but
    # avoid downloading/running a multi-GB embedding model in the pytest job.
    def fake_embed_chunks(
        texts: list[str],
        timings: dict[str, float] | None = None,
    ) -> list[list[float]]:
        return [[float(index + 1) / 1000.0] * EMBEDDING_DIM for index, _ in enumerate(texts)]

    monkeypatch.setattr(tasks, "embed_chunks", fake_embed_chunks)

    headers = _register_and_login(db_client)
    run_id = uuid.uuid4().hex[:12]
    marker = f"ERA-41-{run_id}"
    filename = f"era-41-{run_id}.pdf"

    collection_response = db_client.post(
        "/v1/collections",
        headers=headers,
        json={"name": f"ERA-41 ingestion {run_id}"},
    )
    assert collection_response.status_code == 201, collection_response.text
    collection_id = collection_response.json()["id"]

    upload_response = db_client.post(
        f"/v1/collections/{collection_id}/documents",
        headers=headers,
        files={"file": (filename, _make_pdf(marker), "application/pdf")},
    )
    assert upload_response.status_code == 202, upload_response.text
    uploaded = upload_response.json()
    document_id = uploaded["id"]
    used_job_ids.append(document_id)
    assert uploaded["collection_id"] == collection_id
    assert uploaded["status"] == DocumentStatus.QUEUED.value

    job = Job.fetch(document_id, connection=connection)
    assert job.origin == "ingestion"
    assert job.func_name == INGEST_PATH
    assert job.args == (document_id,)

    queue = Queue("ingestion", connection=connection)
    worker = SimpleWorker([queue], connection=connection)
    worker.death_penalty_class = TimerDeathPenalty
    worker.work(burst=True, logging_level="INFO")
    rq_status = job.get_status(refresh=True)

    with ingestion_factory() as db:
        document = db.get(Document, uuid.UUID(document_id))
        assert document is not None

    assert getattr(rq_status, "value", rq_status) == "finished", job.exc_info

    document_uuid = uuid.UUID(document_id)
    with ingestion_factory() as db:
        document = db.get(Document, document_uuid)
        assert document is not None
        assert document.status == DocumentStatus.READY
        _assert_ingestion_metrics(document)
        assert document.attempts == 1
        assert document.error is None
        assert document.storage_path
        storage_path = Path(document.storage_path).resolve()
        upload_dir = ingestion_upload_dir.resolve()
        assert storage_path.is_relative_to(upload_dir), (
            f"Expected storage_path under {upload_dir}, got {storage_path}."
        )
        assert storage_path.is_file()

        chunks = db.scalars(
            select(Chunk).where(Chunk.document_id == document_uuid).order_by(Chunk.ordinal)
        ).all()

        assert chunks, "The ingestion worker did not persist any chunks."
        ordinals = [chunk.ordinal for chunk in chunks]
        assert ordinals == list(range(len(chunks)))

        pages: set[int] = set()
        chunk_texts: list[str] = []
        for chunk in chunks:
            assert chunk.text and chunk.text.strip()
            assert chunk.page is not None
            pages.add(int(chunk.page))
            chunk_texts.append(chunk.text)

            assert chunk.embedding is not None
            vector = [float(value) for value in chunk.embedding]
            assert len(vector) == EMBEDDING_DIM
            assert all(math.isfinite(value) for value in vector)

        assert pages == {1, 2}
        combined_text = "\n".join(chunk_texts)
        assert marker in combined_text
        for page_number in (1, 2):
            assert any(
                chunk.page == page_number and f"PAGE={page_number}" in chunk.text
                for chunk in chunks
            ), f"Page {page_number} marker was not preserved in its chunks."


def test_markdown_ingestion_persists_chunks_with_sections(
    db_client: Any,
    ingestion_factory: sessionmaker[Session],
    ingestion_upload_dir: Path,
    ingestion_redis: tuple[Any, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upload Markdown, execute its RQ task, and verify persisted chunks."""
    connection, used_job_ids = ingestion_redis

    def fake_embed_chunks(
        texts: list[str],
        timings: dict[str, float] | None = None,
    ) -> list[list[float]]:
        return [[float(index + 1) / 1000.0] * EMBEDDING_DIM for index, _ in enumerate(texts)]

    monkeypatch.setattr(tasks, "embed_chunks", fake_embed_chunks)

    headers = _register_and_login(db_client)
    run_id = uuid.uuid4().hex[:12]
    marker = f"ERA-60A-{run_id}"
    filename = f"era-60a-{run_id}.md"

    collection_response = db_client.post(
        "/v1/collections",
        headers=headers,
        json={"name": f"ERA-60A ingestion {run_id}"},
    )
    assert collection_response.status_code == 201, collection_response.text
    collection_id = collection_response.json()["id"]

    upload_response = db_client.post(
        f"/v1/collections/{collection_id}/documents",
        headers=headers,
        files={
            "file": (
                filename,
                _make_markdown(marker),
                "text/markdown",
            )
        },
    )
    assert upload_response.status_code == 202, upload_response.text

    uploaded = upload_response.json()
    document_id = uploaded["id"]
    used_job_ids.append(document_id)

    assert uploaded["collection_id"] == collection_id
    assert uploaded["status"] == DocumentStatus.QUEUED.value

    job = Job.fetch(document_id, connection=connection)
    assert job.origin == "ingestion"
    assert job.func_name == INGEST_PATH
    assert job.args == (document_id,)

    queue = Queue("ingestion", connection=connection)
    worker = SimpleWorker([queue], connection=connection)
    worker.death_penalty_class = TimerDeathPenalty

    worker.work(burst=True, logging_level="INFO")
    rq_status = job.get_status(refresh=True)

    with ingestion_factory() as db:
        document = db.get(Document, uuid.UUID(document_id))
        assert document is not None

    assert getattr(rq_status, "value", rq_status) == "finished", job.exc_info

    document_uuid = uuid.UUID(document_id)

    with ingestion_factory() as db:
        document = db.get(Document, document_uuid)

        assert document is not None
        assert document.status == DocumentStatus.READY
        _assert_ingestion_metrics(document)
        assert document.attempts == 1
        assert document.error is None
        assert document.content_type == "text/markdown"

        storage_path = Path(document.storage_path).resolve()
        upload_dir = ingestion_upload_dir.resolve()

        assert storage_path.is_relative_to(upload_dir)
        assert storage_path.suffix == ".md"
        assert storage_path.is_file()

        chunks = db.scalars(
            select(Chunk).where(Chunk.document_id == document_uuid).order_by(Chunk.ordinal)
        ).all()

        assert chunks, "The ingestion worker did not persist any chunks."

        ordinals = [chunk.ordinal for chunk in chunks]
        assert ordinals == list(range(len(chunks)))

        sections = {chunk.section for chunk in chunks}
        assert sections == {
            "Introduction",
            "Introduction > Architecture",
        }

        for chunk in chunks:
            assert chunk.text and chunk.text.strip()
            assert chunk.page is None

            assert chunk.embedding is not None
            vector = [float(value) for value in chunk.embedding]
            assert len(vector) == EMBEDDING_DIM
            assert all(math.isfinite(value) for value in vector)

        chunks_by_section = {
            section: "\n".join(chunk.text for chunk in chunks if chunk.section == section)
            for section in sections
        }

        introduction_text = chunks_by_section["Introduction"]
        architecture_text = chunks_by_section["Introduction > Architecture"]

        assert marker in introduction_text
        assert "INTRODUCTION" in introduction_text
        assert "ARCHITECTURE" not in introduction_text

        assert marker in architecture_text
        assert "ARCHITECTURE" in architecture_text


def _make_docx(marker: str) -> bytes:
    """Create a DOCX with multiple heading levels for ingestion testing."""
    document = WordDocument()

    document.add_heading("Introduction", level=1)
    document.add_paragraph(
        f"{marker} INTRODUCTION " + "Introduction content for ingestion testing. " * 60
    )

    document.add_heading("Architecture", level=2)
    document.add_paragraph(
        f"{marker} ARCHITECTURE " + "Architecture content for ingestion testing. " * 60
    )

    buffer = BytesIO()
    document.save(buffer)

    return buffer.getvalue()


def test_docx_ingestion_persists_chunks_with_sections(
    db_client: Any,
    ingestion_factory: sessionmaker[Session],
    ingestion_upload_dir: Path,
    ingestion_redis: tuple[Any, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upload DOCX, execute RQ task, and verify persisted chunks."""
    connection, used_job_ids = ingestion_redis

    def fake_embed_chunks(
        texts: list[str],
        timings: dict[str, float] | None = None,
    ) -> list[list[float]]:
        return [[float(index + 1) / 1000.0] * EMBEDDING_DIM for index, _ in enumerate(texts)]

    monkeypatch.setattr(tasks, "embed_chunks", fake_embed_chunks)

    headers = _register_and_login(db_client)
    run_id = uuid.uuid4().hex[:12]
    marker = f"ERA-60B-{run_id}"
    filename = f"era-60b-{run_id}.docx"

    collection_response = db_client.post(
        "/v1/collections",
        headers=headers,
        json={"name": f"ERA-60B ingestion {run_id}"},
    )
    assert collection_response.status_code == 201, collection_response.text

    collection_id = collection_response.json()["id"]

    upload_response = db_client.post(
        f"/v1/collections/{collection_id}/documents",
        headers=headers,
        files={
            "file": (
                filename,
                _make_docx(marker),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert upload_response.status_code == 202, upload_response.text

    uploaded = upload_response.json()
    document_id = uploaded["id"]
    used_job_ids.append(document_id)

    assert uploaded["collection_id"] == collection_id
    assert uploaded["status"] == DocumentStatus.QUEUED.value

    job = Job.fetch(document_id, connection=connection)

    assert job.origin == "ingestion"
    assert job.func_name == INGEST_PATH
    assert job.args == (document_id,)

    queue = Queue("ingestion", connection=connection)
    worker = SimpleWorker([queue], connection=connection)
    worker.death_penalty_class = TimerDeathPenalty

    worker.work(burst=True, logging_level="INFO")
    rq_status = job.get_status(refresh=True)

    assert getattr(rq_status, "value", rq_status) == "finished", job.exc_info

    document_uuid = uuid.UUID(document_id)

    with ingestion_factory() as db:
        document = db.get(Document, document_uuid)

        assert document is not None
        assert document.status == DocumentStatus.READY
        _assert_ingestion_metrics(document)
        assert document.attempts == 1
        assert document.error is None
        assert document.content_type == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )

        storage_path = Path(document.storage_path).resolve()
        upload_dir = ingestion_upload_dir.resolve()

        assert storage_path.is_relative_to(upload_dir)
        assert storage_path.suffix == ".docx"
        assert storage_path.is_file()

        chunks = db.scalars(
            select(Chunk).where(Chunk.document_id == document_uuid).order_by(Chunk.ordinal)
        ).all()

        assert chunks, "The ingestion worker did not persist any chunks."

        assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))

        sections = {chunk.section for chunk in chunks}

        assert sections == {
            "Introduction",
            "Introduction > Architecture",
        }

        for chunk in chunks:
            assert chunk.text and chunk.text.strip()
            assert chunk.page is None

            assert chunk.embedding is not None

            vector = [float(value) for value in chunk.embedding]

            assert len(vector) == EMBEDDING_DIM
            assert all(math.isfinite(value) for value in vector)

        chunks_by_section = {
            section: "\n".join(chunk.text for chunk in chunks if chunk.section == section)
            for section in sections
        }

        introduction_text = chunks_by_section["Introduction"]
        architecture_text = chunks_by_section["Introduction > Architecture"]

        assert marker in introduction_text
        assert "INTRODUCTION" in introduction_text
        assert "ARCHITECTURE" not in introduction_text

        assert marker in architecture_text
        assert "ARCHITECTURE" in architecture_text
        assert "INTRODUCTION" not in architecture_text


def test_upload_request_id_reaches_worker_logs_and_context_resets_between_jobs(
    db_client: Any,
    ingestion_factory: sessionmaker[Session],
    ingestion_upload_dir: Path,
    ingestion_redis: tuple[Any, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify request ID propagation, JSON logs, and context cleanup across RQ jobs."""
    connection, used_job_ids = ingestion_redis

    def fake_embed_chunks(
        texts: list[str],
        timings: dict[str, float] | None = None,
    ) -> list[list[float]]:
        return [[float(index + 1) / 1000.0] * EMBEDDING_DIM for index, _ in enumerate(texts)]

    monkeypatch.setattr(tasks, "embed_chunks", fake_embed_chunks)

    headers = _register_and_login(db_client)
    run_id = uuid.uuid4().hex[:12]

    collection_response = db_client.post(
        "/v1/collections",
        headers=headers,
        json={"name": f"ERA-83A request tracing {run_id}"},
    )
    assert collection_response.status_code == 201, collection_response.text
    collection_id = collection_response.json()["id"]

    request_ids = [
        "era-83a-request-first",
        "era-83a-request-second",
    ]
    document_ids: list[str] = []

    for index, request_id in enumerate(request_ids):
        response = db_client.post(
            f"/v1/collections/{collection_id}/documents",
            headers={
                **headers,
                "X-Request-ID": request_id,
            },
            files={
                "file": (
                    f"era-83a-{run_id}-{index}.pdf",
                    _make_pdf(f"ERA-83A-{run_id}-{index}"),
                    "application/pdf",
                )
            },
        )

        assert response.status_code == 202, response.text
        assert response.headers["X-Request-ID"] == request_id

        document_id = response.json()["id"]
        document_ids.append(document_id)
        used_job_ids.append(document_id)

        job = Job.fetch(document_id, connection=connection)

        assert job.origin == "ingestion"
        assert job.args == (document_id,)
        assert job.meta["request_id"] == request_id

    # The second job intentionally has no request_id.
    # It must not inherit the first job's context.
    second_job = Job.fetch(document_ids[1], connection=connection)
    second_job.meta = {}
    second_job.save_meta()

    assert Job.fetch(document_ids[1], connection=connection).meta == {}

    assert request_id_var.get() is None
    assert job_id_var.get() is None

    # Observe context immediately after each real ingestion entrypoint returns.
    original_process_document = tasks.process_document
    context_after_jobs: dict[str, tuple[str | None, str | None]] = {}

    def observe_context_after_job(
        document_id: str,
        timings: dict[str, float] | None = None,
    ) -> None:
        try:
            original_process_document(document_id, timings)
        finally:
            if document_id in document_ids:
                context_after_jobs[document_id] = (
                    request_id_var.get(),
                    job_id_var.get(),
                )

    monkeypatch.setattr(tasks, "process_document", observe_context_after_job)

    # Capture actual worker JSON logs using the production formatter.
    log_stream = io.StringIO()
    json_handler = logging.StreamHandler(log_stream)
    json_handler.setFormatter(JsonFormatter())

    root_logger = logging.getLogger()
    previous_level = root_logger.level
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(json_handler)

    try:
        queue = Queue("ingestion", connection=connection)
        worker = SimpleWorker([queue], connection=connection)
        worker.death_penalty_class = TimerDeathPenalty
        worker.work(burst=True, logging_level="INFO")
        json_handler.flush()
    finally:
        root_logger.removeHandler(json_handler)
        json_handler.close()
        root_logger.setLevel(previous_level)

    # Both RQ jobs must finish successfully.
    for document_id in document_ids:
        job = Job.fetch(document_id, connection=connection)
        job_status = job.get_status(refresh=True)

        assert getattr(job_status, "value", job_status) == "finished", job.exc_info

        with ingestion_factory() as db:
            document = db.get(Document, uuid.UUID(document_id))
            assert document is not None
            assert document.status == DocumentStatus.READY
            _assert_ingestion_metrics(document)

    # Context must be restored immediately after EACH job, not just after the worker exits.
    assert context_after_jobs == {
        document_ids[0]: (None, None),
        document_ids[1]: (None, None),
    }

    assert request_id_var.get() is None
    assert job_id_var.get() is None

    events = [json.loads(line) for line in log_stream.getvalue().splitlines() if line.strip()]

    task_events = [
        event
        for event in events
        if event.get("logger") == tasks.__name__ and event.get("job_id") in document_ids
    ]

    expected_request_ids = {
        document_ids[0]: request_ids[0],
        document_ids[1]: None,
    }

    for document_id, expected_request_id in expected_request_ids.items():
        document_events = [event for event in task_events if event["job_id"] == document_id]

        assert document_events, f"No ingestion logs captured for {document_id}"

        assert all(event["request_id"] == expected_request_id for event in document_events)

        assert any(event["msg"] == "Document processing started" for event in document_events)


def _assert_ingestion_metrics(document: Document) -> None:
    expected_steps = ["parse", "chunk", "embed", "persist"]

    assert document.processing_ms > 0
    assert [step["name"] for step in document.steps] == expected_steps

    assert all(step["status"] == "completed" for step in document.steps)

    assert all(
        isinstance(step["duration_ms"], int) and step["duration_ms"] >= 0 for step in document.steps
    )
