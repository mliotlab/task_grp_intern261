"""Business logic layer for support and human-handoff tickets (FR-05, FR-06)."""

from __future__ import annotations

from datetime import UTC, datetime

from support_agent.tickets.repository import TicketRepository
from support_agent.tickets.schemas import (
    InvalidStatusTransitionError,
    TicketCategory,
    TicketCreate,
    TicketNotFoundError,
    TicketPriority,
    TicketRecord,
    TicketStatus,
)

_ALLOWED_TRANSITIONS: dict[TicketStatus, set[TicketStatus]] = {
    TicketStatus.OPEN: {TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED},
    TicketStatus.IN_PROGRESS: {TicketStatus.RESOLVED},
    TicketStatus.RESOLVED: set(),
}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class TicketService:
    """Enforces ticket business rules and delegates persistence to TicketRepository."""

    def __init__(self, repository: TicketRepository) -> None:
        self._repo = repository

    def create_ticket(self, payload: TicketCreate) -> TicketRecord:
        if payload.idempotency_key:
            existing = self._repo.find_by_idempotency_key(payload.idempotency_key)
            if existing is not None:
                return existing

        priority = payload.priority
        conv_summary = (
            payload.conversation_summary.strip() if payload.conversation_summary else None
        )
        if payload.is_handoff:
            if not conv_summary or len(conv_summary) < 10:
                raise ValueError("Handoff ticket requires conversation_summary (>= 10 chars).")
            priority = TicketPriority.HIGH

        now = _utc_now_iso()
        ticket_id = f"TK-{self._repo.next_sequence():06d}"
        record = TicketRecord(
            ticket_id=ticket_id,
            session_id=payload.session_id,
            category=payload.category,
            summary=payload.summary.strip(),
            priority=priority,
            status=TicketStatus.OPEN,
            is_handoff=payload.is_handoff,
            conversation_summary=conv_summary,
            idempotency_key=payload.idempotency_key,
            created_at=now,
            updated_at=now,
        )
        return self._repo.insert(record)

    def create_handoff_ticket(
        self,
        *,
        session_id: str,
        reason: str,
        conversation_summary: str,
        idempotency_key: str | None = None,
    ) -> TicketRecord:
        """Convenience entry point for the AI `handoff_to_human` tool (FR-06)."""
        summary = reason.strip()
        if len(summary) < 10:
            summary = f"Human handoff requested: {summary}"
        return self.create_ticket(
            TicketCreate(
                session_id=session_id,
                category=TicketCategory.OTHER,
                summary=summary,
                priority=TicketPriority.HIGH,
                is_handoff=True,
                conversation_summary=conversation_summary,
                idempotency_key=idempotency_key,
            )
        )

    def get_ticket(self, ticket_id: str) -> TicketRecord:
        record = self._repo.get_by_id(ticket_id)
        if record is None:
            raise TicketNotFoundError(f"Ticket '{ticket_id}' not found.")
        return record

    def list_tickets(
        self,
        *,
        status: TicketStatus | None = None,
        priority: TicketPriority | None = None,
        is_handoff: bool | None = None,
    ) -> list[TicketRecord]:
        return self._repo.list_tickets(status=status, priority=priority, is_handoff=is_handoff)

    def update_status(self, ticket_id: str, new_status: TicketStatus) -> TicketRecord:
        current = self.get_ticket(ticket_id)
        if new_status == current.status:
            return current
        if new_status not in _ALLOWED_TRANSITIONS[current.status]:
            raise InvalidStatusTransitionError(
                f"Cannot transition ticket '{ticket_id}' from "
                f"'{current.status.value}' to '{new_status.value}'."
            )
        updated = self._repo.update_status(ticket_id, new_status, _utc_now_iso())
        if updated is None:
            raise TicketNotFoundError(f"Ticket '{ticket_id}' not found.")
        return updated
