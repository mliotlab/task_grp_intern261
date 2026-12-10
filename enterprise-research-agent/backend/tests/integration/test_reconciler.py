from __future__ import annotations

import contextlib
import hashlib
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from rq import Queue, SimpleWorker, Worker
from rq.exceptions import NoSuchJobError
from rq.executions import Execution
from rq.job import Job
from rq.job import JobStatus as RQJobStatus
from rq.timeouts import TimerDeathPenalty
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.models import Chunk, Collection, Document, DocumentStatus, JobStatus, ResearchJob, User
from app.models.document import EMBEDDING_DIM
from workers import queue as queue_module
from workers import reconciler
from workers.ingestion import tasks as ingestion_tasks
from workers.llm.mock import MockAdapter
from workers.queue import get_redis
from workers.reconciler import ReconcilingWorker, reconcile, rq_execution_alive
from workers.research import hybrid_retrieval, pipeline, retrieve, tasks

pytestmark = pytest.mark.integration

INGEST_PATH = "workers.ingestion.tasks.process_document"
RESEARCH_PATH = "workers.research.tasks.run_research"


@pytest.fixture
def factory(migrated_engine: Any) -> sessionmaker[Session]:
    return sessionmaker(bind=migrated_engine, expire_on_commit=False)


@pytest.fixture
def redis() -> Any:
    connection = get_redis()
    used: list[str] = []
    yield connection, used
    for job_id in used:
        with contextlib.suppress(NoSuchJobError):
            Job.fetch(job_id, connection=connection).delete()
        for queue in ("ingestion", "research"):
            connection.lrem(f"rq:queue:{queue}", 0, job_id)


@pytest.fixture
def owner(factory: sessionmaker[Session]) -> tuple[uuid.UUID, uuid.UUID]:
    with factory() as db:
        user = User(email=f"{uuid.uuid4().hex[:8]}@example.com", password_hash=uuid.uuid4().hex)
        db.add(user)
        db.flush()
        collection = Collection(owner_id=user.id, name="Reconcile")
        db.add(collection)
        db.commit()
        return user.id, collection.id


def _age(factory: sessionmaker[Session], model: Any, row_id: uuid.UUID, seconds: int) -> None:
    with factory() as db:
        db.execute(
            update(model)
            .where(model.id == row_id)
            .values(updated_at=datetime.now(UTC) - timedelta(seconds=seconds))
        )
        db.commit()


def _document(
    factory: sessionmaker[Session],
    owner: tuple[uuid.UUID, uuid.UUID],
    status: DocumentStatus,
    age: int,
    attempts: int = 0,
) -> str:
    user_id, collection_id = owner
    with factory() as db:
        doc = Document(
            owner_id=user_id,
            collection_id=collection_id,
            filename="a.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
            storage_path="uploads/a.pdf",
            status=status,
            attempts=attempts,
        )
        db.add(doc)
        db.commit()
        doc_id = doc.id
    _age(factory, Document, doc_id, age)
    return str(doc_id)


def _research(
    factory: sessionmaker[Session],
    owner: tuple[uuid.UUID, uuid.UUID],
    status: JobStatus,
    age: int,
    attempts: int = 0,
) -> str:
    user_id, collection_id = owner
    with factory() as db:
        job = ResearchJob(
            owner_id=user_id,
            collection_id=collection_id,
            question="What does AC-2 require?",
            status=status,
            attempts=attempts,
        )
        db.add(job)
        db.commit()
        job_id = job.id
    _age(factory, ResearchJob, job_id, age)
    return str(job_id)


def _rq_job(redis: Any, queue: str, job_id: str, status: RQJobStatus | None = None) -> Job:
    connection, used = redis
    used.append(job_id)
    path = INGEST_PATH if queue == "ingestion" else RESEARCH_PATH
    job = Queue(queue, connection=connection).enqueue(path, job_id, job_id=job_id)
    if status is not None:
        job.set_status(status)
    return job


