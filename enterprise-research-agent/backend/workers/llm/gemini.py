"""LangChain Gemini adapter with bounded HTTP 429 retries and request timeouts."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Sequence
from typing import TypeVar

import httpx
from google.genai.errors import APIError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
from pydantic import ValidationError

from app.core.config import Settings
from workers.llm.base import (
    ExtractedFinding,
    ExtractOutput,
    ExtractResponse,
    LLMEvidence,
    LLMResponse,
    PlanOutput,
    PlanResponse,
)
from workers.llm.errors import (
    LLMAPIError,
    LLMConfigurationError,
    LLMOutputValidationError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from workers.llm.prompts import (
    NO_EVIDENCE,
    build_extract_messages,
    build_messages,
    build_plan_messages,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

# New SDK versions may use httpx2. Handle either transport's exception types.
try:
    import httpx2
except ImportError:
    TIMEOUT_ERRORS = (httpx.TimeoutException,)
    NETWORK_ERRORS = (httpx.RequestError,)
else:
    TIMEOUT_ERRORS = (httpx.TimeoutException, httpx2.TimeoutException)
    NETWORK_ERRORS = (httpx.RequestError, httpx2.RequestError)


# Phân tích chi tiết lỗi 429 từ Google (QuotaFailure & RetryInfo):
# - Hết quota ngày (PerDay) -> dừng hẳn với retryable=False để job kết thúc ngay.
# - Chờ lâu hơn mức backoff của adapter (ví dụ giới hạn RPM theo phút cần 20s) -> không giữ
#   worker ngủ lâu trong adapter mà ném lỗi với retryable=True để nhường việc chờ cho RQ.
# - Trong ngưỡng backoff -> trả về thời gian chờ để adapter thử lại thêm tối đa 1 lần.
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
                raise LLMRateLimitError(
                    "Gemini daily quota exhausted.",
                    retryable=False,
                ) from None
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
                if not math.isfinite(seconds) or seconds < 0:
                    continue
                # Long per-minute waits belong to RQ job retry scheduling, not in-process sleep.
                if seconds > fallback:
                    raise LLMRateLimitError(
                        "Gemini quota requires a longer wait.",
                        retryable=True,
                        retry_after_seconds=seconds,
                    ) from None
                return max(seconds, fallback)
    return fallback


# LangChain bọc ValidationError trong OutputParserException.__cause__; chỉ đọc mã lỗi an toàn.
def _structured_error_reason(error: object, count_error_type: str) -> str:
    cause = error.__cause__ if isinstance(error, OutputParserException) else error
    if isinstance(cause, ValidationError) and any(
        item["type"] == count_error_type for item in cause.errors(include_input=False)
    ):
        return "invalid_count"
    return "schema_error"


class GeminiAdapter:
    def __init__(self, settings: Settings):
        self.settings = settings
        key = settings.gemini_api_key
        if key is None or not key.get_secret_value().strip():
            raise LLMConfigurationError("GEMINI_API_KEY is required for the gemini provider.")
        if not settings.llm_model.strip():
            raise LLMConfigurationError("LLM_MODEL must not be blank.")

    # Khởi tạo model LangChain với timeout tính theo giây và tắt retry ngầm của SDK
    # (trong langchain-google-genai 4.5.x, max_retries=1 nghĩa là chỉ gọi đúng 1 lần mỗi lượt).
    def _create_model(self) -> ChatGoogleGenerativeAI:
        settings = self.settings
        api_key = settings.gemini_api_key
        assert api_key is not None  # Đã kiểm tra trong __init__.
        return ChatGoogleGenerativeAI(
            model=settings.llm_model,
            api_key=api_key.get_secret_value(),
            vertexai=False,
            timeout=settings.llm_timeout_seconds,
            max_retries=1,
            temperature=0,
        )

    # Phân loại lỗi API từ Google/LangChain, log cảnh báo an toàn (không chứa key/prompt)
    # và trả về số giây cần chờ nếu là lỗi 429 tạm thời còn lượt retry trong adapter.
    def _handle_api_error(
        self,
        exc: APIError | ChatGoogleGenerativeAIError,
        attempt: int,
    ) -> float:
        # LangChain bọc SDK ClientError trong __cause__: chỉ đọc mã lỗi, không nối chuỗi gốc.
        api_error = exc if isinstance(exc, APIError) else exc.__cause__
        if not isinstance(api_error, APIError):
            logger.warning(
                "Gemini non-API error: error_type=%s retryable=%s",
                type(exc).__name__,
                False,
            )
            raise LLMAPIError("Gemini request failed.") from None

        if api_error.code != 429:
            retryable = bool(api_error.code and api_error.code >= 500)
            logger.warning(
                "Gemini API error: status=%s error_type=%s retryable=%s",
                api_error.code,
                type(api_error).__name__,
                retryable,
            )
            raise LLMAPIError(
                f"Gemini API request failed (HTTP {api_error.code}).",
                retryable=retryable,
            ) from None

        try:
            delay = _rate_limit_delay(
                api_error,
                self.settings.llm_retry_backoff_seconds * (2**attempt),
            )
        except LLMRateLimitError as rate_exc:
            logger.warning(
                "Gemini rate limit not retried in adapter: status=429 retryable=%s retry_after=%s",
                rate_exc.retryable,
                rate_exc.retry_after_seconds,
            )
            raise

        if attempt >= self.settings.llm_max_retries:
            logger.warning("Gemini rate limit retry budget exhausted: status=429 retryable=True")
            raise LLMRateLimitError(
                "Gemini rate limit reached; retry budget exhausted.",
                retryable=True,
            ) from None

        return delay

    # Hàm thực thi tổng quát dùng Generic Type T để tái sử dụng cho cả generate_answer()
    # (trả AIMessage) ở Sprint 2 lẫn with_structured_output() (plan/extract) ở Sprint 3.
    def _call_with_retry(self, operation: Callable[[ChatGoogleGenerativeAI], T]) -> T:
        model: ChatGoogleGenerativeAI | None = None
        try:
            model = self._create_model()
            for attempt in range(self.settings.llm_max_retries + 1):
                try:
                    return operation(model)
                except (APIError, ChatGoogleGenerativeAIError) as exc:
                    delay = self._handle_api_error(exc, attempt)
                    logger.warning("Gemini HTTP 429; retrying after %.1f seconds", delay)
                    time.sleep(delay)
        except TIMEOUT_ERRORS as exc:
            logger.warning(
                "Gemini request timed out: error_type=%s retryable=True",
                type(exc).__name__,
            )
            raise LLMTimeoutError("Gemini request timed out.", retryable=True) from None
        except NETWORK_ERRORS as exc:
            logger.warning(
                "Gemini network error: error_type=%s retryable=True",
                type(exc).__name__,
            )
            raise LLMAPIError("Cannot connect to Gemini API.", retryable=True) from None
        finally:
            # Worker đồng bộ tạo 1 client cho mỗi lần gọi nên cần đóng ngay sau khi xong;
            # bọc try/except để lỗi đóng kết nối không làm mất kết quả hay che mất lỗi gốc.
            if model is not None:
                try:
                    if model.client is not None:
                        model.client.close()
                except Exception as close_exc:
                    logger.debug(
                        "Ignored error while closing Gemini client: error_type=%s",
                        type(close_exc).__name__,
                    )
        raise LLMAPIError("Gemini did not produce an answer.")

    def generate_plan(self, question: str) -> PlanResponse:
        messages = build_plan_messages(question)
        # include_raw giữ lỗi parser riêng; lỗi HTTP vẫn đi qua retry chung của adapter.
        result = self._call_with_retry(
            lambda model: model.with_structured_output(
                PlanOutput, method="json_schema", include_raw=True
            ).invoke(messages)
        )
        if isinstance(result, dict):
            parsed, error, raw = (
                result.get("parsed"),
                result.get("parsing_error"),
                result.get("raw"),
            )
            if error is None and isinstance(parsed, PlanOutput):
                return PlanResponse(tuple(parsed.sub_questions), "gemini", self.settings.llm_model)
            if isinstance(raw, AIMessage) and not raw.text.strip():
                raise LLMAPIError("Gemini returned no plan (empty or blocked).") from None
            reason = _structured_error_reason(error, "plan_invalid_count")
        else:
            reason = "schema_error"
        # Không log raw response/exception vì có thể chứa câu hỏi hoặc dữ liệu nhạy cảm.
        logger.warning("Gemini plan validation failed: reason=%s", reason)
        raise LLMOutputValidationError("Generated research plan failed validation.") from None

    def extract_findings(
        self,
        question: str,
        evidence: Sequence[LLMEvidence],
        sub_questions: Sequence[str] = (),
    ) -> ExtractResponse:
        messages = build_extract_messages(question, evidence, sub_questions)
        if not evidence:
            return ExtractResponse((), "gemini", self.settings.llm_model)
        # Dùng cùng thứ tự evidence cố định khi đánh số 1-based và ánh xạ sang chunk_id.
        result = self._call_with_retry(
            lambda model: model.with_structured_output(
                ExtractOutput, method="json_schema", include_raw=True
            ).invoke(messages)
        )
        if isinstance(result, dict):
            parsed, error, raw = (
                result.get("parsed"),
                result.get("parsing_error"),
                result.get("raw"),
            )
            if error is None and isinstance(parsed, ExtractOutput):
                # Một source_index vượt biên làm từ chối toàn bộ output, không bỏ thầm dòng sai.
                if any(item.source_index > len(evidence) for item in parsed.findings):
                    reason = "invalid_source_index"
                else:
                    mapped = tuple(
                        ExtractedFinding(item.claim, evidence[item.source_index - 1].chunk_id)
                        for item in parsed.findings
                    )
                    return ExtractResponse(mapped, "gemini", self.settings.llm_model)
            elif isinstance(raw, AIMessage) and not raw.text.strip():
                raise LLMAPIError("Gemini returned no extraction (empty or blocked).") from None
            else:
                reason = _structured_error_reason(error, "extract_invalid_count")
        else:
            reason = "schema_error"
        # Không log raw response/exception vì có thể chứa câu hỏi, evidence hoặc API key.
        logger.warning("Gemini extraction validation failed: reason=%s", reason)
        raise LLMOutputValidationError("Generated extraction failed validation.") from None

    # Bước sinh câu trả lời Markdown có trích dẫn: chỉ lo chuẩn bị messages và kiểm tra đầu ra,
    # toàn bộ vòng đời client / timeout / retry 429 đã ủy quyền cho _call_with_retry().
    def generate_answer(
        self,
        question: str,
        evidence: Sequence[LLMEvidence],
        findings: Sequence[ExtractedFinding] = (),
    ) -> LLMResponse:
        messages = build_messages(question, evidence, findings)
        if not evidence:
            return LLMResponse(NO_EVIDENCE, "gemini", self.settings.llm_model)

        response = self._call_with_retry(lambda model: model.invoke(messages))
        answer = response.text
        if not answer or not answer.strip():
            raise LLMAPIError("Gemini returned no answer (empty or blocked).")
        return LLMResponse(answer.strip(), "gemini", self.settings.llm_model)
