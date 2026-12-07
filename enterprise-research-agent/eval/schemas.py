"""Dataset and artifact contracts for the evaluation harness (no backend DB/worker imports)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]
ResearchStatus = Literal[
    "pending",
    "submitting",
    "submitted",
    "succeeded",
    "failed",
    "cancelled",
    "polling_timeout",
    "submission_unknown",
]
JudgeStatus = Literal[
    "pending", "completed", "rule_scored", "skipped_no_report", "failed", "deferred"
]


class HarnessError(RuntimeError):
    """Safe error message suitable for CLI output without leaking responses or credentials."""


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z0-9_-]{1,80}$")]
    question: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=10, max_length=2000)
    ]
    key_points: list[Text] = Field(min_length=1)
    source_documents: list[Text] = Field(min_length=1)

    @field_validator("source_documents")
    @classmethod
    def filenames_only(cls, values: list[str]) -> list[str]:
        if any("/" in v or "\\" in v or v in {".", ".."} for v in values):
            raise ValueError("Source documents must be filenames.")
        return values


def resolve_dataset_path(dataset: Path) -> Path:
    return dataset / "questions.jsonl" if dataset.is_dir() else dataset


def load_questions(dataset: Path) -> list[Question]:
    path = resolve_dataset_path(dataset)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise HarnessError("Cannot read UTF-8 dataset.") from exc
    questions, seen = [], set()
    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            q = Question.model_validate_json(line)
        except ValueError:
            raise HarnessError(f"Invalid dataset record at line {line_no}.") from None
        key = q.id.casefold()
        if key in seen:
            raise HarnessError(f"Duplicate question ID at line {line_no}.")
        seen.add(key)
        questions.append(q)
    if not questions:
        raise HarnessError("Dataset must contain at least one question.")
    return questions


def fingerprint(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class Step(BaseModel):
    name: Text
    status: Text
    duration_ms: float | None = None


class Citation(BaseModel):
    marker: Text
    document_id: UUID
    chunk_id: UUID
    filename: Text
    page: int | None = None
    section: str | None = None


class Snapshot(BaseModel):
    job_id: UUID
    question: Text
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    report_markdown: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    error: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    processing_ms: float | None = Field(default=None, ge=0)


class JudgeAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key_point_index: int = Field(ge=1)
    covered: bool
    report_excerpt: str
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]

    @model_validator(mode="after")
    def require_excerpt_for_covered_point(self) -> JudgeAssessment:
        if self.covered and not self.report_excerpt.strip():
            raise ValueError("A covered key point requires a report excerpt.")
        return self


class JudgeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessments: list[JudgeAssessment] = Field(min_length=1)


class ScoredAssessment(JudgeAssessment):
    excerpt_verified: bool | None = None


class JudgeResult(BaseModel):
    score_source: Literal["mock", "gemini", "rule_canonical_abstention"]
    coverage: float = Field(ge=0, le=1)
    verified_coverage: float | None = Field(default=None, ge=0, le=1)
    assessments: list[ScoredAssessment] = Field(default_factory=list)


class Result(BaseModel):
    question: Question
    research_status: ResearchStatus = "pending"
    job_id: UUID | None = None
    submitted_at: str | None = None
    observed_at: str | None = None
    snapshot: Snapshot | None = None
    error: str | None = None
    client_e2e_ms: float | None = None
    server_e2e_ms: float | None = None
    queue_wait_ms: float | None = None
    server_run_ms: float | None = None
    processing_ms: float | None = None
    resumed_poll: bool = False
    judge_status: JudgeStatus = "pending"
    judge_result: JudgeResult | None = None
    judge_error: str | None = None

    @model_validator(mode="after")
    def require_known_job(self) -> Result:
        needs_job = {"submitted", "polling_timeout", "succeeded", "failed", "cancelled"}
        if self.research_status in needs_job and self.job_id is None:
            raise ValueError("A known job ID is required for this checkpoint state.")
        if self.research_status == "pending" and self.job_id is not None:
            raise ValueError("Pending checkpoint must not already contain a job ID.")
        return self


class Options(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    poll_interval: float = Field(default=1.0, gt=0)
    job_timeout: float = Field(default=600.0, gt=0)
    request_timeout: float = Field(default=15.0, gt=0)
    max_jobs: int | None = Field(default=None, ge=0)
