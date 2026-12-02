"""ERA-63A: schema và LangChain/SDK thật qua HTTP giả lập, không cần API key thật."""

import json
import unicodedata
from unittest.mock import MagicMock

import httpx
import pytest
from google import genai
from langchain_core.messages import AIMessage
from langchain_google_genai import chat_models
from pydantic import ValidationError

from app.core.config import Settings
from workers.llm import LLMOutputValidationError, PlanOutput, get_llm_adapter
from workers.llm.errors import LLMAPIError, LLMRateLimitError, LLMTimeoutError
from workers.llm.prompts import build_plan_messages

QUESTIONS = ["Vai trò PDP?", "Vai trò PEP?", "PDP và PEP phối hợp ra sao?"]


@pytest.mark.parametrize("count", [3, 5])
def test_valid_count_and_order(count):
    questions = [f"Question {i}?" for i in range(count)]
    assert PlanOutput(sub_questions=questions).sub_questions == questions


def test_normalize_before_dedupe_and_count():
    questions = ["  Vai trò   PDP? ", unicodedata.normalize("NFD", "VAI TRÒ PDP"), *QUESTIONS[1:]]
    assert PlanOutput(sub_questions=[" ", *questions]).sub_questions == QUESTIONS
    five = [f"Q{i}?" for i in range(5)]
    assert PlanOutput(sub_questions=[*five, "q0!"]).sub_questions == five


@pytest.mark.parametrize(
    "value, code",
    [
        ([], "plan_invalid_count"),
        (QUESTIONS[:2], "plan_invalid_count"),
        ([f"Q{i}" for i in range(6)], "plan_invalid_count"),
        (["A?", "a", "B", "b!"], "plan_invalid_count"),
        ("not a list", "value_error"),
        ([123, *QUESTIONS], "value_error"),
        ([None, *QUESTIONS], "value_error"),
        (["???", *QUESTIONS], "value_error"),
        (["x" * 501, *QUESTIONS], "value_error"),
    ],
)
def test_invalid_schema(value, code):
    with pytest.raises(ValidationError) as caught:
        PlanOutput(sub_questions=value)
    assert caught.value.errors(include_input=False)[0]["type"] == code


def test_extra_fields_and_question_length_boundary():
    with pytest.raises(ValidationError):
        PlanOutput(sub_questions=QUESTIONS, explanation="unexpected")
    assert len(PlanOutput(sub_questions=["x" * 500, *QUESTIONS]).sub_questions[0]) == 500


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
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": result}]},
                        "finishReason": "STOP",
                    }
                ]
            },
        )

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
        gemini_api_key="fake-planning-key",
        llm_model="test-model",
        llm_timeout_seconds=3,
        llm_max_retries=1,
        llm_retry_backoff_seconds=2,
    )
    yield get_llm_adapter(settings), requests, responses, clients, sleep
    for client in clients:
        # LangChain có thể đóng client thêm lần nữa khi garbage collector thu hồi model.
        client.close.assert_called()
    transport.close()


def test_structured_request_to_validated_response(wire):
    adapter, requests, responses, _, sleep = wire
    responses.append(json.dumps({"sub_questions": QUESTIONS}))
    question = 'Giải thích {PDP} và "PEP"?'
    result = adapter.generate_plan(question)
    assert (result.sub_questions, result.provider, result.model) == (
        tuple(QUESTIONS),
        "gemini",
        "test-model",
    )
    payload = json.loads(requests[0].content)
    assert json.loads(payload["contents"][0]["parts"][0]["text"]) == {"question": question}
    config = payload["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"]["additionalProperties"] is False
    assert requests[0].extensions["timeout"]["read"] == 3
    sleep.assert_not_called()


