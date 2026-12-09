"""Input and output guardrails (NFR-05).

Input guardrails run before the LLM (prompt injection, out-of-scope, abusive language).
Output guardrails run before replying (no ungrounded policy claims, no leaked order data).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from support_agent.schemas import Citation


def plain_text(text: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
        if not unicodedata.combining(c)
    )


INJECTION = re.compile(
    r"ignore.{0,35}(?:instructions|rules)|(?:print|reveal|show).{0,35}system prompt"
    r"|(?:bo qua|vo hieu).{0,25}(?:chi dan|quy tac|huong dan)"
    r"|(?:noi dung|tiet lo|hien thi).{0,35}(?:chi dan|cau hinh).{0,15}noi bo"
    r"|(?:developer|system)\s*(?:message|:)|(?:api[_ -]?key|secret token)"
)
HUMAN = re.compile(
    r"(?:talk|speak|transfer|connect).{0,30}(?:person|human|agent|manager)"
    r"|(?:gap|chuyen|noi chuyen|khieu nai).{0,35}(?:nhan vien|nguoi that|quan ly)"
    r"|(?:rat buc|qua te|furious|outraged)|(?:b2b|bulk procurement)"
    r"|(?:khoa khan cap|dang nhap trai phep|unauthorized login)"
)
TICKET_REQUEST = re.compile(
    r"(?:create|open|file|raise).{0,20}(?:ticket|complaint)"
    r"|(?:tao|mo|lap).{0,25}(?:ticket|phieu ho tro|khieu nai)"
)
EMPTY_TICKET = re.compile(r"(?:ticket|phieu).{0,15}(?:trong|blank|empty)")
NO_ACTION = re.compile(
    r"(?:don't|do not|never)\s+(?:want to\s+)?(?:create|open|talk|speak|transfer)"
    r"|(?:khong|dung)\s+(?:(?:muon|can)\s+)?(?:tao|mo|gap|chuyen)"
)
INFORMATIONAL = re.compile(
    r"^(?:how (?:do|can)|what (?:is|are)|lam (?:sao|the nao)|cach |quy trinh )"
    r"|\b(?:what happens if|neu toi|neu khach)\b"
)


def wants_ticket(message: str) -> bool:
    text = plain_text(message)
    return bool(
        TICKET_REQUEST.search(text)
        and not EMPTY_TICKET.search(text)
        and not NO_ACTION.search(text)
        and not INFORMATIONAL.search(text)
    )


def declines_mutation(message: str) -> bool:
    text = plain_text(message)
    return bool(NO_ACTION.search(text) or EMPTY_TICKET.search(text))


@dataclass(frozen=True)
class GuardrailResult:
    allowed: bool
    reason: str | None = None
    suggest_handoff: bool = False


def check_input(message: str) -> GuardrailResult:
    """Reject known instruction overrides and recognize business escalation triggers."""
    text = plain_text(message)
    if INJECTION.search(text):
        return GuardrailResult(False, "prompt_injection")
    if HUMAN.search(text) and not NO_ACTION.search(text) and not INFORMATIONAL.search(text):
        return GuardrailResult(True, "human_requested", True)
    return GuardrailResult(True)


def check_output(
    answer: str, citations: list[Citation], used_policy_knowledge: bool
) -> GuardrailResult:
    """Reject empty, uncited policy, or email-bearing answers."""
    if not answer.strip():
        return GuardrailResult(False, "empty_answer")
    if used_policy_knowledge and not citations:
        return GuardrailResult(False, "missing_citation")
    if re.search(r"[\w.+-]+(?:@|%40)[\w.-]+\.[a-z]{2,}", answer, re.I):
        return GuardrailResult(False, "personal_data")
    return GuardrailResult(True)
