import json
import unicodedata
from unittest.mock import Mock

import pytest

from support_agent.grounding import (
    json_payload,
    original_quote,
    policy_numbers_supported,
    substantive_policy_answer,
)
from support_agent.llm import LLMResponse, MockLLM
from support_agent.memory import InMemorySessionStore
from support_agent.orchestrator import AgentOrchestrator
from support_agent.retrieval.retriever import RetrievedChunk
from support_agent.schemas import ChatRequest
from support_agent.tools.registry import ToolRegistry


def test_evidence_normalizes_formatting_but_returns_original_span():
    source = "Standard shipping\n  costs 25,000 VND."
    assert original_quote(source, "Standard shipping costs 25,000 VND.") == source
    vi = unicodedata.normalize("NFD", "Hoàn tiền trong 3 ngày")
    assert original_quote(vi, "Hoàn tiền trong 3 ngày") == vi
    assert original_quote(source, "Phí giao hàng là 25.000đ") is None
    assert original_quote(source, "") is None
    assert original_quote(source, "Standard shipping is free") is None
    assert json_payload('```json\n{"answer":"ok"}\n```') == '{"answer":"ok"}'
    assert json_payload('prefix {"answer":"ok"}') == 'prefix {"answer":"ok"}'


@pytest.mark.parametrize("answer", ["...", "No.", "Không!", "Không có thông tin nào về việc này."])
def test_non_answers_cannot_be_grounded_by_unrelated_quotes(answer):
    assert not substantive_policy_answer(answer)


def test_policy_answer_with_explanation_is_preserved():
    assert substantive_policy_answer("No. The policy requires an unopened package.")
    assert substantive_policy_answer("Không. Chính sách yêu cầu bao bì chưa mở.")


def test_numeric_claims_must_appear_in_verbatim_evidence():
    quotes = ["Phí 25.000 VND; thời gian 2–5 ngày."]
    assert policy_numbers_supported("Shipping is 25,000 VND and takes 2–5 days.", quotes)
    assert not policy_numbers_supported("Shipping costs 50,000 VND.", quotes)
    assert not policy_numbers_supported("Shipping takes 7 days.", quotes)
    assert policy_numbers_supported("1. Shipping is 25,000 VND.", quotes)
    assert policy_numbers_supported("Khách có 7 ngày lịch, đến hết ngày 17.", ["7 ngày lịch"])


@pytest.mark.parametrize(
    "answer,quote,supported",
    [
        ("Giảm 1,5% giá trị đơn", "giảm 1.5%", True),
        ("Giảm 1.5% giá trị đơn", "giảm 15%", False),
        ("Đơn từ 500k được miễn phí", "Orders from 500,000 VND", True),
        ("Đơn từ 500 nghìn đồng được miễn phí", "đơn từ 500.000đ", True),
        ("Đơn từ 500 ngàn đồng được miễn phí", "đơn từ 500.000đ", True),
        ("Hoàn tối đa 1,5 triệu", "tối đa 1.500.000 VND", True),
        ("Phí 20-30k", "phí từ 20.000 đến 30.000 VND", True),
        ("Đơn từ 999k được miễn phí", "Orders from 500,000 VND", False),
        ("Đơn từ 999 nghìn đồng được miễn phí", "đơn từ 500.000đ", False),
        ("Hoàn tối đa 15 triệu đồng", "tối đa 1.500.000 VND", False),
        ("Ship costs 50 thousand VND", "25,000 VND", False),
        ("Có 3 ngân hàng hỗ trợ trả góp", "Các ngân hàng hỗ trợ trả góp", True),
    ],
)
def test_shortened_and_decimal_amounts_are_compared_by_value(answer, quote, supported):
    assert policy_numbers_supported(answer, [quote]) is supported


@pytest.mark.parametrize(
    "content,status",
    [
        ("not-json", "invalid_json"),
        ('{"answer":"No data","evidence":[]}', "empty_or_unsafe_answer"),
        (
            json.dumps(
                {"answer": "Free shipping", "evidence": [{"source": "S1", "quote": "Free"}]}
            ),
            "invalid_evidence",
        ),
        (
            '```json\n{"answer":"Phí là 25.000đ", "evidence":[{"source":"S1",'
            '"quote":"Shipping costs 25,000 VND."}]}\n```',
            "supported_excerpt",
        ),
    ],
)
def test_diagnostic_reasons_are_logged_without_raw_output(content, status, caplog):
    source = "Shipping costs\n25,000 VND."
    orch = AgentOrchestrator(
        MockLLM([LLMResponse(content)]),
        Mock(search=Mock(return_value=[RetrievedChunk("shipping", source, 1.0)])),
        ToolRegistry(),
        InMemorySessionStore(),
        "{context}",
        {},
    )
    with caplog.at_level("INFO", logger="support_agent.trace"):
        response = orch.handle(ChatRequest(session_id="s", message="Phí giao hàng?"))
    trace = caplog.records[-1].trace
    assert trace["grounding_status"] == status
    assert "answer" not in trace and "content" not in trace
    assert bool(response.citations) == (status == "supported_excerpt")
    if response.citations:
        assert response.citations[0].snippet == source


def test_structured_policy_mode_keeps_verbatim_validation_and_disables_tool_format():
    source = RetrievedChunk("shipping", "Shipping costs 25,000 VND.", 1.0)
    llm = Mock(
        complete=Mock(
            return_value=LLMResponse(
                '{"answer":"Free shipping","evidence":[{"source":"S1","quote":"Free"}]}'
            )
        )
    )
    orch = AgentOrchestrator(
        llm,
        Mock(search=Mock(return_value=[source])),
        ToolRegistry(),
        InMemorySessionStore(),
        "{context}",
        {"llm": {"policy_structured_output": True}},
    )
    response = orch.handle(ChatRequest(session_id="s", message="What is the shipping fee?"))
    assert not response.citations
    spec = llm.complete.call_args.kwargs["response_format"]
    assert spec["type"] == "json_schema"
    assert set(spec["json_schema"]["schema"]["required"]) == {"answer", "evidence"}
    from support_agent.tracing import TurnTrace

    orch._complete("lookup", TurnTrace("s", "v3"), {}, [{"type": "function"}])
    assert llm.complete.call_args.kwargs["response_format"] is None
