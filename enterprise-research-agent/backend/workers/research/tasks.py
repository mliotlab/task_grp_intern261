"""ERA-44B: RQ entrypoint, guarded database lifecycle and bounded retries.

No database session survives retrieval or generation. Ambiguous claims are never
assumed to belong to this worker; ERA-55 recovers abandoned RUNNING jobs.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field

import httpx
from google.genai.errors import APIError
from pydantic import ValidationError
from rq import get_current_job
from rq.timeouts import JobTimeoutException
from sqlalchemy import func, select, update
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError

from app.core.config import get_settings
from app.core.logging import job_id_var, request_id_var
from app.db.session import get_sessionmaker
from app.models.document import EMBEDDING_DIM
from app.models.research import JobStatus, ResearchJob
from app.schemas.research import CitationOut, StepOut
from workers.llm.errors import LLMError
from workers.research.citations import ReportContractError
from workers.research.pipeline import (
    ResearchState,
    make_research_state,
    run_pipeline,
)

logger = logging.getLogger(__name__)
# google-genai can select httpx2 as its default transport; keep both error families.
try:
    import httpx2
except ImportError:
    TRANSPORT_ERRORS = (httpx.RequestError,)
else:
    TRANSPORT_ERRORS = (httpx.RequestError, httpx2.RequestError)


class ResearchExecutionError(RuntimeError):
    """Execution could not be persisted safely; recovery may require ERA-55."""


class ResearchRetryableError(ResearchExecutionError):
    """Raised only after QUEUED was confirmed, allowing RQ to schedule its retry."""


class _StoppedExecutionError(Exception):
    """Cancelled, deleted or superseded; never overwrite that decision."""


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    question: str
    collection_id: uuid.UUID
    owner_id: uuid.UUID
    attempt: int
    started: float = field(default_factory=time.monotonic, compare=False)

    def elapsed_ms(self) -> int:
        return round((time.monotonic() - self.started) * 1000)


@dataclass(frozen=True)
class ClassifiedFailure:
    safe_message: str
    retryable: bool = False
    retry_after_seconds: float | None = None


def _read_job(job_id: uuid.UUID) -> ResearchJob | None:
    with get_sessionmaker()() as db:
        return db.get(ResearchJob, job_id)


def _owns(job: ResearchJob | None, claim: ClaimedJob) -> bool:
    return bool(job and job.status == JobStatus.RUNNING and job.attempts == claim.attempt)


def _claim_queued_job(
    job_id: uuid.UUID,
    max_attempts: int,
    rq_has_retries: bool,
) -> ClaimedJob | None:
    try:
        with get_sessionmaker()() as db:
            job = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id).with_for_update())
            if job is None or job.status != JobStatus.QUEUED:
                return None
            if job.attempts >= max_attempts:
                job.status, job.finished_at = JobStatus.FAILED, func.now()
                job.error = job.error or "Research attempt budget exhausted."
                db.commit()
                return None
            claim = ClaimedJob(
                job.id, job.question, job.collection_id, job.owner_id, job.attempts + 1
            )
            job.status = JobStatus.RUNNING
            job.attempts = claim.attempt
            if job.started_at is None:
                job.started_at = func.now()
            job.steps, job.citations, job.report_markdown, job.error = [], [], None, None
            db.commit()
            return claim
    except SQLAlchemyError:
        # RUNNING + expected attempt is NOT proof that this worker owns the claim.
        try:
            fresh = _read_job(job_id)
            if fresh is None or fresh.status != JobStatus.QUEUED:
                status = fresh.status if fresh is not None else "missing"
                logger.warning("Ambiguous claim stopped: status=%s", status)
                if status == JobStatus.RUNNING:
                    logger.warning("Abandoned RUNNING claim recovery belongs to ERA-55")
                return None
            if rq_has_retries and fresh.attempts < max_attempts:
                raise ResearchRetryableError("Research claim failed; retrying.") from None
            with get_sessionmaker()() as db:
                db.execute(
                    update(ResearchJob)
                    .where(
                        ResearchJob.id == job_id,
                        ResearchJob.status == JobStatus.QUEUED,
                        ResearchJob.attempts == fresh.attempts,
                    )
                    .values(
                        status=JobStatus.FAILED,
                        error="Research claim failed; no retries available.",
                        finished_at=func.now(),
                    )
                )
                db.commit()
        except SQLAlchemyError:
            raise ResearchExecutionError(
                "Cannot confirm research claim; ERA-55 may be needed."
            ) from None
    return None


def _record_step_progress(
    claim: ClaimedJob,
    name: str,
    status: str,
    duration: float | None,
) -> None:
    if status == "cancelled":
        return
    step = StepOut(name=name, status=status, duration_ms=duration).model_dump(mode="json")
    with get_sessionmaker()() as db:
        job = db.scalar(select(ResearchJob).where(ResearchJob.id == claim.id).with_for_update())
        if not _owns(job, claim):
            raise _StoppedExecutionError
        # Replace JSON lists (not MutableList); the row lock serializes cancellation.
        job.steps = [item for item in job.steps if item["name"] != name] + [step]
        db.commit()


def _classify_step_failure(exc: Exception, step: str | None) -> ClassifiedFailure:
    if isinstance(exc, LLMError):
        return ClassifiedFailure(str(exc), exc.retryable, getattr(exc, "retry_after_seconds", None))
    if isinstance(exc, ReportContractError):
        return ClassifiedFailure("Generated report failed citation or structure validation.")
    if isinstance(exc, JobTimeoutException):
        return ClassifiedFailure("Research execution timed out.", True)
    if isinstance(exc, (OperationalError, InterfaceError)):
        return ClassifiedFailure("Database connection interrupted.", True)
    if isinstance(exc, TRANSPORT_ERRORS):
        return ClassifiedFailure(f"Network error during {step or 'research'}.", True)
    if step == "retrieve":
        if isinstance(exc, PermissionError):
            return ClassifiedFailure("Collection is unavailable or access was revoked.")
        if isinstance(exc, APIError):
            quota = str(exc.details).lower()
            daily = "perday" in quota or "per_day" in quota
            retryable = bool(exc.code and (exc.code >= 500 or (exc.code == 429 and not daily)))
            return ClassifiedFailure(f"Retrieval API failed (HTTP {exc.code}).", retryable)
        known_validation = (
            "GEMINI_API_KEY is not configured.",
            "Unexpected embedding dimension:",
            "Chunk and embedding counts do not match:",
            "Requested batch exceeds the local embedding quota.",
            f"Expected {EMBEDDING_DIM} dimensions,",
        )
        if isinstance(exc, (ValueError, RuntimeError)) and str(exc).startswith(known_validation):
            return ClassifiedFailure("Retrieval configuration or embedding validation failed.")
    # Do not log arbitrary exception text: it can contain source text or credentials.
    logger.error("Unexpected research error: step=%s error_type=%s", step, type(exc).__name__)
    return ClassifiedFailure("Internal error while executing research job.")


def _write_failure(
    claim: ClaimedJob,
    failure: ClassifiedFailure,
    target: JobStatus,
    step: str | None,
) -> bool:
    with get_sessionmaker()() as db:
        job = db.scalar(select(ResearchJob).where(ResearchJob.id == claim.id).with_for_update())
        if not _owns(job, claim):
            return False
        job.status, job.error = target, failure.safe_message
        job.report_markdown, job.citations = None, []
        job.processing_ms += claim.elapsed_ms()
        if target == JobStatus.FAILED:
            job.finished_at = func.now()
        if step:
            failed_step = StepOut(name=step, status="failed").model_dump(mode="json")
            job.steps = [item for item in job.steps if item["name"] != step] + [failed_step]
        db.commit()
        return True


def _persist_failure_and_decide_retry(
    claim: ClaimedJob,
    failure: ClassifiedFailure,
    max_attempts: int,
    rq_has_retries: bool,
    step: str | None,
) -> None:
    retry = failure.retryable and claim.attempt < max_attempts and rq_has_retries
    target = JobStatus.QUEUED if retry else JobStatus.FAILED
    # Retry a failed persistence once, checking whether an ambiguous commit already landed.
    for persistence_attempt in range(2):
        try:
            changed = _write_failure(claim, failure, target, step)
            if not changed:
                return
            break
        except SQLAlchemyError:
            try:
                fresh = _read_job(claim.id)
            except SQLAlchemyError:
                raise ResearchExecutionError(
                    "Cannot persist failure; ERA-55 recovery needed."
                ) from None
            if fresh and fresh.attempts == claim.attempt and fresh.status == target:
                break
            if not _owns(fresh, claim):
                return
            if persistence_attempt == 1:
                raise ResearchExecutionError(
                    "Cannot persist failure; ERA-55 recovery needed."
                ) from None
    if retry:
        logger.warning(
            "Research retry requested: attempt=%s retry_after_seconds=%s; "
            "RQ uses configured intervals",
            claim.attempt,
            failure.retry_after_seconds,
        )
        raise ResearchRetryableError(failure.safe_message) from None


def _persist_succeeded_result(
    claim: ClaimedJob,
    state: ResearchState,
    max_attempts: int,
    rq_has_retries: bool,
) -> None:
    try:
        citations = [
            CitationOut.model_validate(item).model_dump(mode="json") for item in state.citations
        ]
    except ValidationError:
        _persist_failure_and_decide_retry(
            claim,
            ClassifiedFailure("Generated citation metadata is invalid."),
            max_attempts,
            rq_has_retries,
            "verify_citations",
        )
        return
    try:
        with get_sessionmaker()() as db:
            # Atomic guard: cancellation/newer attempt can win; never overwrite them.
            db.execute(
                update(ResearchJob)
                .where(
                    ResearchJob.id == claim.id,
                    ResearchJob.status == JobStatus.RUNNING,
                    ResearchJob.attempts == claim.attempt,
                )
                .values(
                    status=JobStatus.SUCCEEDED,
                    report_markdown=state.report_markdown,
                    citations=citations,
                    error=None,
                    processing_ms=ResearchJob.processing_ms + claim.elapsed_ms(),
                    finished_at=func.now(),
                )
            )
            db.commit()
    except SQLAlchemyError:
        try:
            fresh = _read_job(claim.id)
        except SQLAlchemyError:
            raise ResearchExecutionError(
                "Cannot confirm result commit; ERA-55 may be needed."
            ) from None
        if not _owns(fresh, claim):
            return  # Already committed, cancelled, deleted, or superseded.
        _persist_failure_and_decide_retry(
            claim,
            ClassifiedFailure("Could not persist research result.", True),
            max_attempts,
            rq_has_retries,
            None,
        )


def run_research(job_id: str) -> None:
    """Execute once; PostgreSQL is authoritative, including business failures."""
    rq_job = get_current_job()
    rq_has_retries = rq_job is not None and bool(rq_job.should_retry)
    request_id = (rq_job.meta or {}).get("request_id") if rq_job else None
    job_token = job_id_var.set(job_id)
    request_token = request_id_var.set(request_id if isinstance(request_id, str) else None)
    try:
        try:
            job_uuid = uuid.UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            # Invalid queue payloads cannot recover through another RQ attempt.
            logger.warning("Research job skipped: invalid UUID.")
            return
        max_attempts = 1 + get_settings().job_max_retries
        claim = _claim_queued_job(job_uuid, max_attempts, rq_has_retries)
        if claim is None:
            return
        current_step = None

        def progress(name: str, status: str, duration: float | None) -> None:
            nonlocal current_step
            current_step = name
            _record_step_progress(claim, name, status, duration)
            if status == "done":
                # Failures in the next cancellation check belong to no active step.
                current_step = None
            logger.info(
                "Research step", extra={"step": name, "status": status, "duration_ms": duration}
            )
            if status == "cancelled":
                # run_pipeline normally breaks/returns; do not attempt a success write.
                raise _StoppedExecutionError

        try:
            state = make_research_state(claim.question, claim.collection_id, claim.owner_id)
            run_pipeline(
                state,
                progress,
                is_cancelled=lambda: not _owns(_read_job(claim.id), claim),
            )
        except _StoppedExecutionError:
            return
        except Exception as exc:
            _persist_failure_and_decide_retry(
                claim,
                _classify_step_failure(exc, current_step),
                max_attempts,
                rq_has_retries,
                current_step,
            )
        else:
            _persist_succeeded_result(claim, state, max_attempts, rq_has_retries)
    finally:
        request_id_var.reset(request_token)
        job_id_var.reset(job_token)
