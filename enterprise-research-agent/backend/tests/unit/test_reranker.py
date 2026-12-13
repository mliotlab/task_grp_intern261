"""Unit tests for optional Cross-Encoder reranking (ERA-90)."""

from __future__ import annotations

import sys
import uuid
from types import SimpleNamespace

import pytest

from workers.research import hybrid_retrieval as retrieval
from workers.research import reranker


class FakeCrossEncoder:
    def __init__(self, scores: list[float]):
        self.scores = scores
        self.calls: list[tuple[list[tuple[str, str]], bool]] = []

    def predict(self, pairs, show_progress_bar=False):
        self.calls.append((list(pairs), show_progress_bar))
        return self.scores


def _candidate(chunk_id: str, text: str, rank: int, rrf_score: float = 0.03) -> dict:
    return {
        "chunk_id": chunk_id,
        "document_id": f"doc-{chunk_id}",
        "filename": "doc.pdf",
        "ordinal": 0,
        "text": text,
        "page": 1,
        "section": None,
        "rank": rank,
        "rrf_score": rrf_score,
    }


def test_rerank_candidates_reorders_preserves_metadata_and_ties_deterministically(monkeypatch):
    fake = FakeCrossEncoder([0.1, 0.9, 0.9])
    monkeypatch.setattr(reranker, "_load_cross_encoder", lambda: fake)
    candidates = [
        _candidate("c3", "cover page", rank=1, rrf_score=0.033),
        _candidate("c2", "relevant z", rank=2, rrf_score=0.031),
        _candidate("c1", "relevant a", rank=2, rrf_score=0.030),
    ]

    result = reranker.rerank_candidates("test query", candidates, top_k=2)

    assert fake.calls == [
        (
            [
                ("test query", "cover page"),
                ("test query", "relevant z"),
                ("test query", "relevant a"),
            ],
            False,
        )
    ]
    assert [item["chunk_id"] for item in result] == ["c1", "c2"]
    assert [item["rank"] for item in result] == [1, 2]
    assert result[0]["rerank_score"] == 0.9
    assert result[0]["rrf_score"] == 0.030


def test_rerank_candidates_empty_returns_empty_without_loading_model(monkeypatch):
    def fail_load():
        raise AssertionError("model should not be loaded for empty candidates")

    monkeypatch.setattr(reranker, "_load_cross_encoder", fail_load)
    assert reranker.rerank_candidates("q", [], top_k=5) == []


@pytest.mark.parametrize("bad_top_k", [0, -1, True])
def test_rerank_candidates_rejects_invalid_top_k(bad_top_k):
    with pytest.raises(ValueError, match="top_k"):
        reranker.rerank_candidates("q", [_candidate("c1", "text", 1)], top_k=bad_top_k)


def test_load_cross_encoder_prefers_local_cache_and_falls_back(monkeypatch):
    calls = []
    sentinel = object()

    def fake_loader(model_name, **kwargs):
        calls.append((model_name, kwargs))
        if kwargs.get("local_files_only"):
            raise OSError("not cached")
        return sentinel

    settings = SimpleNamespace(reranker_model="BAAI/bge-reranker-v2-m3")
    monkeypatch.setattr(reranker, "get_settings", lambda: settings)
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(CrossEncoder=fake_loader)
    )
    reranker._load_cross_encoder.cache_clear()
    try:
        assert reranker._load_cross_encoder() is sentinel
        assert calls == [
            ("BAAI/bge-reranker-v2-m3", {"local_files_only": True}),
            ("BAAI/bge-reranker-v2-m3", {}),
        ]
    finally:
        reranker._load_cross_encoder.cache_clear()


@pytest.mark.parametrize(("device_type", "expect_half"), [("cuda", True), ("cpu", False)])
def test_load_cross_encoder_uses_fp16_only_on_cuda(monkeypatch, device_type, expect_half):
    half_calls = 0

    class FakeInnerModel:
        def half(self):
            nonlocal half_calls
            half_calls += 1

    fake_encoder = SimpleNamespace(device=SimpleNamespace(type=device_type), model=FakeInnerModel())
    settings = SimpleNamespace(reranker_model="BAAI/bge-reranker-v2-m3")
    monkeypatch.setattr(reranker, "get_settings", lambda: settings)
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(CrossEncoder=lambda *_a, **_kw: fake_encoder),
    )
    reranker._load_cross_encoder.cache_clear()
    try:
        assert reranker._load_cross_encoder() is fake_encoder
        assert half_calls == (1 if expect_half else 0)
    finally:
        reranker._load_cross_encoder.cache_clear()


@pytest.mark.parametrize("enabled", [False, True])
def test_retrieve_hybrid_many_respects_reranker_enabled_flag(monkeypatch, enabled):
    chunks = [
        _candidate("c1", "unrelated dense hit", 1),
        _candidate("c2", "another dense hit", 2),
        _candidate("c3", "zero trust policy", 3),
    ]
    settings = SimpleNamespace(
        retrieval_top_k=1,
        retrieval_candidate_k=2,
        retrieval_rrf_k=60,
        reranker_enabled=enabled,
    )
    monkeypatch.setattr(retrieval, "get_settings", lambda: settings)
    monkeypatch.setattr(retrieval, "_load_authorized_chunks", lambda *_args, **_kwargs: chunks)
    monkeypatch.setattr(
        retrieval,
        "_dense_search",
        lambda **_kwargs: [
            {**chunks[0], "dense_rank": 1, "dense_score": 0.9},
            {**chunks[1], "dense_rank": 2, "dense_score": 0.8},
        ],
    )

    rerank_calls = []

    def fake_rerank(query, candidates, top_k):
        rerank_calls.append((query, [c["chunk_id"] for c in candidates], top_k))
        chosen = next(c for c in candidates if c["chunk_id"] == "c3")
        return [{**chosen, "rank": 1, "rerank_score": 0.95}]

    monkeypatch.setattr(retrieval, "rerank_candidates", fake_rerank)

    results = retrieval.retrieve_hybrid_many(
        ["zero trust policy"],
        uuid.uuid4(),
        uuid.uuid4(),
    )

    if enabled:
        assert len(rerank_calls) == 1
        assert set(rerank_calls[0][1]) == {"c1", "c2", "c3"}
        assert rerank_calls[0][2] == 1
        assert [item["chunk_id"] for item in results[0]] == ["c3"]
    else:
        assert rerank_calls == []
        assert len(results[0]) == 1


def test_rerank_candidates_falls_back_to_rrf_order_on_error(monkeypatch, caplog):
    def boom():
        raise RuntimeError("CUDA OOM")

    monkeypatch.setattr(reranker, "_load_cross_encoder", boom)
    candidates = [
        _candidate("c1", "first", rank=1),
        _candidate("c2", "second", rank=2),
        _candidate("c3", "third", rank=3),
    ]
    with caplog.at_level("WARNING"):
        result = reranker.rerank_candidates("q", candidates, top_k=2)

    assert [item["chunk_id"] for item in result] == ["c1", "c2"]
    assert "falling back to RRF order" in caplog.text


def test_settings_disables_reranker_by_default(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("RERANKER_ENABLED", raising=False)
    settings = Settings(_env_file=None)
    assert settings.reranker_enabled is False
    assert settings.reranker_model == "BAAI/bge-reranker-v2-m3"
