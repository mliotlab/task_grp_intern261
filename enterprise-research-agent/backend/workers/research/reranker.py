"""Optional Cross-Encoder reranking after Hybrid RRF retrieval (ERA-90)."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _load_cross_encoder() -> Any:
    """Load the configured CrossEncoder model, preferring the local HF cache."""
    from sentence_transformers import CrossEncoder

    model_name = get_settings().reranker_model
    try:
        model = CrossEncoder(model_name, local_files_only=True)
    except OSError:
        logger.info(
            "Local reranker cache miss for %s; downloading from HuggingFace Hub.",
            model_name,
        )
        model = CrossEncoder(model_name)
    if getattr(getattr(model, "device", None), "type", None) == "cuda" and hasattr(model, "model"):
        model.model.half()
    return model


def rerank_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    top_k: int,
) -> list[dict[str, Any]]:
    """Re-score fused retrieval candidates with a CrossEncoder and keep top_k."""
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k <= 0:
        raise ValueError("top_k must be a positive integer.")

    if not candidates:
        return []

    pairs = [(query, item["text"]) for item in candidates]
    try:
        raw_scores = _load_cross_encoder().predict(pairs, show_progress_bar=False)
        scores = [float(score) for score in raw_scores]
    except Exception as exc:
        logger.warning(
            "Cross-encoder reranking failed (%s); falling back to RRF order.",
            type(exc).__name__,
        )
        return list(candidates[:top_k])

    if len(scores) != len(candidates):
        raise ValueError("CrossEncoder returned mismatched score count.")

    scored = sorted(
        zip(candidates, scores, strict=True),
        key=lambda pair: (-pair[1], pair[0].get("rank", 0), pair[0]["chunk_id"]),
    )

    results: list[dict[str, Any]] = []
    for new_rank, (item, score) in enumerate(scored[:top_k], start=1):
        results.append(
            {
                **item,
                "rank": new_rank,
                "rerank_score": round(score, 6),
            }
        )
    return results
