"""Research worker lifecycle with PostgreSQL, hybrid retrieval, and isolated RQ queues."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from threading import Barrier, BrokenBarrierError
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from rq.registry import FinishedJobRegistry, ScheduledJobRegistry
from rq.timeouts import JobTimeoutException, TimerDeathPenalty
from sqlalchemy import delete, event, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import job_id_var, request_id_var
from app.core.security import create_access_token
from app.models import Chunk, Collection, Document, DocumentStatus, ResearchJob, User
from app.models.document import EMBEDDING_DIM
from app.models.research import JobStatus
from app.schemas.research import CitationOut, StepOut
from workers import queue as queue_module
from workers.llm.errors import LLMAPIError
from workers.llm.mock import MockAdapter
from workers.llm.prompts import CANONICAL_NO_EVIDENCE_REPORT
from workers.research import hybrid_retrieval, pipeline, retrieve, tasks

pytestmark = pytest.mark.integration


@pytest.fixture
def data(migrated_engine, monkeypatch):
    factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
    for module in (tasks, hybrid_retrieval, retrieve):
        monkeypatch.setattr(module, "get_sessionmaker", lambda: factory)
    monkeypatch.setattr(tasks, "get_settings", lambda: SimpleNamespace(job_max_retries=2))
    vector = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    embedding = Mock(return_value=vector)
    monkeypatch.setattr(retrieve, "embed_query", embedding)
    adapter = MockAdapter()
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    with factory() as db:
        owner = User(email="worker@example.test", password_hash=uuid4().hex)
        collection = Collection(owner=owner, name="NIST")
        doc = Document(
            owner=owner,
            collection=collection,
            filename="nist.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256="a" * 64,
            storage_path="test-only/nist.pdf",
            status=DocumentStatus.READY,
        )
        chunk = Chunk(
            document=doc,
            ordinal=0,
            text="PEP thực thi quyết định truy cập.",
            page=12,
            section="PEP",
            embedding=vector,
        )
        job = ResearchJob(owner=owner, collection=collection, question="PEP có vai trò gì?")
        db.add_all([chunk, job])
        db.commit()
        return SimpleNamespace(
            factory=factory,
            job_id=job.id,
            chunk_id=chunk.id,
            adapter=adapter,
            embedding=embedding,
            engine=migrated_engine,
        )


def change(data, **values):
    with data.factory() as db:
        db.execute(update(ResearchJob).where(ResearchJob.id == data.job_id).values(**values))
        db.commit()


def load(data):
    with data.factory() as db:
        return db.get(ResearchJob, data.job_id)


def rq_context(monkeypatch, retries=True):
    monkeypatch.setattr(
        tasks,
        "get_current_job",
        lambda: SimpleNamespace(
            should_retry=retries,
            meta={"request_id": "test-request"},
        ),
    )


def inject_commit_loss(data, monkeypatch, target, after):
    """One lost commit response, or rollback before commit, on a chosen state write."""
    fired = []

    class FaultSession(Session):
        def commit(self):
            status = self.scalar(select(ResearchJob.status).where(ResearchJob.id == data.job_id))
            if not fired and status == target:
                fired.append(True)
                if after:
                    super().commit()
                raise OperationalError("synthetic commit loss", {}, Exception("test transport"))
            super().commit()

    factory = sessionmaker(bind=data.engine, class_=FaultSession, expire_on_commit=False)
    monkeypatch.setattr(tasks, "get_sessionmaker", lambda: factory)
    return fired


def test_direct_worker_persists_report_and_progress(data):
    tasks.run_research(str(data.job_id))
    job = load(data)
    assert job.status == JobStatus.SUCCEEDED and job.attempts == 1 and job.error is None
    assert [StepOut.model_validate(item).status for item in job.steps] == ["done"] * 5
    assert [item["name"] for item in job.steps] == [
        "plan",
        "retrieve",
        "extract",
        "write",
        "verify_citations",
    ]
    assert CitationOut.model_validate(job.citations[0]).chunk_id == data.chunk_id
    assert "## Tóm tắt" in job.report_markdown
    assert data.embedding.call_count == 3
    tasks.run_research(str(data.job_id))  # Duplicate delivery is harmless.
    assert load(data).attempts == 1
    assert data.embedding.call_count == 3


def test_worker_persists_abstention_without_embedding_extract_or_write_llm(data, monkeypatch):
    with data.factory() as db:
        db.execute(delete(Chunk).where(Chunk.id == data.chunk_id))
        db.commit()
    adapter = Mock(wraps=data.adapter)
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    tasks.run_research(str(data.job_id))
    saved = load(data)
    assert saved.status == JobStatus.SUCCEEDED and saved.attempts == 1
    assert saved.report_markdown == CANONICAL_NO_EVIDENCE_REPORT
    assert saved.citations == [] and saved.error is None
    assert [step["status"] for step in saved.steps] == ["done"] * 5
    adapter.generate_plan.assert_called_once()
    adapter.extract_findings.assert_not_called()
    adapter.generate_answer.assert_not_called()
    data.embedding.assert_not_called()


@pytest.mark.parametrize(
    "rq_retries,attempts,expected",
    [
        (None, 0, JobStatus.FAILED),
        (False, 0, JobStatus.FAILED),
        (True, 0, JobStatus.QUEUED),
        (True, 2, JobStatus.FAILED),
    ],
)
def test_retry_requires_business_budget_and_rq_context(
    data, monkeypatch, rq_retries, attempts, expected
):
    change(data, attempts=attempts)
    if rq_retries is not None:
        rq_context(monkeypatch, rq_retries)
    monkeypatch.setattr(
        data.adapter,
        "generate_answer",
        Mock(
            side_effect=LLMAPIError(
                "Temporary model failure.",
                retryable=True,
            )
        ),
    )
    if expected == JobStatus.QUEUED:
        with pytest.raises(tasks.ResearchRetryableError):
            tasks.run_research(str(data.job_id))
    else:
        tasks.run_research(str(data.job_id))
    job = load(data)
    assert job.status == expected and job.attempts == attempts + 1
    assert job.steps[-1]["name"] == "write" and job.steps[-1]["status"] == "failed"


def test_permanent_failure_finishes_without_rq_retry(data, monkeypatch):
    rq_context(monkeypatch)
    change(data, processing_ms=1000)
    monkeypatch.setattr(
        data.adapter, "generate_answer", Mock(side_effect=LLMAPIError("Model rejected."))
    )
    tasks.run_research(str(data.job_id))
    job = load(data)
    assert job.status == JobStatus.FAILED
    assert job.created_at <= job.started_at <= job.finished_at
    assert job.processing_ms >= 1000


def test_timestamps_and_processing_time_span_rq_retries(data, monkeypatch):
    rq_context(monkeypatch, True)
    generate = data.adapter.generate_answer

    def slow(outcome):
        def run(*args, **kwargs):
            time.sleep(0.05)
            return outcome(*args, **kwargs)

        return run

    monkeypatch.setattr(
        data.adapter, "generate_answer", slow(Mock(side_effect=LLMAPIError("x", retryable=True)))
    )
    with pytest.raises(tasks.ResearchRetryableError):
        tasks.run_research(str(data.job_id))
    first = load(data)
    assert first.status == JobStatus.QUEUED and first.finished_at is None
    assert first.started_at >= first.created_at and first.processing_ms >= 50

    monkeypatch.setattr(data.adapter, "generate_answer", slow(generate))
    tasks.run_research(str(data.job_id))
    job = load(data)
    assert job.status == JobStatus.SUCCEEDED and job.attempts == 2
    assert job.started_at == first.started_at and job.finished_at > job.started_at
    assert job.processing_ms >= first.processing_ms + 50
    assert job.processing_ms <= (job.finished_at - job.started_at).total_seconds() * 1000 + 50


@pytest.mark.parametrize(
    "status,attempts",
    [
        (JobStatus.RUNNING, 1),
        (JobStatus.CANCELLED, 0),
        (JobStatus.SUCCEEDED, 1),
        (JobStatus.FAILED, 1),
        (JobStatus.QUEUED, 3),
    ],
)
def test_skips_active_terminal_or_exhausted_jobs(data, status, attempts):
    change(data, status=status, attempts=attempts)
    tasks.run_research(str(data.job_id))
    assert load(data).attempts == attempts
    assert load(data).status == (JobStatus.FAILED if status == JobStatus.QUEUED else status)
    assert (load(data).finished_at is not None) == (status == JobStatus.QUEUED)
    assert load(data).started_at is None
    data.embedding.assert_not_called()


def test_two_claimers_only_one_wins(data, monkeypatch):
    # Warm two pooled DB connections and hold the first claimer after SELECT so the
    # second claimer overlaps on SELECT; without FOR UPDATE both pass gate and claim.
    with data.factory() as db1, data.factory() as db2:
        db1.execute(select(1))
        db2.execute(select(1))
    start = Barrier(2)
    gate = Barrier(2)
    real_claimed_job = tasks.ClaimedJob

    def hold_after_select(*args, **kwargs):
        with suppress(BrokenBarrierError):
            gate.wait(timeout=0.5)
        return real_claimed_job(*args, **kwargs)

    monkeypatch.setattr(tasks, "ClaimedJob", hold_after_select)

    def claim():
        start.wait(timeout=5)
        return tasks._claim_queued_job(data.job_id, 3, False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: claim(), range(2)))
    assert sum(item is not None for item in claims) == 1
    assert load(data).attempts == 1


def test_ambiguous_claim_running_never_runs_pipeline(data, monkeypatch):
    inject_commit_loss(data, monkeypatch, JobStatus.RUNNING, after=True)
    tasks.run_research(str(data.job_id))
    assert load(data).status == JobStatus.RUNNING  # ERA-55 will recover, not this worker.
    data.embedding.assert_not_called()


def test_ambiguous_claim_terminal_status_does_not_log_running_recovery(data, monkeypatch, caplog):
    inject_commit_loss(data, monkeypatch, JobStatus.RUNNING, after=True)
    read = tasks._read_job

    def cancelled_before_read(job_id):
        change(data, status=JobStatus.CANCELLED)
        return read(job_id)

    monkeypatch.setattr(tasks, "_read_job", cancelled_before_read)
    tasks.run_research(str(data.job_id))
    assert load(data).status == JobStatus.CANCELLED
    assert "status=cancelled" in caplog.text
    assert "ERA-55" not in caplog.text
    data.embedding.assert_not_called()


def test_ambiguous_claim_cannot_steal_other_workers_attempt(data, monkeypatch):
    inject_commit_loss(data, monkeypatch, JobStatus.RUNNING, after=False)
    read = tasks._read_job
    competitor_claims = []

    def competitor_claims_first(job_id):
        if not competitor_claims:
            competitor_claims.append(tasks._claim_queued_job(job_id, 3, False))
        return read(job_id)

    monkeypatch.setattr(tasks, "_read_job", competitor_claims_first)
    tasks.run_research(str(data.job_id))
    assert competitor_claims[0] is not None and load(data).attempts == 1
    data.embedding.assert_not_called()


def test_uncommitted_claim_is_retryable_when_still_queued(data, monkeypatch):
    rq_context(monkeypatch)
    inject_commit_loss(data, monkeypatch, JobStatus.RUNNING, after=False)
    with pytest.raises(tasks.ResearchRetryableError):
        tasks.run_research(str(data.job_id))
    assert load(data).status == JobStatus.QUEUED and load(data).attempts == 0


@pytest.mark.parametrize("after", [False, True])
def test_ambiguous_success_commit_is_recovered(data, monkeypatch, after):
    rq_context(monkeypatch)
    inject_commit_loss(data, monkeypatch, JobStatus.SUCCEEDED, after=after)
    if after:
        tasks.run_research(str(data.job_id))
        assert load(data).status == JobStatus.SUCCEEDED
    else:
        with pytest.raises(tasks.ResearchRetryableError):
            tasks.run_research(str(data.job_id))
        assert load(data).status == JobStatus.QUEUED
        tasks.run_research(str(data.job_id))
        assert load(data).status == JobStatus.SUCCEEDED and load(data).attempts == 2


@pytest.mark.parametrize("after", [False, True])
def test_failure_commit_loss_does_not_leave_running(data, monkeypatch, after):
    inject_commit_loss(data, monkeypatch, JobStatus.FAILED, after=after)
    monkeypatch.setattr(data.adapter, "generate_answer", Mock(side_effect=LLMAPIError("Rejected.")))
    tasks.run_research(str(data.job_id))
    assert load(data).status == JobStatus.FAILED


@pytest.mark.parametrize("cancel", [True, False])
def test_cancellation_and_new_attempt_win_over_old_result(data, monkeypatch, cancel):
    generate = data.adapter.generate_answer
    newer_steps = [{"name": "retrieve", "status": "running", "duration_ms": None}]

    def interrupted(question, evidence, findings=()):
        if cancel:
            change(data, status=JobStatus.CANCELLED)
        else:
            change(data, attempts=2, steps=newer_steps)
        return generate(question, evidence, findings=findings)

    monkeypatch.setattr(data.adapter, "generate_answer", interrupted)
    tasks.run_research(str(data.job_id))
    job = load(data)
    assert job.status == (JobStatus.CANCELLED if cancel else JobStatus.RUNNING)
    assert job.report_markdown is None and job.citations == []
    if cancel:
        assert [(s["name"], s["status"]) for s in job.steps] == [
            ("plan", "done"),
            ("retrieve", "done"),
            ("extract", "done"),
            ("write", "running"),
        ]
    else:
        # Stale worker (attempt=1) must not overwrite attempt=2's steps or run verify_citations.
        assert job.steps == newer_steps


def owner_headers(data):
    return {"Authorization": f"Bearer {create_access_token(str(load(data).owner_id))}"}


def test_api_cancel_during_run_is_never_overwritten(data, db_client, monkeypatch):
    headers, generate, responses = owner_headers(data), data.adapter.generate_answer, []

    def cancelled_mid_write(question, evidence, findings=()):
        responses.append(db_client.post(f"/v1/research/{data.job_id}/cancel", headers=headers))
        return generate(question, evidence, findings=findings)

    monkeypatch.setattr(data.adapter, "generate_answer", cancelled_mid_write)
    tasks.run_research(str(data.job_id))

    assert responses[0].status_code == 200 and responses[0].json()["status"] == "cancelled"
    job = load(data)
    assert job.status == JobStatus.CANCELLED and job.attempts == 1
    assert job.report_markdown is None and job.citations == []
    assert responses[0].json()["finished_at"] is not None
    assert job.started_at <= job.finished_at and job.processing_ms == 0
    assert [(s["name"], s["status"]) for s in job.steps] == [
        ("plan", "done"),
        ("retrieve", "done"),
        ("extract", "done"),
        ("write", "running"),
    ]


def test_context_is_propagated_and_restored(data, monkeypatch):
    rq_context(monkeypatch)
    previous_request = request_id_var.set("caller-request")
    previous_job = job_id_var.set("caller-job")
    generate = data.adapter.generate_answer

    def observed(question, evidence, findings=()):
        assert request_id_var.get() == "test-request"
        assert job_id_var.get() == str(data.job_id)
        assert len(findings) == 1 and findings[0].chunk_id == str(data.chunk_id)
        return generate(question, evidence, findings=findings)

    monkeypatch.setattr(data.adapter, "generate_answer", observed)
    try:
        tasks.run_research(str(data.job_id))
        assert request_id_var.get() == "caller-request" and job_id_var.get() == "caller-job"
    finally:
        request_id_var.reset(previous_request)
        job_id_var.reset(previous_job)


@pytest.mark.parametrize("boundary", [2, 3, 4, 5])
@pytest.mark.parametrize("error_type", [OperationalError, JobTimeoutException, httpx.ConnectError])
def test_inter_step_failure_preserves_completed_progress(data, monkeypatch, boundary, error_type):
    read = tasks._read_job
    checks = 0

    def fail_at_boundary(job_id):
        nonlocal checks
        checks += 1
        if checks == boundary:
            if error_type is OperationalError:
                raise OperationalError("test boundary loss", {}, Exception("test transport"))
            if error_type is JobTimeoutException:
                raise JobTimeoutException("test boundary timeout")
            raise httpx.ConnectError("test boundary transport")
        return read(job_id)

    monkeypatch.setattr(tasks, "_read_job", fail_at_boundary)
    tasks.run_research(str(data.job_id))
    saved = load(data)
    assert saved.status == JobStatus.FAILED  # Direct call has no RQ retry context.
    assert [step["status"] for step in saved.steps] == ["done"] * (boundary - 1)
    assert [step["name"] for step in saved.steps] == [
        name for name, _ in pipeline.STEPS[: boundary - 1]
    ]
    if error_type is httpx.ConnectError:
        assert saved.error == "Network error during research."


@pytest.mark.parametrize("interruption", ["cancel", "supersede"])
@pytest.mark.parametrize("boundary", [1, 2, 3, 4, 5])
def test_pre_step_stop_never_runs_remaining_steps_or_updates_db(
    data, monkeypatch, boundary, interruption
):
    read = tasks._read_job
    checks = 0
    stopped = False
    writes_after_stop: list[str] = []
    plan_spy = Mock(wraps=data.adapter.generate_plan)
    extract_spy = Mock(wraps=data.adapter.extract_findings)
    generate = Mock(wraps=data.adapter.generate_answer)
    monkeypatch.setattr(data.adapter, "generate_plan", plan_spy)
    monkeypatch.setattr(data.adapter, "extract_findings", extract_spy)
    monkeypatch.setattr(data.adapter, "generate_answer", generate)

    def record_sql(conn, cursor, statement, parameters, context, executemany):
        if stopped and statement.lstrip().upper().startswith("UPDATE RESEARCH_JOBS"):
            writes_after_stop.append(statement)

    def stop_at_boundary(job_id):
        nonlocal checks, stopped
        checks += 1
        if checks == boundary:
            if interruption == "cancel":
                change(data, status=JobStatus.CANCELLED)
            else:
                change(data, attempts=2, steps=[])
            stopped = True
        return read(job_id)

    event.listen(data.engine, "before_cursor_execute", record_sql)
    try:
        monkeypatch.setattr(tasks, "_read_job", stop_at_boundary)
        tasks.run_research(str(data.job_id))
    finally:
        event.remove(data.engine, "before_cursor_execute", record_sql)

    saved = load(data)
    assert saved.status == (JobStatus.CANCELLED if interruption == "cancel" else JobStatus.RUNNING)
    assert saved.report_markdown is None
    assert writes_after_stop == []
    if interruption == "cancel":
        assert [step["status"] for step in saved.steps] == ["done"] * (boundary - 1)
    else:
        assert saved.steps == []
    if boundary == 1:
        plan_spy.assert_not_called()
    if boundary <= 3:
        extract_spy.assert_not_called()
    if boundary <= 4:
        generate.assert_not_called()
    assert job_id_var.get() is None and request_id_var.get() is None


def test_invalid_citation_is_business_failure_without_retry(data, monkeypatch):
    rq_context(monkeypatch)
    monkeypatch.setattr(
        data.adapter,
        "generate_answer",
        lambda *args, **kwargs: SimpleNamespace(
            report_markdown="\n\n".join(
                (
                    "## Tóm tắt",
                    "Claim [99].",
                    "## Các phát hiện",
                    "Claim.",
                    "## Kết luận",
                    "Claim.",
                )
            ),
        ),
    )
    tasks.run_research(str(data.job_id))
    saved = load(data)
    assert saved.status == JobStatus.FAILED and saved.report_markdown is None
    assert saved.citations == [] and saved.steps[-1]["name"] == "verify_citations"


@pytest.mark.parametrize("target", [JobStatus.RUNNING, JobStatus.SUCCEEDED, JobStatus.FAILED])
def test_db_unavailable_after_ambiguous_commit_needs_reconciliation(data, monkeypatch, target):
    rq_context(monkeypatch)
    fired = inject_commit_loss(data, monkeypatch, target, after=True)
    if target == JobStatus.FAILED:
        monkeypatch.setattr(
            data.adapter, "generate_answer", Mock(side_effect=LLMAPIError("Rejected."))
        )
    read = tasks._read_job

    def unavailable_after_commit(job_id):
        if fired:
            raise OperationalError("test DB unavailable", {}, Exception("test transport"))
        return read(job_id)

    monkeypatch.setattr(tasks, "_read_job", unavailable_after_commit)
    with pytest.raises(tasks.ResearchExecutionError, match="ERA-55"):
        tasks.run_research(str(data.job_id))
    assert load(data).status == target
    assert job_id_var.get() is None and request_id_var.get() is None


def test_missing_job_is_skipped_without_running_pipeline(data):
    assert tasks.run_research(str(uuid4())) is None
    data.embedding.assert_not_called()
    assert job_id_var.get() is None and request_id_var.get() is None


@pytest.fixture
def rq_queue(monkeypatch):
    # Only touch a UUID-namespaced queue; never flush Redis or consume dev queues.
    connection = Redis.from_url(get_settings().redis_url)
    connection.ping()
    queue = Queue(f"era45-test-{uuid4().hex}", connection=connection)
    monkeypatch.setattr(queue_module, "get_redis", lambda: connection)
    monkeypatch.setattr(queue_module, "Queue", lambda *args, **kwargs: queue)
    jobs = []
    yield queue, jobs
    for job in jobs:
        job.delete()
    queue.delete()
    connection.close()


def work(queue):
    worker = SimpleWorker([queue], connection=queue.connection)
    worker.death_penalty_class = TimerDeathPenalty  # Windows-compatible, no fork/SIGALRM.
    worker.work(burst=True, logging_level="WARNING")


def test_end_to_end_rq_queue_worker_postgres(data, rq_queue):
    queue, jobs = rq_queue
    queue_module.enqueue("research", tasks.run_research, str(data.job_id), job_id=str(data.job_id))
    job = queue.fetch_job(str(data.job_id))
    jobs.append(job)
    job.meta["request_id"] = "rq-live-request"
    job.save_meta()
    work(queue)
    job.refresh()
    assert job.get_status().value == "finished"
    saved = load(data)
    assert saved.status == JobStatus.SUCCEEDED and saved.attempts == 1
    assert saved.citations[0]["chunk_id"] == str(data.chunk_id)


def test_rq_retry_is_scheduled_after_db_returns_to_queued(data, rq_queue, monkeypatch):
    queue, jobs = rq_queue
    generate = data.adapter.generate_answer
    monkeypatch.setattr(
        data.adapter,
        "generate_answer",
        Mock(
            side_effect=LLMAPIError(
                "Temporary model failure.",
                retryable=True,
            )
        ),
    )
    queue_module.enqueue("research", tasks.run_research, str(data.job_id), job_id=str(data.job_id))
    job = queue.fetch_job(str(data.job_id))
    jobs.append(job)
    work(queue)
    job.refresh()
    registry = ScheduledJobRegistry(queue=queue)
    assert job.get_status().value == "scheduled" and job.id in registry.get_job_ids()
    assert load(data).status == JobStatus.QUEUED and load(data).attempts == 1
    # Expedite the scheduled retry in this test instead of waiting ten seconds.
    registry.remove(job.id)
    queue.enqueue_job(job)
    monkeypatch.setattr(data.adapter, "generate_answer", generate)
    work(queue)
    assert load(data).status == JobStatus.SUCCEEDED and load(data).attempts == 2


def test_rq_finished_can_mean_business_failed(data, rq_queue, monkeypatch):
    queue, jobs = rq_queue
    monkeypatch.setattr(data.adapter, "generate_answer", Mock(side_effect=LLMAPIError("Rejected.")))
    queue_module.enqueue("research", tasks.run_research, str(data.job_id), job_id=str(data.job_id))
    job = queue.fetch_job(str(data.job_id))
    jobs.append(job)
    work(queue)
    job.refresh()
    assert job.get_status().value == "finished" and load(data).status == JobStatus.FAILED
    assert job.id not in ScheduledJobRegistry(queue=queue).get_job_ids()


def test_rq_exhausts_two_retries_then_persists_terminal_failure(data, rq_queue, monkeypatch):
    queue, jobs = rq_queue
    monkeypatch.setattr(
        data.adapter,
        "generate_answer",
        Mock(side_effect=LLMAPIError("Temporary failure.", retryable=True)),
    )
    queue_module.enqueue("research", tasks.run_research, str(data.job_id), job_id=str(data.job_id))
    job = queue.fetch_job(str(data.job_id))
    jobs.append(job)
    registry = ScheduledJobRegistry(queue=queue)
    for attempt in range(1, 4):
        work(queue)
        job.refresh()
        saved = load(data)
        assert saved.attempts == attempt and saved.report_markdown is None
        assert saved.citations == [] and saved.steps[-1]["status"] == "failed"
        if attempt < 3:
            assert saved.status == JobStatus.QUEUED
            assert job.get_status().value == "scheduled"
            assert job.id in registry.get_job_ids()
            assert job.retries_left == 2 - attempt
            # Move the delayed job back immediately; no sleeps or scheduler process.
            registry.remove(job.id)
            queue.enqueue_job(job)
        else:
            assert saved.status == JobStatus.FAILED
            assert job.get_status().value == "finished"
            assert job.id not in registry.get_job_ids()
    assert data.adapter.generate_answer.call_count == 3


def test_api_retry_reruns_exhausted_job_through_rq(data, db_client, rq_queue, monkeypatch):
    queue, jobs = rq_queue
    generate = data.adapter.generate_answer
    monkeypatch.setattr(data.adapter, "generate_answer", Mock(side_effect=LLMAPIError("Rejected.")))
    queue_module.enqueue("research", tasks.run_research, str(data.job_id), job_id=str(data.job_id))
    jobs.append(queue.fetch_job(str(data.job_id)))
    work(queue)
    change(data, attempts=3)
    failed = load(data)
    assert failed.status == JobStatus.FAILED and failed.finished_at is not None

    monkeypatch.setattr(data.adapter, "generate_answer", generate)
    resp = db_client.post(f"/v1/research/{data.job_id}/retry", headers=owner_headers(data))
    assert resp.status_code == 202 and queue.job_ids == [str(data.job_id)]
    assert queue.connection.ttl(f"rq:job:{data.job_id}") == -1
    assert str(data.job_id) not in FinishedJobRegistry(queue=queue).get_job_ids()
    assert load(data).finished_at is None
    work(queue)

    saved = load(data)
    assert saved.status == JobStatus.SUCCEEDED and saved.attempts == 1 and saved.error is None
    assert saved.started_at == failed.started_at and saved.finished_at > failed.finished_at
    assert saved.processing_ms >= failed.processing_ms
    assert saved.citations[0]["chunk_id"] == str(data.chunk_id)
