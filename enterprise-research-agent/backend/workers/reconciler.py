from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from redis import Redis
from rq import Worker
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq.job import JobStatus as RQJobStatus
from sqlalchemy import and_, create_engine, func, or_, select, tuple_
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.models.document import Document, DocumentStatus
from app.models.research import JobStatus, ResearchJob
from workers.queue import JOB_TIMEOUT_SECONDS, QueueName, enqueue, get_redis

logger = logging.getLogger(__name__)

RECONCILE_INTERVAL_SECONDS = 300
QUEUED_STALE_AFTER = timedelta(minutes=5)
RUNNING_STALE_AFTER = timedelta(seconds=JOB_TIMEOUT_SECONDS + 100)
BATCH_SIZE = 100

LIVE_RQ_STATUSES = {
    RQJobStatus.CREATED,
    RQJobStatus.QUEUED,
    RQJobStatus.DEFERRED,
    RQJobStatus.SCHEDULED,
    RQJobStatus.RATE_LIMITED,
    RQJobStatus.READY_TO_ENQUEUE,
}


@dataclass(frozen=True)
class Target:
    queue: QueueName
    model: Any
    task_path: str
    queued: Any
    running: Any
    failed: Any
    label: str


TARGETS: dict[QueueName, Target] = {
    "ingestion": Target(
        queue="ingestion",
        model=Document,
        task_path="workers.ingestion.tasks.process_document",
        queued=DocumentStatus.QUEUED,
        running=DocumentStatus.PROCESSING,
        failed=DocumentStatus.FAILED,
        label="Ingestion",
    ),
    "research": Target(
        queue="research",
        model=ResearchJob,
        task_path="workers.research.tasks.run_research",
        queued=JobStatus.QUEUED,
        running=JobStatus.RUNNING,
        failed=JobStatus.FAILED,
        label="Research job",
    ),
}


@dataclass
class ReconcileReport:
    enqueued: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    alive: list[str] = field(default_factory=list)
    enqueue_errors: list[str] = field(default_factory=list)


def rq_execution_alive(redis: Redis, job_id: str) -> bool:
    try:
        job = Job.fetch(job_id, connection=redis)
    except NoSuchJobError:
        return False
    status = job.get_status(refresh=False)
    if status in LIVE_RQ_STATUSES:
        return True
    return status == RQJobStatus.STARTED and bool(job.execution_registry.get_execution_ids())


def reconcile_target(
    target: Target,
    session_factory: Callable[[], Session],
    redis: Redis,
    max_attempts: int,
    now: datetime | None = None,
) -> ReconcileReport:
    now = now or datetime.now(UTC)
    model = target.model
    report = ReconcileReport()
    stale = or_(
        and_(model.status == target.queued, model.updated_at < now - QUEUED_STALE_AFTER),
        and_(model.status == target.running, model.updated_at < now - RUNNING_STALE_AFTER),
    )
    cursor: tuple[datetime, Any] | None = None

    while True:
        to_enqueue: list[str] = []
        with session_factory() as db:
            query = select(model).where(stale)
            if cursor is not None:
                query = query.where(tuple_(model.updated_at, model.id) > cursor)
            rows = db.scalars(
                query.order_by(model.updated_at, model.id)
                .limit(BATCH_SIZE)
                .with_for_update(skip_locked=True)
            ).all()
            if rows:
                cursor = (rows[-1].updated_at, rows[-1].id)

            for row in rows:
                row_id = str(row.id)
                if rq_execution_alive(redis, row_id):
                    report.alive.append(row_id)
                    continue
                if row.status == target.running and row.attempts >= max_attempts:
                    row.status = target.failed
                    row.error = f"{target.label} did not finish after {row.attempts} attempts."
                    if isinstance(row, ResearchJob):
                        row.finished_at = func.now()
                    report.failed.append(row_id)
                    continue
                row.status = target.queued
                row.updated_at = func.now()
                to_enqueue.append(row_id)
            db.commit()

        for row_id in to_enqueue:
            try:
                enqueue(target.queue, target.task_path, row_id, job_id=row_id)
            except Exception:
                logger.exception("Reconciler could not enqueue job", extra={"step": "reconcile"})
                report.enqueue_errors.append(row_id)
            else:
                report.enqueued.append(row_id)

        if len(rows) < BATCH_SIZE:
            break

    if report.enqueued or report.failed or report.enqueue_errors:
        logger.warning(
            "Reconciled %s: enqueued=%d failed=%d enqueue_errors=%d",
            target.queue,
            len(report.enqueued),
            len(report.failed),
            len(report.enqueue_errors),
            extra={"step": "reconcile"},
        )
    return report


def reconcile(
    queues: Iterable[str],
    session_factory: Callable[[], Session] | None = None,
    redis: Redis | None = None,
    now: datetime | None = None,
) -> dict[str, ReconcileReport]:
    settings = get_settings()
    max_attempts = 1 + settings.job_max_retries
    redis = redis or get_redis()
    engine = None
    if session_factory is None:
        engine = create_engine(settings.database_url, poolclass=NullPool)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        return {
            name: reconcile_target(TARGETS[name], session_factory, redis, max_attempts, now)
            for name in queues
            if name in TARGETS
        }
    finally:
        if engine is not None:
            engine.dispose()


class ReconcilingWorker(Worker):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["maintenance_interval"] = RECONCILE_INTERVAL_SECONDS
        super().__init__(*args, **kwargs)

    def run_maintenance_tasks(self) -> None:
        try:
            reconcile(self.queue_names(), redis=self.connection)
        except Exception:
            logger.exception("Reconciler run failed", extra={"step": "reconcile"})
        super().run_maintenance_tasks()
