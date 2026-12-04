"""Aggregate saved research latency without mixing timing sources."""

from collections.abc import Sequence
from math import ceil, isfinite

from eval.schemas import Result

METRICS = (
    "client_e2e_ms",
    "server_e2e_ms",
    "queue_wait_ms",
    "server_run_ms",
    "processing_ms",
)


def nearest_rank_p95(samples: Sequence[float]) -> float | None:
    if not samples:
        return None
    # Nearest-rank đếm từ 1, còn index của list đếm từ 0.
    return sorted(samples)[ceil(0.95 * len(samples)) - 1]


def latency_summary(results: Sequence[Result]) -> dict[str, dict[str, int | float | None]]:
    samples: dict[str, list[float]] = {metric: [] for metric in METRICS}
    for result in results:
        if result.research_status != "succeeded":
            continue
        for metric, values in samples.items():
            value = getattr(result, metric)
            # Mỗi metric có tập mẫu riêng. Giá trị 0 ms vẫn là mẫu hợp lệ.
            if value is not None and isfinite(value) and value >= 0:
                values.append(value)
    return {
        metric: {"count": len(values), "p95": nearest_rank_p95(values)}
        for metric, values in samples.items()
    }
