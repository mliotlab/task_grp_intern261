"""ERA-64A: extraction schema, LangChain/SDK thật qua HTTP giả lập và truyền findings."""

from __future__ import annotations

import json
import unicodedata
from unittest.mock import MagicMock

import httpx
import pytest
from google import genai
from langchain_google_genai import chat_models
from pydantic import ValidationError

from app.core.config import Settings
from workers.llm import (
    ExtractedFinding,
    ExtractFindingItem,
    ExtractOutput,
    LLMEvidence,
    LLMOutputValidationError,
    get_llm_adapter,
)
from workers.llm.errors import LLMAPIError, LLMRateLimitError, LLMTimeoutError
from workers.llm.prompts import build_extract_messages, build_prompt


def _ev(count: int = 2) -> list[LLMEvidence]:
    return [
        LLMEvidence(f"chunk-{i}", f"doc-{i}", f"s-{i}.pdf", f"Bằng chứng {i} {{PEP}}.", i, f"S{i}")
        for i in range(1, count + 1)
    ]


def _item(claim: object, idx: object = 1, **extra: object) -> dict[str, object]:
    return {"claim": claim, "source_index": idx, **extra}


def _json(*items: dict[str, object]) -> str:
    return json.dumps({"findings": list(items)})


def _sent(request: httpx.Request) -> dict[str, object]:
    return json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"])


@pytest.mark.parametrize("count", [0, 1, 12])
def test_extract_output_valid_counts_and_boundaries(count):
    items = [_item(f"Ý chính {i}", i) for i in range(1, count + 1)]
    parsed = ExtractOutput.model_validate({"findings": items})
    assert len(parsed.findings) == count
    assert all(isinstance(item, ExtractFindingItem) for item in parsed.findings)
    # Biên độ dài claim đúng 600 ký tự vẫn hợp lệ.
    boundary = ExtractOutput.model_validate({"findings": [_item("x" * 600)]})
    assert len(boundary.findings[0].claim) == 600


def test_extract_output_normalizes_and_dedupes_preserving_distinct_sources():
    items = [
        _item("  PDP   ra quyết định? ", 1),
        _item(unicodedata.normalize("NFD", "pdp ra quyết định!"), 1),
        _item("PDP ra quyết định.", 2),
    ]
    parsed = ExtractOutput.model_validate({"findings": items})
    assert [(f.claim, f.source_index) for f in parsed.findings] == [
        ("PDP ra quyết định?", 1),
        ("PDP ra quyết định.", 2),
    ]
    # 13 mục thô nhưng có 1 mục trùng cùng nguồn -> còn 12 sau dedupe vẫn đạt.
    twelve = [_item(f"Claim {i}?") for i in range(1, 13)]
    deduped = ExtractOutput.model_validate({"findings": [*twelve, _item("claim 1!")]})
    assert len(deduped.findings) == 12


@pytest.mark.parametrize(
    "payload, code",
    [
        ({"findings": [_item(f"C{i}") for i in range(13)]}, "extract_invalid_count"),
        ({"findings": "not-a-list"}, "value_error"),
        ({"findings": None}, "value_error"),
        ({"findings": [_item(123)]}, "value_error"),
        ({"findings": [_item("   ")]}, "value_error"),
        ({"findings": [_item("???")]}, "value_error"),
        ({"findings": [_item("x" * 601)]}, "value_error"),
        ({"findings": [_item("Valid", True)]}, "value_error"),
        ({"findings": [_item("Valid", "1")]}, "value_error"),
        ({"findings": [_item("Valid", 1.0)]}, "value_error"),
        ({"findings": [_item("Valid", 0)]}, "value_error"),
        ({"findings": [_item("Valid", -2)]}, "value_error"),
        ({"findings": [], "extra": 1}, "extra_forbidden"),
        ({"findings": [_item("Valid", 1, extra=1)]}, "extra_forbidden"),
    ],
)
def test_extract_output_rejects_invalid_schema_and_types(payload, code):
    with pytest.raises(ValidationError) as caught:
        ExtractOutput.model_validate(payload)
    assert caught.value.errors(include_input=False)[0]["type"] == code


@pytest.fixture
def wire(monkeypatch):
    from workers.llm import gemini

    requests, responses, clients = [], [], []

    def handle(request):
        requests.append(request)
        result = responses.pop(0)  # Gọi dư budget sẽ làm test thất bại ngay.
        if isinstance(result, Exception):
            raise result
        if isinstance(result, httpx.Response):
            return result
        part = {"role": "model", "parts": [{"text": result}]}
        return httpx.Response(200, json={"candidates": [{"content": part, "finishReason": "STOP"}]})

    transport = httpx.Client(transport=httpx.MockTransport(handle))

    def make_client(**kwargs):
        options = kwargs["http_options"].model_copy(update={"httpx_client": transport})
        client = genai.Client(api_key=kwargs["api_key"], http_options=options)
        client.close = MagicMock(wraps=client.close)
        clients.append(client)
        return client

    monkeypatch.setattr(chat_models, "Client", make_client)
    sleep = MagicMock()
    monkeypatch.setattr(gemini.time, "sleep", sleep)
    settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        gemini_api_key="fake-extract-key",
        llm_model="test-model",
        llm_timeout_seconds=3,
        llm_max_retries=1,
        llm_retry_backoff_seconds=2,
    )
    yield get_llm_adapter(settings), requests, responses, clients, sleep
    for client in clients:
        client.close.assert_called()
    transport.close()


