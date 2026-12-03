"""Ticket persistence package (schemas and SQLite repository)."""

from support_agent.tickets.repository import TicketRepository, resolve_tickets_db_path
from support_agent.tickets.schemas import (
    InvalidStatusTransitionError,
    TicketCategory,
    TicketCreate,
    TicketNotFoundError,
    TicketPriority,
    TicketRecord,
    TicketStatus,
    TicketStatusUpdate,
)

__all__ = [
    "InvalidStatusTransitionError",
    "TicketCategory",
    "TicketCreate",
    "TicketNotFoundError",
    "TicketPriority",
    "TicketRecord",
    "TicketRepository",
    "TicketStatus",
    "TicketStatusUpdate",
    "resolve_tickets_db_path",
]
