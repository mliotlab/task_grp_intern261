"""HTTP Router for Ticket Service endpoints (/v1/tickets) inside chat_api (ADR-0005)."""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query

from support_agent.tickets import (
    InvalidStatusTransitionError,
    TicketCreate,
    TicketNotFoundError,
    TicketPriority,
    TicketRecord,
    TicketRepository,
    TicketService,
    TicketStatus,
    TicketStatusUpdate,
)

router = APIRouter(prefix="/v1/tickets", tags=["tickets"])


@lru_cache
def get_ticket_service() -> TicketService:
    return TicketService(TicketRepository())


@router.post("", response_model=TicketRecord, status_code=201)
def create_ticket(
    body: TicketCreate,
    service: TicketService = Depends(get_ticket_service),
) -> TicketRecord:
    try:
        return service.create_ticket(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("", response_model=list[TicketRecord])
def list_tickets(
    status: TicketStatus | None = Query(default=None),
    priority: TicketPriority | None = Query(default=None),
    is_handoff: bool | None = Query(default=None),
    service: TicketService = Depends(get_ticket_service),
) -> list[TicketRecord]:
    return service.list_tickets(status=status, priority=priority, is_handoff=is_handoff)


@router.get("/{ticket_id}", response_model=TicketRecord)
def get_ticket(
    ticket_id: str,
    service: TicketService = Depends(get_ticket_service),
) -> TicketRecord:
    try:
        return service.get_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.patch("/{ticket_id}", response_model=TicketRecord)
def update_ticket_status(
    ticket_id: str,
    body: TicketStatusUpdate,
    service: TicketService = Depends(get_ticket_service),
) -> TicketRecord:
    try:
        return service.update_status(ticket_id, body.status)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
