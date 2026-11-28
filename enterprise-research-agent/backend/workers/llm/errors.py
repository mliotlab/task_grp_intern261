"""Provider-independent errors that Research Worker can handle."""


class LLMError(Exception):
    """Safe message for the worker; no API key, prompt or raw provider response."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class LLMConfigurationError(LLMError):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMRateLimitError(LLMError):
    pass


class LLMAPIError(LLMError):
    pass
