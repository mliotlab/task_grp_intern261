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
)
# Word boundaries keep "qua Tết" (after the holiday) apart from "quá tệ" (terrible).
FRUSTRATED = re.compile(r"\b(?:rat buc|qua te|furious|outraged)\b")
BUSINESS_ESCALATION = re.compile(
    r"(?:b2b|bulk procurement)|(?:khoa khan cap|dang nhap trai phep|unauthorized login)"
)
TICKET_REQUEST = re.compile(
    r"(?:create|open|file|raise).{0,20}(?:ticket|complaint)"
    r"|(?:tao|mo|lap).{0,25}(?:ticket|phieu ho tro|khieu nai)"
)
EMPTY_TICKET = re.compile(r"(?:ticket|phieu).{0,15}(?:trong|blank|empty)")

# A refusal counts only when the negation targets an employee or a ticket. "I can't open the
# app" or "I don't want to talk to a bot" must not cancel a real request for help.
_EMPLOYEE = r"\b(?:person|human|agent|manager|staff|employee|nhan vien|nguoi that|quan ly)"
_TICKET = r"\b(?:ticket|complaint|phieu|khieu nai)"
_HUMAN_VERB = r"(?:talk|speak|chat|transfer|connect|gap|chuyen|noi chuyen|noi voi|ket noi)"
_TICKET_VERB = r"(?:create|open|file|raise|tao|mo|lap)"
# The lookbehinds skip "ứng dụng", "sử dụng" and the question ending "được không".
_NOT_EN = r"\b(?:don['’]?t|do not|never)\s+"
_NOT_VI = r"(?<!\bung )(?<!\bsu )(?<!\bduoc )\b(?:khong|dung)\s+"
_NOT = (
    rf"(?:{_NOT_EN}(?:(?:want|need)\s+(?:you\s+)?to\s+)?|\bno need to\s+"
    rf"|{_NOT_VI}(?:(?:muon|can)\s+(?:phai\s+)?)?)"
)
_NOT_WANTED = (
    rf"(?:{_NOT_EN}(?:want|need)\s+(?:(?:an?|any|the)\s+)?|{_NOT_VI}(?:muon|can)\s+(?:co\s+)?)"
)
_DONE = r"\b(?!\s+duoc\b)"  # "không mở được ..." reports a failure, not a refusal.
_NEAR = r"(?:(?!\b(?:bot|chatbot|robot|ai|virtual|automated|voi may)\b)[^.,;:!?\n]){0,30}?"
_FIRST = rf"(?:(?:{_HUMAN_VERB}|{_TICKET_VERB}){_DONE}{_NEAR}\b(?:or|and|hay|hoac|va)\s+)?"
_ALSO = r"(?:[^.,;:!?\n]{0,15}\b(?:or|nor|hay|hoac)\b[^.,;:!?\n]*)?"


def _refusal(verb: str, target: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?:{_NOT}{_FIRST}{verb}{_DONE}{_NEAR}{target}|{_NOT_WANTED}{target}){_ALSO}"
    )


REFUSES_HUMAN = _refusal(_HUMAN_VERB, _EMPLOYEE)
REFUSES_TICKET = _refusal(_TICKET_VERB, _TICKET)
# "Sao không chuyển tôi cho nhân viên?" complains that the handoff has not happened.
WHY_NOT = re.compile(r"\bsao\b[^.,;:!?\n]{0,20}\bkhong\b")
INFORMATIONAL = re.compile(
    r"^(?:how (?:do|can)|what (?:is|are)|lam (?:sao|the nao)|cach |quy trinh )"
    r"|\b(?:what happens if|neu toi|neu khach)\b"
)


def _intent(text: str, request: re.Pattern[str], refusal: re.Pattern[str]) -> tuple[bool, bool]:
    """Return (asked, refused), reading only what remains after the refused actions."""
    rest, refusals = refusal.subn(" | ", WHY_NOT.sub(" ", text))
    asked = bool(request.search(rest))
    return asked, bool(refusals) and not asked


def _asks_for_empty_ticket(message: str) -> bool:
    text = plain_text(message)
    if not EMPTY_TICKET.search(text):
        return False
    # Accents separate "trống" (empty) from "trong" (in). Unaccented input stays blocked.
    raw = unicodedata.normalize("NFC", message.lower())
    return raw == text or bool(re.search(r"trống|blank|empty", raw))


def wants_ticket(message: str) -> bool:
    text = plain_text(message)
    asked, _ = _intent(text, TICKET_REQUEST, REFUSES_TICKET)
    return asked and not _asks_for_empty_ticket(message) and not INFORMATIONAL.search(text)


def declines_mutation(message: str) -> bool:
    """True when the customer turned down staff or a ticket, so nothing may be opened for them."""
    text = plain_text(message)
    wants_human, refused_human = _intent(text, HUMAN, REFUSES_HUMAN)
    _, refused_ticket = _intent(text, TICKET_REQUEST, REFUSES_TICKET)
    return refused_human or (refused_ticket and not wants_human) or _asks_for_empty_ticket(message)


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
    asked, refused = _intent(text, HUMAN, REFUSES_HUMAN)
    asking = not INFORMATIONAL.search(text)
    urgent = FRUSTRATED.search(text) or (asking and BUSINESS_ESCALATION.search(text))
    if (asked and asking) or (urgent and not refused):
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