def test_structured_extraction_wire_and_chunk_mapping(wire):
    adapter, requests, responses, _, sleep = wire
    responses.append(_json(_item("Ý từ nguồn cuối", 3), _item("Ý từ nguồn đầu", 1)))
    question = 'Giải thích {PDP} và "PEP"?'
    result = adapter.extract_findings(question, _ev(3), sub_questions=[" ", "Vai trò {PEP}?"])
    assert (result.provider, result.model) == ("gemini", "test-model")
    assert result.findings == (
        ExtractedFinding("Ý từ nguồn cuối", "chunk-3"),
        ExtractedFinding("Ý từ nguồn đầu", "chunk-1"),
    )
    payload, sent = json.loads(requests[0].content), _sent(requests[0])
    assert sent["question"] == question and sent["sub_questions"] == ["Vai trò {PEP}?"]
    assert [s["source_index"] for s in sent["evidence"]] == [1, 2, 3]
    config = payload["generationConfig"]
    schema = config["responseJsonSchema"]
    assert config["responseMimeType"] == "application/json"
    assert schema["additionalProperties"] is False
    assert schema["$defs"]["ExtractFindingItem"]["additionalProperties"] is False
    assert requests[0].extensions["timeout"]["read"] == 3
    sleep.assert_not_called()


def test_extraction_empty_evidence_and_empty_findings(wire):
    adapter, requests, responses, clients, _ = wire
    assert adapter.extract_findings("Question?", []).findings == ()
    assert not requests and not clients
    responses.append(_json())
    assert adapter.extract_findings("Question?", _ev(2)).findings == ()
    assert len(requests) == 1


@pytest.mark.parametrize(
    "text, expected, reason",
    [
        (_json(*[_item(f"C{i}") for i in range(13)]), LLMOutputValidationError, "invalid_count"),
        (
            _json(_item("Hợp lệ", 1), _item("Vượt biên", 3)),
            LLMOutputValidationError,
            "invalid_source_index",
        ),
        (_json(_item("secret-output", 0)), LLMOutputValidationError, "schema_error"),
        (
            '{"findings": [{"claim": "secret-output", "source_index": true}]}',
            LLMOutputValidationError,
            "schema_error",
        ),
        ("secret-output", LLMOutputValidationError, "schema_error"),
        ("", LLMAPIError, None),
        ("   ", LLMAPIError, None),
    ],
)
def test_invalid_extraction_no_repair_or_secret_leak(wire, caplog, text, expected, reason):
    adapter, requests, responses, _, sleep = wire
    evidence = [LLMEvidence("c1", "d1", "a.pdf", "secret-evidence"), *_ev(1)]
    responses.append(text)
    with pytest.raises(expected) as caught:
        adapter.extract_findings("secret-question", evidence)
    assert caught.value.retryable is False and len(requests) == 1
    sleep.assert_not_called()
    if reason:
        assert f"reason={reason}" in caplog.text
    combined = caplog.text + str(caught.value)
    secrets = ["secret-output", "secret-question", "secret-evidence", "fake-extract-key"]
    assert all(s not in combined for s in secrets)


def test_missing_wrapper_fails_safely(monkeypatch, wire):
    adapter = wire[0]
    for result in [None, {}, {"parsed": None, "parsing_error": None}]:
        monkeypatch.setattr(adapter, "_call_with_retry", lambda operation, value=result: value)
        with pytest.raises(LLMOutputValidationError):
            adapter.extract_findings("Question?", _ev(1))


@pytest.mark.parametrize("outcome", ["success", "exhausted", "daily", "invalid"])
def test_extraction_rate_limit_budget(wire, outcome):
    adapter, requests, responses, _, sleep = wire
    details = (
        [{"@type": "google.rpc.QuotaFailure", "violations": [{"quotaId": "RequestsPerDay"}]}]
        if outcome == "daily"
        else []
    )
    limited = httpx.Response(
        429, json={"error": {"code": 429, "message": "limited", "details": details}}
    )
    responses.append(limited)
    if outcome == "success":
        responses.append(_json(_item("PEP")))
        assert len(adapter.extract_findings("Question?", _ev(1)).findings) == 1
    else:
        if outcome != "daily":
            responses.append(limited if outcome == "exhausted" else "invalid-json")
        expected = LLMOutputValidationError if outcome == "invalid" else LLMRateLimitError
        with pytest.raises(expected) as caught:
            adapter.extract_findings("Question?", _ev(1))
        assert caught.value.retryable is (outcome == "exhausted")
    assert len(requests) == (1 if outcome == "daily" else 2)
    assert sleep.call_count == (0 if outcome == "daily" else 1)


