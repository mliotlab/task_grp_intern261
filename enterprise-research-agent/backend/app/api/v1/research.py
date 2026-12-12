"""Research jobs (FR-03, FR-04, FR-08, FR-10)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    PageParams,
    get_current_user,
    page_params,
)
from app.api.errors import error_responses
from app.api.rate_limit import limit_by_user
from app.core.logging import job_id_var, request_id_var
from app.db.session import get_db
from app.models import Collection, Document, JobStatus, ResearchJob, User
from app.schemas.common import Page
from app.schemas.research import (
    CitationOut,
    ResearchAccepted,
    ResearchCreate,
    ResearchOut,
    StepOut,
)
from workers.queue import enqueue

logger = logging.getLogger(__name__)

RESEARCH_TASK_PATH = "workers.research.tasks.run_research"

router = APIRouter(prefix="/research", tags=["research"], responses=error_responses(401, 422))


def _steps(raw: list[dict[str, Any]] | None) -> list[StepOut]:
    steps: list[StepOut] = []
    for item in raw or []:
        try:
            steps.append(StepOut.model_validate(item))
        except ValidationError:
            logger.warning("Skipping malformed research step", extra={"step": "read_steps"})
    return steps


def _citations(db: Session, job: ResearchJob) -> list[CitationOut]:
    raw = [item for item in job.citations or [] if isinstance(item, dict)]
    missing: set[uuid.UUID] = set()
    for item in raw:
        if not item.get("filename"):
            try:
                missing.add(uuid.UUID(str(item.get("document_id"))))
            except ValueError:
                continue
    filenames: dict[str, str] = {}
    if missing:
        rows = db.execute(
            select(Document.id, Document.filename).where(
                Document.id.in_(missing), Document.owner_id == job.owner_id
            )
        ).all()
        filenames = {str(doc_id): name for doc_id, name in rows}

    citations: list[CitationOut] = []
    for item in raw:
        data = dict(item)
        if not data.get("filename"):
            data["filename"] = filenames.get(str(data.get("document_id")))
        try:
            citations.append(CitationOut.model_validate(data))
        except ValidationError:
            logger.warning("Skipping malformed citation", extra={"step": "read_citations"})
    return citations


def _out(db: Session, job: ResearchJob) -> ResearchOut:
    return ResearchOut(
        job_id=job.id,
        question=job.question,
        status=job.status,
        steps=_steps(job.steps),
        report_markdown=job.report_markdown,
        citations=_citations(db, job),
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        processing_ms=job.processing_ms,
    )


def _enqueue_research(job_id: uuid.UUID) -> None:
    token = job_id_var.set(str(job_id))
    try:
        enqueue(
            "research",
            RESEARCH_TASK_PATH,
            str(job_id),
            job_id=str(job_id),
            meta={"request_id": request_id_var.get()},
        )
    except Exception:
        logger.exception("Could not enqueue research job", extra={"step": "enqueue"})
    finally:
        job_id_var.reset(token)


def _lock_owned_job(db: Session, job_id: uuid.UUID, user: User) -> ResearchJob:
    job = db.scalar(
        select(ResearchJob)
        .where(ResearchJob.id == job_id, ResearchJob.owner_id == user.id)
        .with_for_update()
    )
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Research job not found")
    return job


@router.post(
    "",
    response_model=ResearchAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(404, 429),
    dependencies=[Depends(limit_by_user("write"))],
    description="Create a queued research job for a collection owned by the caller and "
    "enqueue it for the research worker.",
)
def create_research(
    body: ResearchCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchAccepted:
    collection = db.scalar(
        select(Collection).where(
            Collection.id == body.collection_id, Collection.owner_id == user.id
        )
    )
    if collection is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found")

    job = ResearchJob(owner_id=user.id, collection_id=collection.id, question=body.question)
    db.add(job)
    db.commit()

    _enqueue_research(job.id)
    return ResearchAccepted(job_id=job.id, status=job.status)


@router.get(
    "/{job_id}",
    response_model=ResearchOut,
    responses=error_responses(404),
    description="Return status, steps, report and citations of a research job owned by the caller.",
)
def get_research(
    job_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchOut:
    job = db.scalar(
        select(ResearchJob).where(ResearchJob.id == job_id, ResearchJob.owner_id == user.id)
    )
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Research job not found")
    return _out(db, job)


@router.get(
    "",
    response_model=Page[ResearchOut],
    description="List research jobs owned by the caller, newest first. `q` keeps jobs whose "
    "question contains the text, ignoring case; blank `q` means no filter.",
)
def list_research(
    q: str | None = Query(default=None, max_length=200, description="Search in questions (FR-08)"),
    page: PageParams = Depends(page_params),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ResearchOut]:
    filters = [ResearchJob.owner_id == user.id]
    term = (q or "").strip()
    if term:
        filters.append(ResearchJob.question.icontains(term, autoescape=True))

    total = db.scalar(select(func.count()).select_from(ResearchJob).where(*filters)) or 0
    jobs = db.scalars(
        select(ResearchJob)
        .where(*filters)
        .order_by(ResearchJob.created_at.desc(), ResearchJob.id.desc())
        .offset(page.offset)
        .limit(page.limit)
    ).all()
    return Page[ResearchOut](
        items=[_out(db, job) for job in jobs],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/{job_id}/cancel",
    response_model=ResearchOut,
    responses=error_responses(404, 409, messages={409: "Job has already finished"}),
    description="Cancel a queued or running research job owned by the caller. A running "
    "worker stops at the next step boundary and never overwrites the cancellation.",
)
def cancel_research(
    job_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchOut:
    job = _lock_owned_job(db, job_id, user)
    if job.status not in (JobStatus.QUEUED, JobStatus.RUNNING):
        raise HTTPException(status.HTTP_409_CONFLICT, "Job has already finished")
    job.status, job.error, job.finished_at = JobStatus.CANCELLED, None, func.now()
    db.commit()
    return _out(db, job)


@router.post(
    "/{job_id}/retry",
    response_model=ResearchAccepted,
    status_code=202,
    responses=error_responses(404, 409, 429, messages={409: "Only failed jobs can be retried"}),
    dependencies=[Depends(limit_by_user("write"))],
    description="Run a failed research job owned by the caller again with a fresh attempt "
    "budget. Only one of several concurrent retries is accepted and enqueued.",
)
def retry_research(
    job_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchAccepted:
    job = _lock_owned_job(db, job_id, user)
    if job.status != JobStatus.FAILED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only failed jobs can be retried")
    job.status, job.attempts, job.finished_at = JobStatus.QUEUED, 0, None
    job.steps, job.citations, job.report_markdown, job.error = [], [], None, None
    db.commit()

    _enqueue_research(job.id)
    return ResearchAccepted(job_id=job.id, status=job.status)
