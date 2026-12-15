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


def policy_numbers_supported(answer: str, quotes: list[str]) -> bool:
    """Reject stated policy amounts, durations or limits absent from the excerpts.

    Calendar dates calculated from user context (e.g. day 10 + a seven-day
    policy deadline) are not policy quantities. This check cannot establish
    semantic entailment or validate date arithmetic.
    """

    number = r"\d+(?:[.,]\d+)*"
    quantity = re.compile(
        rf"(?<!\w)({number}(?:\s*[-–—]\s*{number})?)\s*"
        r"(?:%|vnd\b|d(?:ong)?\b|usd\b|(?:business |calendar )?days?\b"
        r"|hours?\b|minutes?\b|weeks?\b|months?\b|years?\b"
        r"|ngay\b|gio\b|phut\b|tuan\b|thang\b|nam\b|ma\b|voucher[s]?\b)"
    )

    def numbers(text: str) -> set[str]:
        values = re.findall(number, text)
        return {
            re.sub(r"[.,]", "", value)
            if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", value)
            else value.replace(",", ".")
            for value in values
        }

    supported = set().union(*(numbers(quote) for quote in quotes))
    claimed_quantities = set().union(
        *(numbers(match.group(1)) for match in quantity.finditer(plain_text(answer)))
    )
    return claimed_quantities.issubset(supported)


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
