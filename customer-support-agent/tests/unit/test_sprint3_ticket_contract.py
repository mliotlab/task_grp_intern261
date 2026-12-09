import pytest
from pydantic import ValidationError

from support_agent.ticket_gateway import BackendTicketGateway, TicketReceipt
from support_agent.tools.registry import ToolError
from support_agent.tools.ticket import CreateTicketArgs, HandoffArgs
from support_agent.tracing import redact_emails


def test_model_cannot_override_session_or_idempotency():
    for field in ("session_id", "idempotency_key", "status", "ticket_id", "is_handoff"):
        with pytest.raises(ValidationError):
            CreateTicketArgs.model_validate(
                {
                    "category": "shipping",
                    "summary": "Package arrived damaged",
                    field: "override",
                }
            )
    with pytest.raises(ValidationError):
        HandoffArgs(reason="", conversation_summary="Full conversation summary")
    with pytest.raises(ValidationError):
        CreateTicketArgs(category="shipping", summary="          ")
    with pytest.raises(ValidationError):
        TicketReceipt(ticket_id="invented", session_id="s", is_handoff=True, priority="high")


def test_unsupported_ticket_tool_is_rejected_before_backend_import():
    with pytest.raises(ToolError, match="Unsupported"):
        BackendTicketGateway().execute("delete_everything", {}, session_id="s", request_id="r")


def test_unicode_email_is_fully_redacted_in_ticket_and_history_data():
    payload = {
        "summary": "Khách nguyễn@example.com cần hỗ trợ",
        "history": ["tú%40shopx.vn", "john.o'neil@example.com"],
    }
    redacted = redact_emails(payload)
    assert redacted == {
        "summary": "Khách [REDACTED] cần hỗ trợ",
        "history": ["[REDACTED]", "[REDACTED]"],
    }
