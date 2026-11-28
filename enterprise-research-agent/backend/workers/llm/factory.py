"""Select an adapter using environment-backed settings."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from workers.llm.base import LLMAdapter
from workers.llm.errors import LLMConfigurationError
from workers.llm.mock import MockAdapter


def get_llm_adapter(settings: Settings | None = None) -> LLMAdapter:
    """Choose explicitly; unsupported providers must not silently use mock."""
    settings = settings if settings is not None else get_settings()
    if settings.llm_provider == "mock":
        return MockAdapter()
    if settings.llm_provider == "gemini":
        # Mock and CI do not need to import the optional Gemini SDK.
        from workers.llm.gemini import GeminiAdapter

        return GeminiAdapter(settings)
    raise LLMConfigurationError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}.")
