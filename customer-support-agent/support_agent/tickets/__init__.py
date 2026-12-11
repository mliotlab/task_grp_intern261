"""3-layer Ticket Service package (schemas, SQLite repository, business service)."""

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
from support_agent.tickets.service import TicketService

__all__ = [
    "InvalidStatusTransitionError",
    "TicketCategory",
    "TicketCreate",
    "TicketNotFoundError",
    "TicketPriority",
    "TicketRecord",
    "TicketRepository",
    "TicketService",
    "TicketStatus",
    "TicketStatusUpdate",
    "resolve_tickets_db_path",
]