def _status(factory: sessionmaker[Session], model: Any, row_id: str) -> tuple[Any, int, Any]:
    with factory() as db:
        row = db.get(model, uuid.UUID(row_id))
        return row.status, row.attempts, row.error


def _run(factory: sessionmaker[Session], redis: Any, *queues: str) -> dict[str, Any]:
    connection, used = redis
    reports = reconcile(queues or ("ingestion", "research"), factory, connection)
    for report in reports.values():
        used.extend(report.enqueued)
    return reports


def test_stale_queued_document_without_rq_job_is_enqueued(factory, redis, owner) -> None:
    doc_id = _document(factory, owner, DocumentStatus.QUEUED, age=600)
    reports = _run(factory, redis, "ingestion")
    assert reports["ingestion"].enqueued == [doc_id]
    job = Job.fetch(doc_id, connection=redis[0])
    assert (job.origin, job.func_name, job.args) == ("ingestion", INGEST_PATH, (doc_id,))
    assert _status(factory, Document, doc_id)[0] == DocumentStatus.QUEUED


def test_fresh_rows_and_terminal_rows_are_left_alone(factory, redis, owner) -> None:
    fresh_queued = _document(factory, owner, DocumentStatus.QUEUED, age=60)
    fresh_processing = _document(factory, owner, DocumentStatus.PROCESSING, age=300, attempts=1)
    terminal = [
        _document(factory, owner, DocumentStatus.READY, age=9999),
        _document(factory, owner, DocumentStatus.FAILED, age=9999, attempts=3),
        _research(factory, owner, JobStatus.SUCCEEDED, age=9999, attempts=1),
        _research(factory, owner, JobStatus.FAILED, age=9999, attempts=3),
        _research(factory, owner, JobStatus.CANCELLED, age=9999),
    ]
    reports = _run(factory, redis)
    assert all(not r.enqueued and not r.failed and not r.alive for r in reports.values())
    for row_id in [fresh_queued, fresh_processing, *terminal]:
        with pytest.raises(NoSuchJobError):
            Job.fetch(row_id, connection=redis[0])


@pytest.mark.parametrize(
    "rq_status",
    [None, RQJobStatus.SCHEDULED, RQJobStatus.DEFERRED],
)
def test_queued_row_with_live_rq_job_is_not_enqueued_again(
    factory, redis, owner, rq_status
) -> None:
    job_id = _research(factory, owner, JobStatus.QUEUED, age=600, attempts=1)
    original = _rq_job(redis, "research", job_id, rq_status)
    reports = _run(factory, redis, "research")
    assert reports["research"].alive == [job_id]
    assert reports["research"].enqueued == []
    again = Job.fetch(job_id, connection=redis[0])
    assert again.enqueued_at == original.enqueued_at


def test_stale_processing_document_is_requeued_when_worker_is_gone(factory, redis, owner) -> None:
    doc_id = _document(factory, owner, DocumentStatus.PROCESSING, age=800, attempts=1)
    _rq_job(redis, "ingestion", doc_id, RQJobStatus.FINISHED)
    reports = _run(factory, redis, "ingestion")
    assert reports["ingestion"].enqueued == [doc_id]
    assert _status(factory, Document, doc_id) == (DocumentStatus.QUEUED, 1, None)
    assert Job.fetch(doc_id, connection=redis[0]).get_status() == RQJobStatus.QUEUED


