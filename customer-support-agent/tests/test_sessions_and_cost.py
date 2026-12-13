"""Tests for SQLiteSessionStore (FR-07), cost tracing (NFR-07), and PII redaction (NFR-03)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.chat_api.main import create_app, get_orchestrator
from support_agent.config import get_settings
from support_agent.llm.base import Message
from support_agent.storage.sessions import SQLiteSessionStore, resolve_sessions_db_path
from support_agent.tracing import TurnTrace, estimate_cost_usd


def test_sqlite_session_isolation_window_and_clear(tmp_path: Path) -> None:
    db_path = tmp_path / "sessions.db"
    store = SQLiteSessionStore(db_path)

    for i in range(1, 5):
        store.append_turn("sess-a", f"User turn {i}", f"Assistant reply {i}")
    store.append_turn("sess-b", "Only message in B", "Reply for B")

    # Persistence across re-instantiation + strict max_turns windowing
    reopened = SQLiteSessionStore(db_path)
    recent_a = reopened.get_recent_turns("sess-a", max_turns=2)
    assert [m["content"] for m in recent_a] == [
        "User turn 3",
        "Assistant reply 3",
        "User turn 4",
        "Assistant reply 4",
    ]
    assert reopened.history("sess-a", max_turns=0) == []

    # Strict isolation between session_ids
    recent_b = reopened.get_recent_turns("sess-b", max_turns=6)
    assert len(recent_b) == 2
    assert all("turn" not in m["content"] for m in recent_b)

    # Clear deletes only the targeted session
    assert reopened.clear("sess-a") == 8
    assert reopened.history("sess-a", max_turns=6) == []
    assert len(reopened.history("sess-b", max_turns=6)) == 2


def test_sqlite_session_redacts_emails_and_resolves_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db_file = tmp_path / "env_sessions.db"
    monkeypatch.setenv("SESSIONS_DB_PATH", str(db_file))
    assert resolve_sessions_db_path() == db_file

    store = SQLiteSessionStore()
    store.append_turn(
        "sess-pii",
        "Check order for alice@example.com and bob%40shopx.vn",
        "Noted for bob%40shopx.vn",
    )
    turns = store.get_recent_turns("sess-pii", max_turns=6)
    dumped = json.dumps(turns)
    assert "alice@example.com" not in dumped
    assert "bob%40shopx.vn" not in dumped
    assert "[REDACTED]" in dumped


def test_cost_estimation_ollama_zero_and_paid_api() -> None:
    assert estimate_cost_usd(800, 400, 0.0, 0.0) == 0.0
    assert estimate_cost_usd(1000, 500, 0.00015, 0.0006) == pytest.approx(0.00045)

    local_trace = TurnTrace(session_id="s-local", prompt_version="v2", model="qwen2.5:3b")
    local_trace.add_usage_per_1k(600, 200, 0.0, 0.0)
    local_payload = local_trace.to_dict()
    assert local_payload["estimated_cost_usd"] == 0.0
    assert local_payload["cost_status"] == "estimated"

    paid_trace = TurnTrace(session_id="s-paid", prompt_version="v2", model="gpt-4o-mini")
    paid_trace.add_usage_per_1k(1000, 500, 0.00015, 0.0006)
    paid_payload = paid_trace.to_dict()
    assert paid_payload["estimated_cost_usd"] == pytest.approx(0.00045)
    assert paid_payload["cost_status"] == "estimated"


def test_chat_api_persists_session_and_logs_cost_without_email_leak(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sessions_db = tmp_path / "api_sessions.db"
    monkeypatch.setenv("SESSIONS_DB_PATH", str(sessions_db))
    monkeypatch.setenv("LLM_INPUT_COST_PER_1K", "0.001")
    monkeypatch.setenv("LLM_OUTPUT_COST_PER_1K", "0.002")
    get_settings.cache_clear()
    get_orchestrator.cache_clear()
    try:
        client = TestClient(create_app())
        capsys.readouterr()
        res = client.post(
            "/v1/chat",
            json={
                "session_id": "sess-api-1",
                "message": "Email cua toi la secret%40shopx.vn",
            },
        )
        assert res.status_code == 200
        assert sessions_db.is_file()

        store = SQLiteSessionStore(sessions_db)
        turns = store.get_recent_turns("sess-api-1", max_turns=6)
        assert len(turns) == 2

        stdout_text = capsys.readouterr().out
        trace_lines = [
            json.loads(line) for line in stdout_text.splitlines() if line.strip().startswith("{")
        ]
        trace_entries = [e for e in trace_lines if e.get("logger") == "support_agent.trace"]
        assert trace_entries
        trace = trace_entries[-1]["trace"]
        for field in (
            "prompt_version",
            "tokens_in",
            "tokens_out",
            "estimated_cost_usd",
            "step_latency_ms",
            "tools_called",
            "retrieved_doc_ids",
        ):
            assert field in trace
        assert trace["estimated_cost_usd"] is not None
        assert "secret%40shopx.vn" not in stdout_text
    finally:
        get_orchestrator.cache_clear()
        get_settings.cache_clear()


def test_sqlite_session_long_history_sql_window(tmp_path: Path) -> None:
    store = SQLiteSessionStore(tmp_path / "long_sessions.db")
    for i in range(1, 51):
        store.append_turn("sess-long", f"User {i}", f"Assistant {i}")
    # Append an extra assistant follow-up on the final turn
    store.append("sess-long", Message("assistant", "Follow-up 50"))

    recent = store.get_recent_turns("sess-long", max_turns=3)
    assert [m["content"] for m in recent] == [
        "User 48",
        "Assistant 48",
        "User 49",
        "Assistant 49",
        "User 50",
        "Assistant 50",
        "Follow-up 50",
    ]
    # Single-turn window and oversized window both behave consistently
    last_one = store.history("sess-long", max_turns=1)
    assert [m.content for m in last_one] == ["User 50", "Assistant 50", "Follow-up 50"]
    assert len(store.history("sess-long", max_turns=60)) == 101
