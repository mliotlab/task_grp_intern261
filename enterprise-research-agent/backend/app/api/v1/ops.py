"""Operational metrics API."""

from __future__ import annotations

import math
from collections import defaultdict
from secrets import compare_digest
from statistics import fmean

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import APIKeyHeader
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.errors import error_responses
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Document, DocumentStatus, JobStatus, ResearchJob
from app.schemas.ops import (
    ErrorRateOut,
    IngestionDocumentStatusCounts,
    IngestionOpsMetricsOut,
    OpsMetricsOut,
    ResearchJobStatusCounts,
    ResearchOpsMetricsOut,
    StepDurationOut,
)


def _status_counts(
    db: Session,
    model: type[ResearchJob] | type[Document],
    statuses: type[JobStatus] | type[DocumentStatus],
) -> dict[str, int]:
    """Count records by status, including statuses with zero records."""
    counts = {status.value: 0 for status in statuses}

    rows = db.execute(select(model.status, func.count()).group_by(model.status)).all()

    for job_status, count in rows:
        counts[job_status.value] = int(count)

    return counts


def _step_durations(
    db: Session,
    model: type[ResearchJob] | type[Document],
) -> dict[str, StepDurationOut]:
    """Aggregate recorded step durations across all jobs or documents."""
    durations: dict[str, list[float]] = defaultdict(list)

    rows = db.scalars(select(model.steps))

    for steps in rows:
        if not isinstance(steps, list):
            continue

        for step in steps:
            if not isinstance(step, dict):
                continue

            name = step.get("name")
            duration = step.get("duration_ms")

            if not isinstance(name, str) or not name.strip():
                continue

            if isinstance(duration, bool) or not isinstance(duration, int | float):
                continue

            if not math.isfinite(duration) or duration < 0:
                continue

            durations[name].append(float(duration))

    result: dict[str, StepDurationOut] = {}

    for name, samples in durations.items():
        sorted_samples = sorted(samples)

        p95_index = math.ceil(0.95 * len(sorted_samples)) - 1

        result[name] = StepDurationOut(
            count=len(samples),
            avg_ms=round(fmean(samples), 2),
            p95_ms=round(sorted_samples[p95_index], 2),
        )

    return result


def _error_rate(
    status_counts: dict[str, int],
    *,
    failed_status: JobStatus | DocumentStatus,
    terminal_statuses: tuple[JobStatus | DocumentStatus, ...],
) -> ErrorRateOut:
    """Calculate the percentage of failed terminal jobs."""
    failed = status_counts[failed_status.value]

    terminal_jobs = sum(status_counts[status.value] for status in terminal_statuses)

    percentage = (failed / terminal_jobs * 100) if terminal_jobs else 0.0

    return ErrorRateOut(
        failed=failed,
        terminal_jobs=terminal_jobs,
        percentage=round(percentage, 2),
    )


router = APIRouter(
    prefix="/ops",
    tags=["ops"],
    responses=error_responses(401, 503),
)

ops_api_key = APIKeyHeader(
    name="X-Ops-Token",
    auto_error=False,
)


def require_ops_token(
    token: str | None = Depends(ops_api_key),
) -> None:
    """Allow access only to callers with the configured ops token."""
    configured_token = get_settings().ops_api_token

    if configured_token is None or not configured_token.get_secret_value():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ops metrics are not configured",
        )

    expected = configured_token.get_secret_value()

    if token is None or not compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )


@router.get(
    "/metrics",
    response_model=OpsMetricsOut,
    dependencies=[Depends(require_ops_token)],
    description="Return aggregated operational metrics for research and ingestion.",
)
def get_operational_metrics(
    db: Session = Depends(get_db),
) -> OpsMetricsOut:
    research_counts = _status_counts(db, ResearchJob, JobStatus)
    ingestion_counts = _status_counts(db, Document, DocumentStatus)

    research_metrics = ResearchOpsMetricsOut(
        jobs_by_status=ResearchJobStatusCounts(**research_counts),
        step_durations=_step_durations(db, ResearchJob),
        error_rate=_error_rate(
            research_counts,
            failed_status=JobStatus.FAILED,
            terminal_statuses=(
                JobStatus.SUCCEEDED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
            ),
        ),
    )

    ingestion_metrics = IngestionOpsMetricsOut(
        jobs_by_status=IngestionDocumentStatusCounts(**ingestion_counts),
        step_durations=_step_durations(db, Document),
        error_rate=_error_rate(
            ingestion_counts,
            failed_status=DocumentStatus.FAILED,
            terminal_statuses=(
                DocumentStatus.READY,
                DocumentStatus.FAILED,
            ),
        ),
    )

    return OpsMetricsOut(
        research_jobs=research_metrics,
        ingestion_jobs=ingestion_metrics,
    )