def test_stale_running_job_out_of_attempts_is_failed_not_enqueued(factory, redis, owner) -> None:
    doc_id = _document(factory, owner, DocumentStatus.PROCESSING, age=800, attempts=3)
    job_id = _research(factory, owner, JobStatus.RUNNING, age=800, attempts=3)
    reports = _run(factory, redis)
    assert reports["ingestion"].failed == [doc_id]
    assert reports["research"].failed == [job_id]
    assert _status(factory, Document, doc_id) == (
        DocumentStatus.FAILED,
        3,
        "Ingestion did not finish after 3 attempts.",
    )
    assert _status(factory, ResearchJob, job_id) == (
        JobStatus.FAILED,
        3,
        "Research job did not finish after 3 attempts.",
    )
    with factory() as db:
        assert db.get(ResearchJob, uuid.UUID(job_id)).finished_at is not None
    for row_id in (doc_id, job_id):
        with pytest.raises(NoSuchJobError):
            Job.fetch(row_id, connection=redis[0])


def test_started_job_is_alive_only_while_its_execution_heartbeat_is_valid(
    factory, redis, owner
) -> None:
    connection, _ = redis
    live = _research(factory, owner, JobStatus.RUNNING, age=800, attempts=1)
    dead = _research(factory, owner, JobStatus.RUNNING, age=800, attempts=1)
    for job_id, ttl in ((live, 600), (dead, -120)):
        job = _rq_job(redis, "research", job_id, RQJobStatus.STARTED)
        with connection.pipeline() as pipe:
            Execution.create(job, ttl=ttl, pipeline=pipe, worker_name="worker-x")
            pipe.execute()
    assert rq_execution_alive(connection, live) is True
    assert rq_execution_alive(connection, dead) is False

    reports = _run(factory, redis, "research")
    assert reports["research"].alive == [live]
    assert reports["research"].enqueued == [dead]
    assert _status(factory, ResearchJob, live)[0] == JobStatus.RUNNING
    assert _status(factory, ResearchJob, dead) == (JobStatus.QUEUED, 1, None)


def test_enqueue_replaces_ended_rq_jobs_but_keeps_a_live_one(redis) -> None:
    connection, _ = redis
    finished, failed, live = (str(uuid.uuid4()) for _ in range(3))
    for job_id, status in ((finished, RQJobStatus.FINISHED), (failed, RQJobStatus.FAILED)):
        _rq_job(redis, "research", job_id, status)
        connection.expire(f"rq:job:{job_id}", 500)
    started = _rq_job(redis, "research", live, RQJobStatus.STARTED)
    with connection.pipeline() as pipe:
        Execution.create(started, ttl=600, pipeline=pipe, worker_name="worker-x")
        pipe.execute()
    for job_id in (finished, failed, live):
        queue_module.enqueue("research", RESEARCH_PATH, job_id, job_id=job_id)
    assert [connection.ttl(f"rq:job:{job_id}") for job_id in (finished, failed)] == [-1, -1]
    assert Job.fetch(live, connection=connection).execution_registry.get_execution_ids() != []


def test_rows_locked_by_another_transaction_are_skipped(factory, redis, owner) -> None:
    doc_id = _document(factory, owner, DocumentStatus.PROCESSING, age=800, attempts=1)
    with factory() as holder:
        holder.get(Document, uuid.UUID(doc_id), with_for_update=True)
        reports = _run(factory, redis, "ingestion")
        assert reports["ingestion"].enqueued == []
    reports = _run(factory, redis, "ingestion")
    assert reports["ingestion"].enqueued == [doc_id]


def test_second_run_does_not_duplicate_work(factory, redis, owner) -> None:
    doc_id = _document(factory, owner, DocumentStatus.PROCESSING, age=800, attempts=1)
    first = _run(factory, redis, "ingestion")
    _age(factory, Document, uuid.UUID(doc_id), 600)
    second = _run(factory, redis, "ingestion")
    assert first["ingestion"].enqueued == [doc_id]
    assert second["ingestion"].enqueued == []
    assert second["ingestion"].alive == [doc_id]


