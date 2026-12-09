"""Shared input/output schema and adapter interface for ERA-43/44."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic_core import PydanticCustomError


class PlanOutput(BaseModel):
    """Kế hoạch đã chuẩn hóa; giới hạn số câu được kiểm tra sau dedupe."""

    model_config = ConfigDict(extra="forbid")
    sub_questions: list[str]

    @field_validator("sub_questions", mode="before")
    @classmethod
    def normalize_questions(cls, value: object) -> list[str]:
        if not isinstance(value, list) or any(not isinstance(q, str) for q in value):
            raise ValueError("Sub-questions must be a list of strings.")
        questions, seen = [], set()
        for item in value:
            question = " ".join(unicodedata.normalize("NFC", item).split())
            if not question:
                continue
            if len(question) > 500 or not any(c.isalnum() for c in question):
                raise ValueError("Each sub-question must contain text and at most 500 characters.")
            # Chỉ bỏ dấu cuối ở khóa so sánh; giữ nguyên câu đầu và thứ tự tìm kiếm.
            key = question.casefold().rstrip("?.! ")
            if key not in seen:
                seen.add(key)
                questions.append(question)
        # Không cắt bớt hoặc tự thêm câu: tránh làm mất ý hay che lỗi của model.
        if not 3 <= len(questions) <= 5:
            raise PydanticCustomError("plan_invalid_count", "Expected 3 to 5 distinct questions.")
        return questions


@dataclass(frozen=True)
class PlanResponse:
    sub_questions: tuple[str, ...]
    provider: str
    model: str


def normalize_finding_claim(value: object) -> str:
    """Chuẩn hóa NFC/khoảng trắng và kiểm biên claim dùng chung cho extraction và writer."""
    if not isinstance(value, str):
        raise ValueError("Claim must be a string.")
    claim = " ".join(unicodedata.normalize("NFC", value).split())
    if not claim or len(claim) > 600 or not any(c.isalnum() for c in claim):
        raise ValueError("Each claim must contain text and at most 600 characters.")
    return claim


class ExtractFindingItem(BaseModel):
    """Một phát hiện rút trích thô gắn với chỉ số nguồn 1-based của evidence."""

    model_config = ConfigDict(extra="forbid")
    claim: str
    source_index: int

    @field_validator("claim", mode="before")
    @classmethod
    def normalize_claim(cls, value: object) -> str:
        return normalize_finding_claim(value)

    @field_validator("source_index", mode="before")
    @classmethod
    def validate_source_index(cls, value: object) -> int:
        # Chặn ép kiểu ngầm (bool/float/str) và yêu cầu chỉ số nguồn 1-based.
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("source_index must be an integer >= 1.")
        return value


class ExtractOutput(BaseModel):
    """Danh sách phát hiện đã chuẩn hóa; kiểm biên source_index tại adapter."""

    model_config = ConfigDict(extra="forbid")
    findings: list[ExtractFindingItem]

    @field_validator("findings", mode="before")
    @classmethod
    def require_list(cls, value: object) -> object:
        if not isinstance(value, list):
            raise ValueError("Findings must be a list.")
        return value

    @field_validator("findings", mode="after")
    @classmethod
    def dedupe_and_bound(cls, value: list[ExtractFindingItem]) -> list[ExtractFindingItem]:
        deduped, seen = [], set()
        for item in value:
            # Gộp trùng cùng ý và cùng nguồn; giữ cùng ý nếu đến từ hai nguồn khác nhau.
            key = (item.claim.casefold().rstrip("?.! "), item.source_index)
            if key not in seen:
                seen.add(key)
                deduped.append(item)
        # Cho phép [] khi không có bằng chứng hỗ trợ; vượt 12 báo lỗi thay vì tự cắt.
        if len(deduped) > 12:
            raise PydanticCustomError(
                "extract_invalid_count", "Expected at most 12 distinct findings."
            )
        return deduped


@dataclass(frozen=True)
class ExtractedFinding:
    claim: str
    chunk_id: str


@dataclass(frozen=True)
class ExtractResponse:
    findings: tuple[ExtractedFinding, ...]
    provider: str
    model: str


@dataclass(frozen=True)
class LLMEvidence:
    """ERA-44 converts retrieved chunks to this schema, preserving their order."""

    chunk_id: str
    document_id: str
    filename: str
    text: str
    page: int | None = None
    section: str | None = None


@dataclass(frozen=True)
class LLMResponse:
    report_markdown: str
    provider: str
    model: str


class LLMAdapter(Protocol):
    def generate_plan(self, question: str) -> PlanResponse:
        """Return 3–5 validated sub-questions or raise LLMError."""
        ...

    def extract_findings(
        self,
        question: str,
        evidence: Sequence[LLMEvidence],
        sub_questions: Sequence[str] = (),
    ) -> ExtractResponse:
        """Return validated findings mapped to chunk_ids, or raise LLMError."""
        ...

    def generate_answer(
        self,
        question: str,
        evidence: Sequence[LLMEvidence],
        findings: Sequence[ExtractedFinding] = (),
    ) -> LLMResponse:
        """Return Markdown or raise LLMError; never silently fall back to mock."""
        ...