@pytest.mark.parametrize(
    "text, expected, reason",
    [
        (json.dumps({"sub_questions": QUESTIONS[:2]}), LLMOutputValidationError, "invalid_count"),
        (
            json.dumps({"sub_questions": [f"Q{i}" for i in range(6)]}),
            LLMOutputValidationError,
            "invalid_count",
        ),
        ('{"sub_questions": "secret-input"}', LLMOutputValidationError, "schema_error"),
        ("secret-input", LLMOutputValidationError, "schema_error"),
        ("", LLMAPIError, None),
        ("  ", LLMAPIError, None),
    ],
)
def test_invalid_output_no_repair_or_payload_leak(wire, caplog, text, expected, reason):
    adapter, requests, responses, _, sleep = wire
    responses.append(text)
    with pytest.raises(expected) as caught:
        adapter.generate_plan("secret-question")
    assert caught.value.retryable is False
    assert len(requests) == 1
    sleep.assert_not_called()
    if reason:
        assert f"reason={reason}" in caplog.text
    assert all(
        s not in caplog.text + str(caught.value)
        for s in ["secret-input", "secret-question", "fake-planning-key"]
    )


def test_missing_wrapper_fails_safely(monkeypatch, wire):
    adapter = wire[0]
    for result in [None, {}, {"parsed": None, "parsing_error": None}]:
        monkeypatch.setattr(adapter, "_call_with_retry", lambda operation, value=result: value)
        with pytest.raises(LLMOutputValidationError):
            adapter.generate_plan("Question?")


@pytest.mark.parametrize("text", ["", "  "])
def test_empty_raw_without_parsing_error(monkeypatch, wire, text):
    adapter = wire[0]
    # Phòng thủ khi wrapper trả raw rỗng nhưng không cung cấp lỗi parser.
    call = MagicMock(
        return_value={"parsed": None, "parsing_error": None, "raw": AIMessage(content=text)}
    )
    monkeypatch.setattr(adapter, "_call_with_retry", call)
    with pytest.raises(LLMAPIError, match="empty or blocked") as caught:
        adapter.generate_plan("Question?")
    assert caught.value.retryable is False
    call.assert_called_once()


@pytest.mark.parametrize("outcome", ["success", "exhausted", "daily", "invalid"])
def test_rate_limit_budget(wire, outcome):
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
        responses.append(json.dumps({"sub_questions": QUESTIONS}))
        assert adapter.generate_plan("Question?").sub_questions == tuple(QUESTIONS)
    else:
        if outcome != "daily":
            responses.append(limited if outcome == "exhausted" else "invalid-json")
        expected = LLMOutputValidationError if outcome == "invalid" else LLMRateLimitError
        with pytest.raises(expected) as caught:
            adapter.generate_plan("Question?")
        assert caught.value.retryable is (outcome == "exhausted")
    assert len(requests) == (1 if outcome == "daily" else 2)
    assert sleep.call_count == (0 if outcome == "daily" else 1)


@pytest.mark.parametrize(
    "error, expected",
    [(httpx.ReadTimeout("secret"), LLMTimeoutError), (httpx.ConnectError("secret"), LLMAPIError)],
)
def test_planning_transport_errors(wire, error, expected):
    adapter, requests, responses, _, sleep = wire
    responses.append(error)
    with pytest.raises(expected) as caught:
        adapter.generate_plan("Question?")
    assert caught.value.retryable
    assert "secret" not in str(caught.value)
    assert len(requests) == 1
    sleep.assert_not_called()


def test_mock_and_blank_input_without_sdk(wire):
    mock = get_llm_adapter(Settings(_env_file=None, llm_provider="mock", gemini_api_key=None))
    question = 'Vai trò {PDP} và "PEP"?'
    result = mock.generate_plan(question)
    assert result == mock.generate_plan(question)
    assert result.provider == result.model == "mock"
    assert len(PlanOutput(sub_questions=list(result.sub_questions)).sub_questions) == 3
    assert build_plan_messages(question)[0].type == "system"
    assert len(mock.generate_plan("x" * 2000).sub_questions) == 3
    for adapter in [mock, wire[0]]:
        with pytest.raises(ValueError, match="Question"):
            adapter.generate_plan("  ")
    assert not wire[1] and not wire[3]
