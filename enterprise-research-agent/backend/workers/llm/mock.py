"""Deterministic test adapter: no SDK, network, API key or database."""

import re
from collections.abc import Sequence

from workers.llm.base import LLMEvidence, LLMResponse, PlanOutput, PlanResponse
from workers.llm.prompts import NO_EVIDENCE, REPORT_HEADINGS, build_plan_prompt, build_prompt


class MockAdapter:
    def generate_plan(self, question: str) -> PlanResponse:
        build_plan_prompt(question)
        # Mock chỉ kiểm thử contract/luồng; dùng trích đoạn để mỗi câu không quá 500 ký tự.
        topic = " ".join(question.split())[:400]
        plan = PlanOutput(
            sub_questions=[
                f"Nội dung cốt lõi cần tìm cho câu hỏi: {topic}",
                f"Các khái niệm liên quan trực tiếp đến câu hỏi: {topic}",
                f"Thông tin nào trong tài liệu giúp trả lời câu hỏi: {topic}",
            ]
        )
        return PlanResponse(tuple(plan.sub_questions), provider="mock", model="mock")

    def generate_answer(self, question: str, evidence: Sequence[LLMEvidence]) -> LLMResponse:
        build_prompt(question, evidence)  # Validate the same input as Gemini.
        if not evidence:
            return LLMResponse(NO_EVIDENCE, provider="mock", model="mock")
        lines = []
        for i, item in enumerate(evidence, start=1):
            # Quote source text so headings/code in a chunk cannot alter the report structure.
            # Escape source brackets; only the [i] appended below is a generated citation.
            text = re.sub(r"([\\`*{}\[\]()#+.!_<>~-])", r"\\\1", item.text.strip())
            quoted = "\n".join(f"> {line}" for line in text.splitlines())
            lines.append(f"{quoted}\n\nNguồn thử nghiệm: [{i}]")
        answer = (
            f"## {REPORT_HEADINGS[0]}\n\nPhản hồi thử nghiệm (mock), tổng hợp từ nguồn [1].\n\n"
            f"## {REPORT_HEADINGS[1]}\n\n"
            + "\n\n".join(lines)
            + f"\n\n## {REPORT_HEADINGS[2]}\n\nCần đối chiếu các nguồn trên [1]."
        )
        return LLMResponse(answer, provider="mock", model="mock")
