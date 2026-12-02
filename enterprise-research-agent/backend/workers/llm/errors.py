"""Provider-independent errors that Research Worker can handle."""

from __future__ import annotations


class LLMError(Exception):
    """Safe message for the worker; no API key, prompt or raw provider response."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class LLMConfigurationError(LLMError):
    pass


class LLMOutputValidationError(LLMError):
    """Model đã trả nội dung nhưng nội dung không đạt hợp đồng đầu ra."""


class LLMTimeoutError(LLMError):
    pass


class LLMRateLimitError(LLMError):
    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ):
        super().__init__(message, retryable=retryable)
        self.retry_after_seconds = retry_after_seconds


class LLMAPIError(LLMError):
    pass
