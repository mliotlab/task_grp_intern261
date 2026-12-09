"""Unit tests for Streamlit UI HTTP client (FR-08)."""

from __future__ import annotations

import json
import runpy
import sys
import types
from pathlib import Path

import httpx
import pytest

from services.ui.api_client import (
    ApiClientError,
    SupportApiClient,
    resolve_chat_api_url,
)


def test_resolve_chat_api_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHAT_API_URL", raising=False)
    assert resolve_chat_api_url() == "http://localhost:8000"
    monkeypatch.setenv("CHAT_API_URL", "http://chat-api:8000/")
    assert resolve_chat_api_url() == "http://chat-api:8000"


def test_api_client_chat_tickets_and_patch() -> None:
    seen: list[tuple[str, str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path == "/v1/chat":
            payload = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "session_id": payload["session_id"],
                    "answer": "OK",
                    "citations": [],
                },
            )
        if request.url.path == "/v1/tickets" and request.method == "GET":
            return httpx.Response(200, json=[{"ticket_id": "TK-000001", "status": "open"}])
        if request.url.path == "/v1/tickets/TK-000001" and request.method == "PATCH":
            return httpx.Response(200, json={"ticket_id": "TK-000001", "status": "resolved"})
        return httpx.Response(404, json={"detail": "Not found"})

    client = SupportApiClient("http://test", transport=httpx.MockTransport(handler))
    chat_res = client.send_chat("sess-1", "Hello")
    assert chat_res["answer"] == "OK"

    tickets = client.list_tickets(status="open", priority="high", is_handoff=True)
    assert tickets[0]["ticket_id"] == "TK-000001"
    assert seen[1] == (
        "GET",
        "/v1/tickets",
        {"status": "open", "priority": "high", "is_handoff": "true"},
    )

    updated = client.update_ticket_status("TK-000001", "resolved")
    assert updated["status"] == "resolved"


def test_api_client_error_handling() -> None:
    def err_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/tickets":
            return httpx.Response(404, json={"detail": "Ticket endpoint not available"})
        raise httpx.ConnectError("connection refused", request=request)

    client = SupportApiClient("http://test", transport=httpx.MockTransport(err_handler))
    with pytest.raises(ApiClientError) as http_exc:
        client.list_tickets()
    assert http_exc.value.status_code == 404
    assert "Ticket endpoint not available" in str(http_exc.value)

    with pytest.raises(ApiClientError) as net_exc:
        client.send_chat("sess-1", "Hi")
    assert net_exc.value.status_code is None


@pytest.mark.parametrize(
    ("filename", "expected_page"),
    [
        ("chat_app.py", "chat"),
        ("admin_app.py", "admin"),
    ],
)
def test_ui_entrypoints_only_delegate_to_run_app(
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    expected_page: str,
) -> None:
    called: list[str] = []
    fake_app = types.ModuleType("app")
    fake_app.run_app = lambda default_page="chat": called.append(default_page)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app", fake_app)
    monkeypatch.setitem(sys.modules, "services.ui.app", fake_app)

    script_path = Path(__file__).resolve().parent.parent / "services" / "ui" / filename
    runpy.run_path(str(script_path), run_name="__main__")

    assert called == [expected_page]
