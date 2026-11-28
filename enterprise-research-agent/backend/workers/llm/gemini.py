"""LangChain Gemini adapter with bounded HTTP 429 retries and request timeouts."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence

import httpx
from google.genai.errors import APIError
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError

from app.core.config import Settings
from workers.llm.base import LLMEvidence, LLMResponse
from workers.llm.errors import (
    LLMAPIError,
    LLMConfigurationError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from workers.llm.prompts import NO_EVIDENCE, build_messages

logger = logging.getLogger(__name__)

# New SDK versions may use httpx2. Handle either transport's exception types.
try:
    import httpx2
except ImportError:
    TIMEOUT_ERRORS = (httpx.TimeoutException,)
    NETWORK_ERRORS = (httpx.RequestError,)
else:
    TIMEOUT_ERRORS = (httpx.TimeoutException, httpx2.TimeoutException)
    NETWORK_ERRORS = (httpx.RequestError, httpx2.RequestError)


def _rate_limit_delay(exc: APIError, fallback: float) -> float:
    """Honor Google's RetryInfo when present; never wait past the configured bound."""
    details = exc.details if isinstance(exc.details, dict) else {}
    error = details.get("error", details)
    if not isinstance(error, dict):
        return fallback
    entries = error.get("details")
    if not isinstance(entries, list):
        return fallback
    for detail in entries:
        if not isinstance(detail, dict):
            continue
        if str(detail.get("@type", "")).endswith("QuotaFailure"):
            quota = str(detail).lower()
            if "perday" in quota or "per_day" in quota:
                raise LLMRateLimitError("Gemini daily quota exhausted.") from None
    for detail in entries:
        if not isinstance(detail, dict):
            continue
        if str(detail.get("@type", "")).endswith("RetryInfo"):
            delay = str(detail.get("retryDelay", ""))
            if delay.endswith("s"):
                try:
                    seconds = float(delay[:-1])
                except ValueError:
                    continue
                # A long/daily quota wait belongs to job scheduling, not this adapter.
                if not 0 <= seconds <= fallback:
                    raise LLMRateLimitError("Gemini quota requires a longer wait.") from None
                return max(seconds, fallback)
    return fallback


class GeminiAdapter:
    def __init__(self, settings: Settings):
        self.settings = settings
        key = settings.gemini_api_key
        if key is None or not key.get_secret_value().strip():
            raise LLMConfigurationError("GEMINI_API_KEY is required for the gemini provider.")
        if not settings.llm_model.strip():
            raise LLMConfigurationError("LLM_MODEL must not be blank.")

    def generate_answer(self, question: str, evidence: Sequence[LLMEvidence]) -> LLMResponse:
        messages = build_messages(question, evidence)
        if not evidence:
            return LLMResponse(NO_EVIDENCE, "gemini", self.settings.llm_model)

        settings = self.settings
        model = None
        try:
            # In langchain-google-genai 4.5.x this is TOTAL attempts, not extra retries.
            # 1 disables SDK retries; 0 would enable Google's default retry budget.
            model = ChatGoogleGenerativeAI(
                model=settings.llm_model,
                api_key=settings.gemini_api_key.get_secret_value(),
                vertexai=False,
                timeout=settings.llm_timeout_seconds,  # LangChain takes seconds.
                max_retries=1,
                temperature=0,
            )
            for attempt in range(settings.llm_max_retries + 1):
                try:
                    response = model.invoke(messages)
                    answer = response.text
                    if not answer or not answer.strip():
                        raise LLMAPIError("Gemini returned no answer (empty or blocked).")
                    return LLMResponse(answer.strip(), "gemini", settings.llm_model)
                except (APIError, ChatGoogleGenerativeAIError) as exc:
                    # LangChain wraps SDK ClientError: inspect the original cause,
                    # not its message, which can contain source text or credentials.
                    api_error = exc if isinstance(exc, APIError) else exc.__cause__
                    if not isinstance(api_error, APIError):
                        raise LLMAPIError("Gemini request failed.") from None
                    if api_error.code != 429:
                        raise LLMAPIError(
                            f"Gemini API request failed (HTTP {api_error.code}).",
                            retryable=bool(api_error.code and api_error.code >= 500),
                        ) from None
                    delay = _rate_limit_delay(
                        api_error, settings.llm_retry_backoff_seconds * (2**attempt)
                    )
                    if attempt >= settings.llm_max_retries:
                        raise LLMRateLimitError(
                            "Gemini rate limit reached; retry budget exhausted.",
                            retryable=True,
                        ) from None
                    logger.warning("Gemini HTTP 429; retrying after %.1f seconds", delay)
                    time.sleep(delay)
        except TIMEOUT_ERRORS:
            raise LLMTimeoutError("Gemini request timed out.", retryable=True) from None
        except NETWORK_ERRORS:
            raise LLMAPIError("Cannot connect to Gemini API.", retryable=True) from None
        finally:
            # This synchronous worker creates one model/client per generation.
            if model is not None and model.client is not None:
                model.client.close()
        raise LLMAPIError("Gemini did not produce an answer.")
