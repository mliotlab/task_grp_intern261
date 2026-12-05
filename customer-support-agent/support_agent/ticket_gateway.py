"""Adapter to Backend PR #149. Session and retry identity are owned by the server."""

from __future__ import annotations

import hashlib
from typing import Any, Protocol

from pydantic import BaseModel, Field

from support_agent.tools.registry import ToolError
from support_agent.tools.ticket import CreateTicketArgs, HandoffArgs
from support_agent.tracing import redact_emails


class TicketReceipt(BaseModel):
    ticket_id: str = Field(pattern=r"^TK-[0-9]{6,}$")
    session_id: str
    is_handoff: bool
    priority: str


class TicketGateway(Protocol):
    def execute(
        self, name: str, arguments: dict[str, Any], *, session_id: str, request_id: str
    ) -> TicketReceipt: ...


class BackendTicketGateway:
    def __init__(self, service: Any = None) -> None:
        self.service = service

    def execute(
        self, name: str, arguments: dict[str, Any], *, session_id: str, request_id: str
    ) -> TicketReceipt:
        if name not in {"create_ticket", "handoff_to_human"}:
            raise ToolError("Unsupported ticket tool")
        try:
            # Backend owns these modules, schemas, DB path and persistence.
            from support_agent.tickets.repository import TicketRepository
            from support_agent.tickets.schemas import TicketCreate
            from support_agent.tickets.service import TicketService
        except ImportError:
            raise ToolError("Ticket Service dependency is not installed") from None
        service = self.service or TicketService(TicketRepository())
        key = hashlib.sha256(f"{session_id}\0{request_id}\0{name}".encode()).hexdigest()
        clean = redact_emails(arguments)
        if name == "handoff_to_human":
            args = HandoffArgs.model_validate(clean)
            record = service.create_handoff_ticket(
                session_id=session_id, idempotency_key=key, **args.model_dump()
            )
            expected_reason = (
                args.reason if len(args.reason) >= 10 else f"Human handoff requested: {args.reason}"
            )
            if record.summary != expected_reason:
                raise ToolError("Request ID reused with a different handoff reason")
        else:
            args = CreateTicketArgs.model_validate(clean)
            record = service.create_ticket(
                TicketCreate(session_id=session_id, idempotency_key=key, **args.model_dump())
            )
            if record.summary != args.summary or record.category != args.category:
                raise ToolError("Request ID reused with a different ticket payload")
        receipt = TicketReceipt.model_validate(record.model_dump())
        if receipt.session_id != session_id or receipt.is_handoff != (name == "handoff_to_human"):
            raise ToolError("Ticket receipt does not match the request")
        if receipt.is_handoff and receipt.priority != "high":
            raise ToolError("Handoff receipt must have high priority")
        return receipt
