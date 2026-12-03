"""Tools `create_ticket` (FR-05) and `handoff_to_human` (FR-06)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from support_agent.tools.registry import Tool, ToolError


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


class CreateTicketArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: TicketCategory
    summary: str = Field(min_length=10, max_length=1000)
    priority: TicketPriority = TicketPriority.MEDIUM


class HandoffArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=1000)
    conversation_summary: str = Field(min_length=10, max_length=2000)


def create_ticket(category: str, summary: str, priority: str) -> dict[str, Any]:
    """Direct calls lack trusted session identity; orchestrator uses BackendTicketGateway."""
    raise ToolError("Ticket creation requires a server-bound session and request ID")


def handoff_to_human(reason: str, conversation_summary: str) -> dict[str, Any]:
    """Direct calls lack trusted session identity; orchestrator uses BackendTicketGateway."""
    raise ToolError("Handoff requires a server-bound session and request ID")


CREATE_TICKET = Tool(
    name="create_ticket",
    description="Create a support ticket and return its id to the customer.",
    args_model=CreateTicketArgs,
    func=create_ticket,
)

HANDOFF = Tool(
    name="handoff_to_human",
    description=(
        "Transfer the conversation to a human agent when the customer asks for a person, is very "
        "upset, the request is out of scope, or the agent could not help after 2 turns."
    ),
    args_model=HandoffArgs,
    func=handoff_to_human,
)
