"""HTTP Router for Ticket Service endpoints (/v1/tickets) inside chat_api (ADR-0005)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query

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

_TICKET_CREATE_EXAMPLES: dict[str, dict[str, Any]] = {
    "standard_ticket": {
        "summary": "Create a standard support ticket (FR-05)",
        "value": {
            "session_id": "demo-session-03",
            "category": "return_refund",
            "summary": "Khách yêu cầu đổi sản phẩm bị lỗi cảm biến trong 7 ngày.",
            "priority": "medium",
            "is_handoff": False,
        },
    },
    "human_handoff": {
        "summary": "Create a high-priority handoff ticket (FR-06)",
        "value": {
            "session_id": "demo-session-04",
            "category": "shipping",
            "summary": "Khách bức xúc đơn giao trễ và yêu cầu gặp nhân viên ngay.",
            "priority": "high",
            "is_handoff": True,
            "conversation_summary": "Khách phản ánh đơn SX-000001 trễ 4 ngày và cần hỗ trợ gấp.",
            "idempotency_key": "handoff-demo-001",
        },
    },
}

_TICKET_STATUS_EXAMPLES: dict[str, dict[str, Any]] = {
    "in_progress": {
        "summary": "Assign ticket to an agent (open -> in_progress)",
        "value": {"status": "in_progress"},
    },
    "resolved": {
        "summary": "Resolve ticket (open/in_progress -> resolved)",
        "value": {"status": "resolved"},
    },
}

_TICKET_RECORD_EXAMPLE: dict[str, Any] = {
    "ticket_id": "TK-000001",
    "session_id": "demo-session-04",
    "category": "shipping",
    "summary": "Khách bức xúc đơn giao trễ và yêu cầu gặp nhân viên ngay.",
    "priority": "high",
    "status": "open",
    "is_handoff": True,
    "conversation_summary": "Khách phản ánh đơn SX-000001 trễ 4 ngày và cần hỗ trợ gấp.",
    "idempotency_key": "handoff-demo-001",
    "created_at": "2026-12-15T10:00:00+00:00",
    "updated_at": "2026-12-15T10:00:00+00:00",
}


@lru_cache
def get_ticket_service() -> TicketService:
    return TicketService(TicketRepository())


@router.post(
    "",
    response_model=TicketRecord,
    status_code=201,
    summary="Create a support or human-handoff ticket",
    responses={
        201: {"content": {"application/json": {"example": _TICKET_RECORD_EXAMPLE}}},
        422: {"description": "Invalid ticket payload or domain validation failure."},
    },
)
def create_ticket(
    body: Annotated[TicketCreate, Body(openapi_examples=_TICKET_CREATE_EXAMPLES)],
    service: TicketService = Depends(get_ticket_service),
) -> TicketRecord:
    try:
        return service.create_ticket(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get(
    "",
    response_model=list[TicketRecord],
    summary="List tickets with optional filters",
    responses={200: {"content": {"application/json": {"example": [_TICKET_RECORD_EXAMPLE]}}}},
)
def list_tickets(
    status: TicketStatus | None = Query(default=None, description="Filter by ticket status."),
    priority: TicketPriority | None = Query(default=None, description="Filter by priority."),
    is_handoff: bool | None = Query(default=None, description="Filter human-handoff tickets."),
    service: TicketService = Depends(get_ticket_service),
) -> list[TicketRecord]:
    return service.list_tickets(status=status, priority=priority, is_handoff=is_handoff)


@router.get(
    "/{ticket_id}",
    response_model=TicketRecord,
    summary="Get ticket details by ID",
    responses={
        200: {"content": {"application/json": {"example": _TICKET_RECORD_EXAMPLE}}},
        404: {
            "description": "Ticket not found.",
            "content": {"application/json": {"example": {"detail": "Ticket not found: TK-999999"}}},
        },
    },
)
def get_ticket(
    ticket_id: Annotated[str, Path(description="Ticket identifier.", examples=["TK-000001"])],
    service: TicketService = Depends(get_ticket_service),
) -> TicketRecord:
    try:
        return service.get_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.patch(
    "/{ticket_id}",
    response_model=TicketRecord,
    summary="Update ticket status (open -> in_progress -> resolved)",
    responses={
        200: {"content": {"application/json": {"example": _TICKET_RECORD_EXAMPLE}}},
        404: {
            "description": "Ticket not found.",
            "content": {"application/json": {"example": {"detail": "Ticket not found: TK-999999"}}},
        },
        409: {
            "description": "Invalid ticket status transition.",
            "content": {
                "application/json": {
                    "example": {"detail": "Invalid transition from resolved to open"}
                }
            },
        },
        422: {"description": "Invalid status enum value."},
    },
)
def update_ticket_status(
    ticket_id: Annotated[str, Path(description="Ticket identifier.", examples=["TK-000001"])],
    body: Annotated[TicketStatusUpdate, Body(openapi_examples=_TICKET_STATUS_EXAMPLES)],
    service: TicketService = Depends(get_ticket_service),
) -> TicketRecord:
    try:
        return service.update_status(ticket_id, body.status)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except InvalidStatusTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
