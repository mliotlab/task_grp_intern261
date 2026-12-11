"""Structured Judge with bounded retries. Mock mode never calls a provider."""

from __future__ import annotations

import math
import time
import unicodedata
from collections.abc import Callable
from typing import Protocol

import httpx
from google import genai
from google.genai import errors, types
from markdown_it import MarkdownIt
from pydantic import ValidationError

from eval.prompts import JUDGE_SYSTEM_INSTRUCTION, build_judge_input
from eval.schemas import HarnessError, JudgeAssessment, JudgeOutput, Question

DEFAULT_JUDGE_MODEL = "gemini-3.8-flash"
MAX_JUDGE_RPM = 4.0

# New google-genai SDK versions may use httpx2. Handle either transport's error classes.
try:
    import httpx2
except ImportError:
    TRANSPORT_ERRORS: tuple[type[Exception], ...] = (httpx.TransportError,)
else:
    TRANSPORT_ERRORS = (httpx.TransportError, httpx2.TransportError)


class JudgeError(HarnessError):
    """Safe error to persist alongside a single question's checkpoint."""


class JudgeQuotaError(JudgeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class Judge(Protocol):
    mode: str
    model: str

    def score(self, question: Question, report: str) -> JudgeOutput: ...


def plain_text(markdown: str) -> str:
    """Normalize formatting while preserving visible punctuation and inline code."""
    blocks = []
    for token in MarkdownIt("commonmark").parse(unicodedata.normalize("NFC", markdown)):
        if token.type in {"code_block", "fence"}:
            blocks.append(token.content)
        elif token.type == "inline":
            blocks.append(
                "".join(
                    " " if child.type in {"softbreak", "hardbreak"} else child.content
                    for child in token.children or []
                    if child.type
                    in {"text", "text_special", "code_inline", "softbreak", "hardbreak", "image"}
                )
            )
    return " ".join(" ".join(blocks).split())


def _quota_delay(exc: errors.APIError) -> float:
    """Read structured quota details without logging the provider payload."""
    payload = exc.details if isinstance(exc.details, dict) else {}
    error = payload.get("error", payload)
    entries = error.get("details", []) if isinstance(error, dict) else []
    delay = 0.0
    for detail in entries if isinstance(entries, list) else []:
        if not isinstance(detail, dict):
            continue
        kind = str(detail.get("@type", ""))
        if kind.endswith("QuotaFailure"):
            quota = str(detail).lower()
            if "perday" in quota or "per_day" in quota:
                raise JudgeQuotaError("judge_daily_quota") from None
        elif kind.endswith("RetryInfo"):
            value = str(detail.get("retryDelay", ""))
            if value.endswith("s"):
                try:
                    seconds = float(value[:-1])
                except ValueError:
                    continue
                if math.isfinite(seconds):
                    delay = max(delay, seconds)
    return delay


class GeminiJudge:
    mode = "gemini"

    def __init__(
        self,
        client: genai.Client,
        model: str = DEFAULT_JUDGE_MODEL,
        rpm: float = MAX_JUDGE_RPM,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not 0 < rpm <= MAX_JUDGE_RPM:
            raise HarnessError("Judge RPM must be greater than 0 and at most 4.")
        self.client, self.model = client, model
        self.clock, self.sleep = clock, sleep
        self.interval = 60 / rpm
        self.next_request_at = 0.0

    def score(self, question: Question, report: str) -> JudgeOutput:
        contents = build_judge_input(question, report)
        config = types.GenerateContentConfig(
            system_instruction=JUDGE_SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_json_schema=JudgeOutput.model_json_schema(),
        )
        for attempt in range(2):
            # Tính giãn cách cho từng request thật, kể cả request retry.
            wait = self.next_request_at - self.clock()
            if wait > 0:
                self.sleep(wait)
            self.next_request_at = self.clock() + self.interval
            try:
                response = self.client.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
            except errors.APIError as exc:
                code = exc.code
                if code == 429:
                    delay = _quota_delay(exc)
                    if attempt or delay > 30:
                        raise JudgeQuotaError("judge_rate_limit") from None
                    self.next_request_at = max(self.next_request_at, self.clock() + delay)
                elif attempt or not isinstance(code, int) or not 500 <= code < 600:
                    raise JudgeError("Judge API request failed.") from None
            except TRANSPORT_ERRORS:
                if attempt:
                    raise JudgeError("Judge API connection interrupted.") from None
            else:
                try:
                    output = JudgeOutput.model_validate_json(response.text or "")
                except ValidationError:
                    raise JudgeError("Judge returned invalid or empty structured output.") from None
                expected = list(range(1, len(question.key_points) + 1))
                if sorted(item.key_point_index for item in output.assessments) != expected:
                    raise JudgeError("Judge output must assess each key point exactly once.")
                return output
        raise JudgeError("Judge retry budget exhausted.")


class MockJudge:
    """Deterministic exact-match scoring for exercising the harness offline."""

    mode = "mock"
    model = "mock"

    def score(self, question: Question, report: str) -> JudgeOutput:
        normalized = plain_text(report)
        assessments = []
        for index, point in enumerate(question.key_points, start=1):
            excerpt = plain_text(point)
            covered = bool(excerpt) and excerpt in normalized
            assessments.append(
                JudgeAssessment(
                    key_point_index=index,
                    covered=covered,
                    report_excerpt=excerpt if covered else "",
                    reason="Mock exact-match rubric.",
                )
            )
        return JudgeOutput(assessments=assessments)
