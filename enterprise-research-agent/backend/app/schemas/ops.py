"""Response schemas for operational metrics."""

from pydantic import BaseModel, Field


class ResearchJobStatusCounts(BaseModel):
    queued: int = Field(ge=0)
    running: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    cancelled: int = Field(ge=0)


class IngestionDocumentStatusCounts(BaseModel):
    queued: int = Field(ge=0)
    processing: int = Field(ge=0)
    ready: int = Field(ge=0)
    failed: int = Field(ge=0)


class StepDurationOut(BaseModel):
    count: int = Field(ge=0)
    avg_ms: float = Field(ge=0)
    p95_ms: float = Field(ge=0)


class ErrorRateOut(BaseModel):
    failed: int = Field(ge=0)
    terminal_jobs: int = Field(ge=0)
    percentage: float = Field(ge=0, le=100)


class ResearchOpsMetricsOut(BaseModel):
    jobs_by_status: ResearchJobStatusCounts
    step_durations: dict[str, StepDurationOut]
    error_rate: ErrorRateOut


class IngestionOpsMetricsOut(BaseModel):
    jobs_by_status: IngestionDocumentStatusCounts
    step_durations: dict[str, StepDurationOut]
    error_rate: ErrorRateOut


class OpsMetricsOut(BaseModel):
    research_jobs: ResearchOpsMetricsOut
    ingestion_jobs: IngestionOpsMetricsOut
