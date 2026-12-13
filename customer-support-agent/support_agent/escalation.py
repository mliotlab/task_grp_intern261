"""Authorize a support mutation from the current user request and trusted session context."""

from __future__ import annotations

import sqlite3

from support_agent.guardrails import plain_text
from support_agent.llm.base import Message
from support_agent.schemas import AgentAction, ChatResponse
from support_agent.ticket_gateway import TicketGateway
from support_agent.tools.registry import ToolError
from support_agent.tracing import TurnTrace, redact_emails


def ticket_category(text: str) -> str:
    text = plain_text(text)
    groups = {
        "return_refund": ("return", "refund", "doi tra", "hoan tien"),
        "payment": ("payment", "charged", "thanh toan", "tru tien"),
        "warranty": ("warranty", "bao hanh"),
        "account": ("account", "tai khoan", "dang nhap"),
        "shipping": ("deliver", "shipping", "package", "don hang", "giao", "van chuyen"),
    }
    return next((key for key, terms in groups.items() if any(t in text for t in terms)), "other")


def create_support_ticket(
    gateway: TicketGateway,
    text: str,
    history: list[Message],
    response: ChatResponse,
    trace: TurnTrace,
    *,
    handoff: bool,
    reason: str,
    tool_budget: int,
) -> None:
    name = "handoff_to_human" if handoff else "create_ticket"
    summary = str(redact_emails(text)).strip()
    if not handoff and (len(summary) < 20 or ticket_category(text) == "other"):
        response.answer = "Please describe the ShopX issue to include in the support ticket."
        return
    if tool_budget < 1:
        response.answer = "Support ticket creation is unavailable. Please try again later."
        return
    arguments = {"category": ticket_category(text), "summary": summary[:1000], "priority": "medium"}
    if handoff:
        conversation = "\n".join(f"{m.role}: {m.content}" for m in history)
        conversation = str(redact_emails(conversation + "\nuser: " + summary))[-2000:]
        arguments = {"reason": reason, "conversation_summary": conversation}
    trace.tools_called.append(name)
    try:
        with trace.step("ticket_tool"):
            receipt = gateway.execute(
                name, arguments, session_id=response.session_id, request_id=trace.trace_id
            )
        if receipt.session_id != response.session_id or receipt.is_handoff != handoff:
            raise ToolError("Invalid receipt")
        if handoff and receipt.priority != "high":
            raise ToolError("Invalid handoff priority")
    except (ToolError, OSError, RuntimeError, ValueError, sqlite3.Error):
        trace.tool_results.append("unavailable")
        response.answer = (
            "I couldn't confirm ticket creation. Please retry with the same request ID."
        )
        response.actions = [AgentAction(tool=name, ok=False, summary="unavailable")]
        return
    trace.tool_results.append("created")
    response.ticket_id = receipt.ticket_id
    response.handoff = handoff
    response.answer = (
        f"Your request was recorded for human support in high-priority ticket {receipt.ticket_id}."
        if handoff
        else f"Support ticket {receipt.ticket_id} has been created."
    )
    response.actions = [
        AgentAction(
            tool=name, arguments={"ticket_id": receipt.ticket_id}, ok=True, summary="created"
        )
    ]
