"""Unit tests for SQLite TicketRepository (ADR-0005)."""

from __future__ import annotations

from pathlib import Path

import pytest

from support_agent.tickets import (
    TicketCategory,
    TicketPriority,
    TicketRecord,
    TicketRepository,
    TicketStatus,
    resolve_tickets_db_path,
)


def _make_record(
    ticket_id: str,
    *,
    priority: TicketPriority = TicketPriority.MEDIUM,
    is_handoff: bool = False,
    idem: str | None = None,
) -> TicketRecord:
    return TicketRecord(
        ticket_id=ticket_id,
        session_id="sess-repo",
        category=TicketCategory.SHIPPING,
        summary="Package delayed beyond estimated delivery date.",
        priority=priority,
        status=TicketStatus.OPEN,
        is_handoff=is_handoff,
        conversation_summary="Customer asked for escalation." if is_handoff else None,
        idempotency_key=idem,
        created_at="2026-12-03T00:00:00+00:00",
        updated_at="2026-12-03T00:00:00+00:00",
    )


def test_repository_crud_and_filters(tmp_path: Path) -> None:
    repo = TicketRepository(tmp_path / "tickets.db")
    assert repo.next_sequence() == 1
    assert repo.get_by_id("TK-000001") is None

    r1 = repo.insert(_make_record("TK-000001", idem="idem-1"))
    r2 = repo.insert(_make_record("TK-000002", priority=TicketPriority.HIGH, is_handoff=True))
    assert repo.next_sequence() == 3
    assert repo.find_by_idempotency_key("idem-1") == r1
    assert repo.get_by_id("TK-000002") == r2

    handoffs = repo.list_tickets(priority=TicketPriority.HIGH, is_handoff=True)
    assert [t.ticket_id for t in handoffs] == ["TK-000002"]

    updated = repo.update_status("TK-000001", TicketStatus.RESOLVED, "2026-12-03T01:00:00+00:00")
    assert updated is not None and updated.status == TicketStatus.RESOLVED
    assert repo.list_tickets(status=TicketStatus.RESOLVED)[0].ticket_id == "TK-000001"
    assert (
        repo.update_status("TK-999999", TicketStatus.RESOLVED, "2026-12-03T01:00:00+00:00") is None
    )


def test_resolve_tickets_db_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom = tmp_path / "custom.db"
    monkeypatch.setenv("TICKETS_DB_PATH", str(custom))
    assert resolve_tickets_db_path() == custom