def test_enqueue_failure_keeps_row_queued_for_next_run(factory, redis, owner, monkeypatch) -> None:
    job_id = _research(factory, owner, JobStatus.RUNNING, age=800, attempts=1)

    def broken_enqueue(*args: Any, **kwargs: Any) -> str:
        raise ConnectionError("redis down")

    monkeypatch.setattr(reconciler, "enqueue", broken_enqueue)
    reports = _run(factory, redis, "research")
    assert reports["research"].enqueue_errors == [job_id]
    assert _status(factory, ResearchJob, job_id)[0] == JobStatus.QUEUED

    monkeypatch.undo()
    _age(factory, ResearchJob, uuid.UUID(job_id), 600)
    reports = _run(factory, redis, "research")
    assert reports["research"].enqueued == [job_id]


def test_reconciling_worker_reconciles_its_queues_before_rq_maintenance(redis, monkeypatch) -> None:
    connection, _ = redis
    calls: list[Any] = []

    def fake_reconcile(queues: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(list(queues))
        if len(calls) == 3:
            raise RuntimeError("database down")
        return {}

    monkeypatch.setattr(reconciler, "reconcile", fake_reconcile)
    monkeypatch.setattr(Worker, "run_maintenance_tasks", lambda self: calls.append("rq"))
    worker = ReconcilingWorker(["ingestion"], connection=connection, maintenance_interval=600)
    assert worker.maintenance_interval == 300
    assert worker.should_run_maintenance_tasks is True
    worker.run_maintenance_tasks()
    worker.run_maintenance_tasks()
    assert calls == [["ingestion"], "rq", ["ingestion"], "rq"]


@pytest.mark.parametrize("status", [JobStatus.QUEUED, JobStatus.RUNNING])
def test_overlapping_reconcilers_enqueue_a_job_only_once(
    factory, redis, owner, monkeypatch, status
) -> None:
    connection, used = redis
    job_id = _research(factory, owner, status, age=800, attempts=1)
    used.append(job_id)
    real_enqueue = reconciler.enqueue
    first_committed = threading.Event()
    second_finished = threading.Event()
    callers: list[str] = []

    def held_enqueue(*args: Any, **kwargs: Any) -> str:
        callers.append(threading.current_thread().name)
        if threading.current_thread().name == "first":
            first_committed.set()
            second_finished.wait(5)
        return real_enqueue(*args, **kwargs)

    monkeypatch.setattr(reconciler, "enqueue", held_enqueue)
    first = threading.Thread(
        target=reconcile, args=(["research"], factory, connection), name="first"
    )
    first.start()
    assert first_committed.wait(5)
    second = threading.Thread(
        target=reconcile, args=(["research"], factory, connection), name="second"
    )
    second.start()
    second.join(5)
    second_finished.set()
    first.join(5)

    assert callers == ["first"]
    assert connection.lrange("rq:queue:research", 0, -1).count(job_id.encode()) == 1


def test_rows_beyond_the_first_batch_are_reconciled(factory, redis, owner) -> None:
    alive = [
        _research(factory, owner, JobStatus.QUEUED, age=1000 + i, attempts=1)
        for i in range(reconciler.BATCH_SIZE)
    ]
    for job_id in alive:
        _rq_job(redis, "research", job_id)
    orphan = _research(factory, owner, JobStatus.QUEUED, age=600, attempts=1)

    reports = _run(factory, redis, "research")

    assert reports["research"].enqueued == [orphan]
    assert sorted(reports["research"].alive) == sorted(alive)


@pytest.fixture
def research_world(factory, owner, monkeypatch) -> Any:
    vector = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    for module in (tasks, retrieve, hybrid_retrieval):
        monkeypatch.setattr(module, "get_sessionmaker", lambda: factory)
    monkeypatch.setattr(retrieve, "embed_query", lambda text: vector)
    monkeypatch.setattr(pipeline, "get_llm_adapter", MockAdapter)
    user_id, collection_id = owner
    with factory() as db:
        doc = Document(
            owner_id=user_id,
            collection_id=collection_id,
            filename="nist.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
            storage_path="uploads/nist.pdf",
            status=DocumentStatus.READY,
        )
        db.add(doc)
        db.flush()
        db.add(
            Chunk(
                document_id=doc.id,
                ordinal=0,
                text="AC-2 requires the organization to manage system accounts.",
                page=1,
                embedding=vector,
            )
        )
        db.commit()
        return doc.id


def test_abandoned_research_job_is_recovered_and_completed_by_the_worker(
    factory, redis, owner, research_world, monkeypatch
) -> None:
    connection, used = redis
    queue = Queue(f"era55-test-{uuid.uuid4().hex}", connection=connection)
    monkeypatch.setattr(queue_module, "Queue", lambda *args, **kwargs: queue)
    job_id = _research(factory, owner, JobStatus.RUNNING, age=800, attempts=1)
    used.append(job_id)
    abandoned = queue.enqueue(RESEARCH_PATH, job_id, job_id=job_id)
    queue.remove(abandoned)
    abandoned.set_status(RQJobStatus.STARTED)
    with connection.pipeline() as pipe:
        Execution.create(abandoned, ttl=-120, pipeline=pipe, worker_name="dead-worker")
        pipe.execute()

    try:
        reports = reconcile(["research"], factory, connection)
        assert reports["research"].enqueued == [job_id]
        assert _status(factory, ResearchJob, job_id)[:2] == (JobStatus.QUEUED, 1)

        worker = SimpleWorker([queue], connection=connection)
        worker.death_penalty_class = TimerDeathPenalty
        worker.work(burst=True, logging_level="WARNING")
    finally:
        queue.delete(delete_jobs=True)

    with factory() as db:
        job = db.get(ResearchJob, uuid.UUID(job_id))
        assert (job.status, job.attempts, job.error) == (JobStatus.SUCCEEDED, 2, None)
        assert [c["document_id"] for c in job.citations] == [str(research_world)]
        assert job.report_markdown


def test_abandoned_ingestion_is_recovered_and_completed_by_the_worker(
    factory, redis, owner, monkeypatch, tmp_path
) -> None:
    connection, used = redis
    queue = Queue(f"s313-test-{uuid.uuid4().hex}", connection=connection)
    monkeypatch.setattr(queue_module, "Queue", lambda *args, **kwargs: queue)
    monkeypatch.setattr(ingestion_tasks, "get_sessionmaker", lambda: factory)
    chunk = ingestion_tasks.EmbeddedChunk(0, "AC-2", 1, None, [0.0] * EMBEDDING_DIM)
    monkeypatch.setattr(ingestion_tasks, "process_file", lambda *args, **kwargs: [chunk])
    doc_id = _document(factory, owner, DocumentStatus.PROCESSING, age=800, attempts=1)
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4")
    with factory() as db:
        db.get(Document, uuid.UUID(doc_id)).storage_path = str(tmp_path / "a.pdf")
        db.commit()
    _age(factory, Document, uuid.UUID(doc_id), 800)
    used.append(doc_id)
    abandoned = queue.enqueue(INGEST_PATH, doc_id, job_id=doc_id)
    queue.remove(abandoned)
    abandoned.set_status(RQJobStatus.STARTED)
    with connection.pipeline() as pipe:
        Execution.create(abandoned, ttl=-120, pipeline=pipe, worker_name="dead-worker")
        pipe.execute()

    try:
        assert reconcile(["ingestion"], factory, connection)["ingestion"].enqueued == [doc_id]
        assert _status(factory, Document, doc_id)[:2] == (DocumentStatus.QUEUED, 1)
        worker = SimpleWorker([queue], connection=connection)
        worker.death_penalty_class = TimerDeathPenalty
        worker.work(burst=True, logging_level="WARNING")
    finally:
        queue.delete(delete_jobs=True)

    assert _status(factory, Document, doc_id) == (DocumentStatus.READY, 2, None)
    with factory() as db:
        assert db.query(Chunk).filter(Chunk.document_id == uuid.UUID(doc_id)).count() == 1
