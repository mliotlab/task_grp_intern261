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

    def generate_answer(self, question: str, evidence: Sequence[LLMEvidence]) -> LLMResponse:
        """Return Markdown or raise LLMError; never silently fall back to mock."""
        ...
