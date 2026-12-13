"""Per-turn trace: tokens, cost, latency per step, tools called, retrieved chunks (NFR-07)."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any

logger = logging.getLogger("support_agent.trace")
_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+-]+(?:@|%40)[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    re.IGNORECASE,
)


def redact_emails(value: Any) -> Any:
    """Recursively mask email addresses before emitting logs or trace payloads."""
    if isinstance(value, str):
        return _EMAIL_RE.sub("[REDACTED]", value)
    if isinstance(value, list):
        return [redact_emails(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_emails(item) for item in value)
    if isinstance(value, dict):
        return {k: redact_emails(v) for k, v in value.items()}
    return value


def estimate_cost_usd(
    tokens_in: int,
    tokens_out: int,
    input_cost_per_1k: float = 0.0,
    output_cost_per_1k: float = 0.0,
) -> float:
    """Estimate turn cost in USD from per-1K token rates."""
    return round(
        (tokens_in / 1000.0) * input_cost_per_1k + (tokens_out / 1000.0) * output_cost_per_1k,
        8,
    )


@dataclass
class TurnTrace:
    session_id: str
    prompt_version: str
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float | None = None
    step_latency_ms: dict[str, float] = field(default_factory=dict)
    tools_called: list[str] = field(default_factory=list)
    retrieved_doc_ids: list[str] = field(default_factory=list)
    retrieved_chunk_ids: list[str] = field(default_factory=list)
    tool_results: list[str] = field(default_factory=list)
    grounding_status: str | None = None
    usage_available: bool | None = None
    model: str | None = None
    latency_ms: float = 0.0
    _started_at: float = field(default_factory=time.perf_counter, init=False, repr=False)

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        """Time a named step: `with trace.step("retrieve"): ...`."""
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed = (time.perf_counter() - start) * 1000
            self.step_latency_ms[name] = self.step_latency_ms.get(name, 0.0) + elapsed

    def add_usage(
        self,
        tokens_in: int,
        tokens_out: int,
        price_in_per_m: float | None,
        price_out_per_m: float | None,
        *,
        available: bool = True,
    ) -> None:
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.usage_available = self.usage_available is not False and available
        if self.usage_available and price_in_per_m is not None and price_out_per_m is not None:
            cost = (tokens_in * price_in_per_m + tokens_out * price_out_per_m) / 1_000_000
            self.cost_usd = (self.cost_usd or 0.0) + cost
        else:
            self.cost_usd = None

    def add_usage_per_1k(
        self,
        tokens_in: int,
        tokens_out: int,
        cost_in_per_1k: float,
        cost_out_per_1k: float,
        *,
        available: bool = True,
    ) -> None:
        self.add_usage(
            tokens_in,
            tokens_out,
            cost_in_per_1k * 1000.0,
            cost_out_per_1k * 1000.0,
            available=available,
        )

    def _cost_status(self) -> str:
        if self.model == "mock":
            return "mock_provider"
        if self.usage_available is False:
            return "usage_unavailable"
        if self.cost_usd is None:
            return "pricing_unconfigured"
        return "estimated"

    def _estimated_cost_usd(self) -> float | None:
        if self.cost_usd is not None:
            return round(self.cost_usd, 8)
        if self.tokens_in == 0 and self.tokens_out == 0 and self.usage_available is not False:
            return 0.0
        return None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload.pop("_started_at", None)
        payload["latency_ms"] = round((time.perf_counter() - self._started_at) * 1000, 2)
        payload["cost_status"] = self._cost_status()
        payload["estimated_cost_usd"] = self._estimated_cost_usd()
        return redact_emails(payload)

    def emit(self) -> None:
        payload = self.to_dict()
        self.latency_ms = payload["latency_ms"]
        logger.info("turn_trace", extra={"trace": payload})
