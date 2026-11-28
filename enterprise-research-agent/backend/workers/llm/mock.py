"""Deterministic test adapter: no SDK, network, API key or database."""

from collections.abc import Sequence

from workers.llm.base import LLMEvidence, LLMResponse
from workers.llm.prompts import NO_EVIDENCE, build_prompt


class MockAdapter:
    def generate_answer(self, question: str, evidence: Sequence[LLMEvidence]) -> LLMResponse:
        build_prompt(question, evidence)  # Validate the same input as Gemini.
        lines = ["## Phản hồi thử nghiệm (mock)"]
        lines.extend(f"- {item.text.strip()} [{i}]" for i, item in enumerate(evidence, start=1))
        answer = "\n\n".join(lines) if evidence else NO_EVIDENCE
        return LLMResponse(answer, provider="mock", model="mock")
