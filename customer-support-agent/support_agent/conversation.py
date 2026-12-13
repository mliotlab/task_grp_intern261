"""Bounded server-owned history. Historical messages never authorize a mutation."""

from __future__ import annotations

import re

from support_agent.guardrails import check_input, plain_text
from support_agent.llm.base import Message
from support_agent.tracing import redact_emails


def bounded_history(history: list[dict[str, str]] | list[Message], max_turns: int) -> list[Message]:
    messages = []
    for item in history:
        role = item.get("role") if isinstance(item, dict) else item.role
        content = item.get("content") if isinstance(item, dict) else item.content
        if role not in {"user", "assistant"} or not isinstance(content, str):
            raise ValueError("History must contain user/assistant text messages only.")
        content = str(redact_emails(content))[:4000]
        if not check_input(content).allowed:
            content = "[Unsafe historical instructions omitted]"
        messages.append(Message(role, content))
    starts = [i for i, message in enumerate(messages) if message.role == "user"]
    if max_turns <= 0 or not starts:
        return []
    return messages[starts[-max_turns] if len(starts) > max_turns else starts[0] :]


def previous_question(history: list[Message]) -> str:
    return next((m.content for m in reversed(history) if m.role == "user"), "")


def retrieval_query(text: str, history: list[Message]) -> str:
    if re.search(r"^(?:and |what about |how about |còn |vậy |thế )", text.lower()):
        return (previous_question(history) + "\n" + text)[-1500:]
    return text


def repeated_failure(text: str, history: list[Message], fallback_answers: set[str]) -> bool:
    """Escalate the second unsuccessful attempt on the same question, not a new topic."""
    if not history or history[-1].role != "assistant":
        return False
    if history[-1].content not in fallback_answers:
        return False
    old = set(plain_text(previous_question(history)).split())
    new = set(plain_text(text).split())
    return bool(old and new and len(old & new) / len(old | new) >= 0.6)
