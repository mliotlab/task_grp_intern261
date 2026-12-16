import json
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from pydantic import ValidationError

from eval import review
from eval.judge import Grade, fingerprint, judge_record
from support_agent.llm import LLMResponse, MockLLM, ToolCall
from support_agent.llm.compatible import CompatibleLLM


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


def test_structured_judge_requests_strict_grade_schema(tmp_path):
    llm = Mock(
        complete=Mock(
            return_value=LLMResponse(
                '{"correctness":2,"grounding":2,"helpfulness":1,"reason":"Supported"}'
            )
        )
    )
    result = judge_record(llm, row(), tmp_path, structured=True)
    assert result["status"] == "graded"
    spec = llm.complete.call_args.kwargs["response_format"]
    assert spec["type"] == "json_schema"
    assert set(spec["json_schema"]["schema"]["required"]) == {
        "correctness",
        "grounding",
        "helpfulness",
        "reason",
    }


def test_endpoint_without_schema_support_records_errors_and_keeps_going(tmp_path, monkeypatch):
    """A provider that rejects response_format must not abort the run or score a zero."""

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "second" in body["messages"][-1]["content"]:
            grade = '{"correctness":2,"grounding":2,"helpfulness":1,"reason":"Supported"}'
            return httpx.Response(200, json={"choices": [{"message": {"content": grade}}]})
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(400, json={"error": "response_format is not supported"})

    def build(*args):
        llm = CompatibleLLM(*args)
        llm.client = httpx.Client(transport=httpx.MockTransport(reply))
        return llm

    results = tmp_path / "results.jsonl"
    rows = [row(), row() | {"id": "pol-2", "answer": "second"}, row() | {"id": "pol-3"}]
    results.write_text("".join(json.dumps(item) + "\n" for item in rows), encoding="utf-8")
    argv = ["review", "--results", str(results), "--out", str(tmp_path), "--judge-structured"]
    argv += ["--judge-model", "local", "--judge-base-url", "http://judge.test/v1"]
    monkeypatch.setattr("eval.review.CompatibleLLM", build)
    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit) as stopped:
        review.main()
    assert stopped.value.code == 1
    graded = [json.loads(line) for line in (tmp_path / "judge.jsonl").read_text().splitlines()]
    assert [item["status"] for item in graded] == ["error", "graded", "error"]
    assert graded[0]["error"] == "LLMError" and graded[0]["passed"] is None
    summary = json.loads((tmp_path / "judge_summary.json").read_text())
    assert (summary["graded"], summary["errors"], summary["correctness_rate"]) == (1, 2, 1.0)
