from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.chat_api.main import create_app, get_orchestrator
from support_agent.config import get_settings
from support_agent.logging_config import JsonFormatter
from support_agent.tracing import TurnTrace


def test_health(chat_client: TestClient) -> None:
    resp = chat_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert "X-Request-ID" in resp.headers


def test_chat_returns_contract(chat_client: TestClient) -> None:
    resp = chat_client.post("/v1/chat", json={"session_id": "s1", "message": "Hello"})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {
        "session_id",
        "answer",
        "citations",
        "actions",
        "handoff",
        "trace_id",
    }
    assert body["session_id"] == "s1"


def test_chat_rejects_empty_message(chat_client: TestClient) -> None:
    resp = chat_client.post("/v1/chat", json={"session_id": "s1", "message": ""})
    assert resp.status_code == 422


def test_chat_links_request_id_to_trace_id(chat_client: TestClient) -> None:
    resp = chat_client.post(
        "/v1/chat",
        headers={"X-Request-ID": "req-abc-123"},
        json={"session_id": "s1", "message": "Hello"},
    )
    assert resp.status_code == 200
    assert resp.headers["X-Request-ID"] == "req-abc-123"
    assert resp.json()["trace_id"] == "req-abc-123"


def test_chat_generates_trace_id_when_request_id_blank(chat_client: TestClient) -> None:
    resp = chat_client.post(
        "/v1/chat",
        headers={"X-Request-ID": "   "},
        json={"session_id": "s1", "message": "Hello"},
    )
    assert resp.status_code == 200
    req_id = resp.headers["X-Request-ID"]
    assert req_id.strip() != ""
    assert resp.json()["trace_id"] == req_id


def test_chat_unhandled_error_returns_clean_500_without_stack_trace() -> None:
    class FailingOrchestrator:
        def handle(self, body, *, trace_id: str | None = None):
            raise RuntimeError("sensitive internal detail")

    app = create_app()
    app.dependency_overrides[get_orchestrator] = lambda: FailingOrchestrator()
    client = TestClient(app, raise_server_exceptions=False)

    resp = client.post(
        "/v1/chat",
        headers={"X-Request-ID": "req-err-500"},
        json={"session_id": "s1", "message": "Hello"},
    )
    assert resp.status_code == 500
    assert resp.headers["X-Request-ID"] == "req-err-500"
    assert resp.json() == {"detail": "Internal server error", "trace_id": "req-err-500"}
    assert "sensitive internal detail" not in resp.text
    assert "Traceback" not in resp.text


def test_chat_returns_503_when_real_provider_missing_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("VECTOR_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    get_orchestrator.cache_clear()
    try:
        client = TestClient(create_app())
        resp = client.post("/v1/chat", json={"session_id": "s1", "message": "Hello"})
        assert resp.status_code == 503
    finally:
        get_settings.cache_clear()
        get_orchestrator.cache_clear()


def test_turn_trace_json_log_redacts_email_and_records_latency_and_cost_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    trace = TurnTrace(
        session_id="s1",
        prompt_version="v2",
        trace_id="trace-xyz",
        model="mock",
        tool_results=["checked customer001@example.com"],
    )
    with trace.step("retrieve"):
        pass

    with caplog.at_level(logging.INFO, logger="support_agent.trace"):
        trace.emit()

    assert len(caplog.records) == 1
    formatted = JsonFormatter().format(caplog.records[0])
    parsed = json.loads(formatted)
    assert parsed["msg"] == "turn_trace"
    assert parsed["trace"]["trace_id"] == "trace-xyz"
    assert parsed["trace"]["latency_ms"] >= 0.0
    assert parsed["trace"]["cost_status"] == "mock_provider"
    assert "customer001@example.com" not in formatted
    assert "[REDACTED]" in formatted