@pytest.mark.parametrize(
    "error, expected",
    [(httpx.ReadTimeout("secret"), LLMTimeoutError), (httpx.ConnectError("secret"), LLMAPIError)],
)
def test_extraction_transport_errors(wire, error, expected):
    adapter, requests, responses, _, sleep = wire
    responses.append(error)
    with pytest.raises(expected) as caught:
        adapter.extract_findings("Question?", _ev(1))
    assert caught.value.retryable and "secret" not in str(caught.value)
    assert len(requests) == 1
    sleep.assert_not_called()


def test_generation_passes_mapped_findings_and_preserves_legacy_payload(wire):
    adapter, requests, responses, _, _ = wire
    evidence = _ev(2)
    # Findings đảo thứ tự so với evidence nhưng marker vẫn phải ánh xạ đúng theo chunk_id.
    findings = [
        ExtractedFinding("Ý từ nguồn 2 [99]", "chunk-2"),
        ExtractedFinding(unicodedata.normalize("NFD", "  Ý   từ nguồn 1 "), "chunk-1"),
    ]
    responses.extend(["## Tóm tắt\n\nTrả lời [1] [2].", "## Tóm tắt\n\nTrả lời [1]."])

    adapter.generate_answer("Question?", evidence, findings=findings)
    assert _sent(requests[0])["findings"] == [
        {"marker": "[2]", "claim": "Ý từ nguồn 2 [99]"},
        {"marker": "[1]", "claim": "Ý từ nguồn 1"},
    ]
    adapter.generate_answer("Question?", evidence)
    assert set(_sent(requests[1]).keys()) == {"question", "evidence"}

    # Nguồn lạ hoặc claim sai chuẩn (rỗng, chỉ dấu câu, > 600 ký tự) bị chặn trước khi gọi API.
    for bad_ev, bad_findings in [
        (evidence, [ExtractedFinding("Claim", "unknown-chunk")]),
        ([], [ExtractedFinding("Claim", "chunk-1")]),
        (evidence, [ExtractedFinding("  ", "chunk-1")]),
        (evidence, [ExtractedFinding("???", "chunk-1")]),
        (evidence, [ExtractedFinding("x" * 601, "chunk-1")]),
    ]:
        with pytest.raises(ValueError):
            adapter.generate_answer("Question?", bad_ev, findings=bad_findings)
    assert len(requests) == 2


def test_mock_extraction_generation_and_input_guards(wire):
    mock = get_llm_adapter(Settings(_env_file=None, llm_provider="mock", gemini_api_key=None))
    evidence = _ev(15)
    assert mock.extract_findings("Question?", []).findings == ()
    res = mock.extract_findings("Question?", evidence, sub_questions=["Sub 1?"])
    assert res == mock.extract_findings("Question?", evidence, sub_questions=["Sub 1?"])
    assert (res.provider, res.model) == ("mock", "mock")
    assert [f.chunk_id for f in res.findings] == [f"chunk-{i}" for i in range(1, 13)]
    assert build_extract_messages("Q?", evidence[:1])[0].type == "system"
    # Nội dung nguồn rất dài hoặc trùng chunk_id trong build_prompt vẫn xử lý nhất quán.
    long_ev = [LLMEvidence("c1", "d1", "a.pdf", "x" * 2000)]
    assert len(mock.extract_findings("Question?", long_ev).findings) == 1
    dup = json.loads(build_prompt("Q?", [long_ev[0], long_ev[0]], [ExtractedFinding("C", "c1")]))
    assert dup["findings"] == [{"marker": "[1]", "claim": "C"}]
    # Mock generation vẫn giữ nguyên Markdown và không biến [99] trong claim thành citation giả.
    answer = mock.generate_answer(
        "Question?", evidence[:1], findings=[ExtractedFinding("Claim [99]", "chunk-1")]
    )
    assert "[99]" not in answer.report_markdown and "[1]" in answer.report_markdown
    for adapter in [mock, wire[0]]:
        for args in [
            ("  ", evidence[:1], ()),
            ("Q?", [LLMEvidence("  ", "d1", "a.pdf", "text")], ()),
            ("Q?", [LLMEvidence("c1", "d1", "a.pdf", "  ")], ()),
            ("Q?", evidence[:1], "not-a-sequence"),
        ]:
            with pytest.raises(ValueError):
                adapter.extract_findings(*args)
        with pytest.raises(ValueError):
            adapter.generate_answer("Q?", evidence[:1], findings=[ExtractedFinding("X", "missing")])
    assert not wire[1] and not wire[3]
