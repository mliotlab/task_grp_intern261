"""Recover verbatim evidence across harmless formatting differences only."""

from __future__ import annotations

import re
import unicodedata

from support_agent.guardrails import plain_text


def substantive_policy_answer(answer: str) -> bool:
    """Reject placeholders, unexplained affirmations and model-declared missing sources."""
    text = plain_text(answer).strip()
    if not any(char.isalnum() for char in text):
        return False
    if re.fullmatch(r"(?:yes|no|co|khong)[.?!\s]*", text):
        return False
    return not bool(
        re.search(
            r"^(?:sorry[,! ]+)?(?:"
            r"i (?:could not|cannot|can't|did not) find (?:enough |any )?information"
            r"|(?:there is|we have) no (?:relevant )?information"
            r"|(?:minh |toi )?(?:chua|khong) tim thay (?:du |bat ky )?thong tin"
            r"|khong co thong tin(?: nao)?\b)",
            text,
        )
    )


def original_quote(text: str, quote: str) -> str | None:
    quote = quote.strip()
    if not quote:
        return None
    if quote in text:
        return quote
    # Preserve the original text span. Never accept a translation or paraphrase.
    words = list(re.finditer(r"\S+", text))
    wanted = [unicodedata.normalize("NFC", word) for word in quote.split()]
    source = [unicodedata.normalize("NFC", word.group()) for word in words]
    for index in range(len(source) - len(wanted) + 1):
        if source[index : index + len(wanted)] == wanted:
            return text[words[index].start() : words[index + len(wanted) - 1].end()]
    return None


def json_payload(content: str) -> str:
    content = content.strip()
    if content.startswith("```json\n") and content.endswith("\n```"):
        return content[8:-4].strip()
    return content
