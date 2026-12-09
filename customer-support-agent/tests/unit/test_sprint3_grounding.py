import json
import unicodedata
from unittest.mock import Mock

import pytest

from support_agent.grounding import json_payload, original_quote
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
