"""Pydantic contracts and domain errors for the Ticket Service (FR-05, FR-06)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class TicketCategory(StrEnum):
    SHIPPING = "shipping"
    RETURN_REFUND = "return_refund"
    PAYMENT = "payment"
    WARRANTY = "warranty"
    ACCOUNT = "account"
    OTHER = "other"


class TicketPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TicketStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"


class TicketCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    session_id: str = Field(min_length=1, max_length=128)
    category: TicketCategory = TicketCategory.OTHER
    summary: str = Field(min_length=10, max_length=1000)
    priority: TicketPriority = TicketPriority.MEDIUM
    is_handoff: bool = False
    conversation_summary: str | None = Field(default=None, max_length=2000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class TicketStatusUpdate(BaseModel):
    status: TicketStatus


class TicketRecord(BaseModel):
    ticket_id: str
    session_id: str
    category: TicketCategory
    summary: str
    priority: TicketPriority
    status: TicketStatus
    is_handoff: bool
    conversation_summary: str | None = None
    idempotency_key: str | None = None
    created_at: str
    updated_at: str


class TicketNotFoundError(LookupError):
    """Raised when a ticket_id does not exist."""


class InvalidStatusTransitionError(ValueError):
    """Raised when a requested ticket status transition is not allowed."""
