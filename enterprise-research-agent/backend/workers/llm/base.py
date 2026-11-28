"""Shared input/output schema and adapter interface for ERA-43/44."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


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
    def generate_answer(self, question: str, evidence: Sequence[LLMEvidence]) -> LLMResponse:
        """Return Markdown or raise LLMError; never silently fall back to mock."""
        ...
