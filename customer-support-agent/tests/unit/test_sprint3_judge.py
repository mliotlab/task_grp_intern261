from pathlib import Path

import pytest
from pydantic import ValidationError

from eval.judge import Grade, fingerprint, judge_record
from support_agent.llm import LLMResponse, MockLLM, ToolCall


def row():
    return dict(
        id="pol-1",
        turn=1,
        question="Shipping fee?",
        reference="25,000 VND",
        answer="25,000 VND",
        citations=[{"doc_id": "shipping", "snippet": "25,000 VND"}],
        actions=[],
        checks={"citation": True},
    )


def test_judge_uses_actual_sources_and_scores_without_tool_execution(tmp_path):
    (tmp_path / "shipping.md").write_text("Shipping costs 25,000 VND", encoding="utf-8")
    llm = MockLLM(
        [LLMResponse('{"correctness":2,"grounding":2,"helpfulness":1,"reason":"Supported"}')]
    )
    result = judge_record(llm, row(), tmp_path)
    assert result["passed"] and result["status"] == "graded"
    assert "Shipping costs 25,000 VND" in llm.calls[0][-1].content
    assert result["source_hashes"]["shipping"]
    assert fingerprint(row() | {"answer": "changed"}) != result["fingerprint"]


@pytest.mark.parametrize(
    "response",
    [
        LLMResponse("not json"),
        LLMResponse('{"correctness":"2","grounding":2,"helpfulness":1,"reason":"bad"}'),
        LLMResponse(tool_calls=[ToolCall("c", "create_ticket", {})]),
    ],
)
def test_invalid_judge_output_is_an_error_not_a_scored_failure(response):
    result = judge_record(MockLLM([response]), row(), Path("missing-kb"))
    assert result["status"] == "error" and result["passed"] is None


def test_http_errors_are_not_sent_to_judge():
    llm = MockLLM()
    assert judge_record(llm, row() | {"error": "ReadTimeout"}, Path("."))["passed"] is None
    assert not llm.calls
    with pytest.raises(ValidationError):
        Grade(correctness=True, grounding=2, helpfulness=1, reason="bad type")
