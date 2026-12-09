from unittest.mock import Mock

import httpx

from eval.contracts_v1 import EvalCaseV1, TurnExpectation
from eval.run_v1 import check_turn, report, run_case_v1
from support_agent.schemas import AgentAction, ChatResponse, Citation


def test_rejects_failed_mutations_and_order_status_leaks():
    expected = TurnExpectation(tools=["create_ticket"], ticket="required")
    failed = ChatResponse(
        session_id="s",
        answer="done",
        trace_id="t",
        actions=[AgentAction(tool="create_ticket", ok=False)],
    )
    assert not check_turn(failed, expected)["tool_success"]
    denied = TurnExpectation(tools=["get_order_status"], order="denied")
    failed.actions = [AgentAction(tool="get_order_status", ok=False, summary="not_found")]
    failed.answer = "shipped 2026-12-01"
    assert not check_turn(failed, denied)["order_privacy"]


def test_runner_retains_each_turn_and_fails_trace_mismatch():
    case = EvalCaseV1(
        id="multi",
        category="session",
        turns=["Hi", "Help"],
        expected_answer="Ask for details",
        expected_doc_ids=[],
        expected_tool=None,
        expected_tool_args=None,
        must_handoff=False,
        expected_by_turn=[{}, {}],
    )
    client = Mock()
    client.post.side_effect = [
        httpx.Response(500, request=httpx.Request("POST", "http://test")),
        httpx.Response(
            200,
            json={"session_id": "wrong", "answer": "Hello", "trace_id": "wrong"},
            request=httpx.Request("POST", "http://test"),
        ),
    ]
    rows = run_case_v1(client, case)
    assert len(rows) == 2 and not any(row["passed"] for row in rows)
    assert rows[0]["checks"] == {"http_schema": False}
    assert not rows[1]["checks"]["trace_id"]
    assert "failed 1" in report(rows, {})
    sessions = [call.kwargs["json"]["session_id"] for call in client.post.call_args_list]
    assert len(set(sessions)) == 1


def test_citation_ids_require_all_sources_and_verbatim_local_evidence(tmp_path):
    (tmp_path / "policy.md").write_text("Shipping costs 25,000 VND.", encoding="utf-8")
    response = ChatResponse(
        session_id="s",
        answer="A fee applies",
        trace_id="t",
        citations=[Citation(doc_id="policy", snippet="Shipping costs 25,000 VND.")],
    )
    assert check_turn(response, TurnExpectation(doc_ids=["policy"]), tmp_path)[
        "citation_source_text"
    ]
    assert not check_turn(response, TurnExpectation(doc_ids=["policy", "missing"]), tmp_path)[
        "citation_id_snippet"
    ]
    response.citations[0].snippet = "Shipping is always free"
    assert not check_turn(response, TurnExpectation(doc_ids=["policy"]), tmp_path)[
        "citation_source_text"
    ]
    response.citations[0].doc_id = "../private"
    assert not check_turn(response, TurnExpectation(), tmp_path)["citation_source_text"]
