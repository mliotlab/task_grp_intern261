"""Unit and API tests for 3-layer Ticket Service (FR-05, FR-06, ADR-0005)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.chat_api.main import create_app
from services.chat_api.routers.tickets import get_ticket_service
from support_agent.tickets import (
    InvalidStatusTransitionError,
    TicketCategory,
    TicketCreate,
    TicketNotFoundError,
    TicketPriority,
    TicketRecord,
    TicketRepository,
    TicketService,
    TicketStatus,
)


@pytest.fixture
def ticket_service(tmp_path: Path) -> TicketService:
    return TicketService(TicketRepository(tmp_path / "tickets.db"))


@pytest.fixture
def ticket_client(ticket_service: TicketService) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_ticket_service] = lambda: ticket_service
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_service_create_handoff_and_idempotency(ticket_service: TicketService) -> None:
    first = ticket_service.create_ticket(
        TicketCreate(
            session_id="sess-1",
            category=TicketCategory.SHIPPING,
            summary="Package delayed beyond estimated delivery date.",
            priority=TicketPriority.MEDIUM,
            idempotency_key="idem-001",
        )
    )
    dup = ticket_service.create_ticket(
        TicketCreate(
            session_id="sess-1",
            category=TicketCategory.SHIPPING,
            summary="Duplicate retry payload for the same issue.",
            idempotency_key="idem-001",
        )
    )
    assert first.ticket_id == "TK-000001"
    assert dup.ticket_id == first.ticket_id
    assert len(ticket_service.list_tickets()) == 1

    handoff = ticket_service.create_handoff_ticket(
        session_id="sess-2",
        reason="Customer requested human agent",
        conversation_summary="Customer asked twice about damaged item refund.",
    )
    assert handoff.ticket_id == "TK-000002"
    assert handoff.is_handoff is True
    assert handoff.priority == TicketPriority.HIGH


def test_service_validation_and_transitions(ticket_service: TicketService) -> None:
    with pytest.raises(ValueError):
        ticket_service.create_ticket(
            TicketCreate(
                session_id="sess-3",
                summary="Need human escalation immediately.",
                is_handoff=True,
            )
        )
    with pytest.raises(TicketNotFoundError):
        ticket_service.get_ticket("TK-999999")

    t = ticket_service.create_ticket(
        TicketCreate(session_id="sess-3", summary="Refund request for broken item.")
    )
    t = ticket_service.update_status(t.ticket_id, TicketStatus.IN_PROGRESS)
    t = ticket_service.update_status(t.ticket_id, TicketStatus.RESOLVED)
    assert t.status == TicketStatus.RESOLVED
    assert ticket_service.update_status(t.ticket_id, TicketStatus.RESOLVED).status == (
        TicketStatus.RESOLVED
    )
    with pytest.raises(InvalidStatusTransitionError):
        ticket_service.update_status(t.ticket_id, TicketStatus.OPEN)


def test_router_crud_filters_and_errors(ticket_client: TestClient) -> None:
    r1 = ticket_client.post(
        "/v1/tickets",
        json={
            "session_id": "s-10",
            "category": "warranty",
            "summary": "Headphones stopped charging after two weeks.",
            "priority": "low",
            "idempotency_key": "req-10",
        },
    )
    assert r1.status_code == 201
    tid1 = r1.json()["ticket_id"]
    assert tid1 == "TK-000001"

    r1_retry = ticket_client.post(
        "/v1/tickets",
        json={
            "session_id": "s-10",
            "category": "warranty",
            "summary": "Headphones stopped charging after two weeks.",
            "idempotency_key": "req-10",
        },
    )
    assert r1_retry.status_code == 201
    assert r1_retry.json()["ticket_id"] == tid1

    r2 = ticket_client.post(
        "/v1/tickets",
        json={
            "session_id": "s-11",
            "category": "other",
            "summary": "Upset customer asking to speak with a manager.",
            "priority": "low",
            "is_handoff": True,
            "conversation_summary": "Customer reported missing parcel and demanded escalation.",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["priority"] == "high"

    filtered = ticket_client.get("/v1/tickets", params={"is_handoff": "true", "priority": "high"})
    assert filtered.status_code == 200
    assert [t["ticket_id"] for t in filtered.json()] == [r2.json()["ticket_id"]]

    assert ticket_client.get(f"/v1/tickets/{tid1}").status_code == 200
    assert ticket_client.get("/v1/tickets/TK-404404").status_code == 404

    p1 = ticket_client.patch(f"/v1/tickets/{tid1}", json={"status": "in_progress"})
    p2 = ticket_client.patch(f"/v1/tickets/{tid1}", json={"status": "resolved"})
    assert p1.status_code == 200 and p2.status_code == 200
    assert ticket_client.patch(f"/v1/tickets/{tid1}", json={"status": "open"}).status_code == 409
    assert (
        ticket_client.patch("/v1/tickets/TK-404404", json={"status": "resolved"}).status_code == 404
    )
    assert (
        ticket_client.post("/v1/tickets", json={"session_id": "s", "summary": "short"}).status_code
        == 422
    )


def test_env_path_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    db_file = tmp_path / "env_tickets.db"
    monkeypatch.setenv("TICKETS_DB_PATH", str(db_file))
    get_ticket_service.cache_clear()
    try:
        svc = get_ticket_service()
        created = svc.create_ticket(
            TicketCreate(session_id="s-env", summary="Verify env path creates sqlite file.")
        )
        assert db_file.is_file()
        assert created.ticket_id == "TK-000001"
    finally:
        get_ticket_service.cache_clear()


def test_concurrent_idempotent_retries_return_single_ticket(
    ticket_service: TicketService,
) -> None:
    workers = 8
    barrier = threading.Barrier(workers)

    def _create(idx: int) -> TicketRecord:
        barrier.wait()
        return ticket_service.create_ticket(
            TicketCreate(
                session_id="sess-race",
                category=TicketCategory.SHIPPING,
                summary=f"Concurrent retry attempt {idx} for delayed order.",
                idempotency_key="idem-concurrent-001",
            )
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_create, range(workers)))

    assert {rec.ticket_id for rec in results} == {"TK-000001"}
    assert len(ticket_service.list_tickets()) == 1


def test_concurrent_distinct_ticket_creations_assign_unique_ids(
    ticket_service: TicketService,
) -> None:
    workers = 10
    barrier = threading.Barrier(workers)

    def _create(idx: int) -> TicketRecord:
        barrier.wait()
        return ticket_service.create_ticket(
            TicketCreate(
                session_id=f"sess-par-{idx}",
                category=TicketCategory.SHIPPING,
                summary=f"Parallel ticket creation request number {idx}.",
            )
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_create, range(workers)))

    ticket_ids = {rec.ticket_id for rec in results}
    assert ticket_ids == {f"TK-{i:06d}" for i in range(1, workers + 1)}
    assert len(ticket_service.list_tickets()) == workers
