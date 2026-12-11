from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from workers.research import hybrid_retrieval as retrieval
from workers.research import pipeline
from workers.research.pipeline import (
    Evidence,
    EvidenceMatch,
    ResearchState,
    _expand_neighbor_evidence,
)


def _ev(
    chunk_id: str,
    *,
    doc_id: str | None = None,
    ordinal: int | None = 0,
    global_rank: int = 1,
    match_rank: int = 1,
    sub_question: str = "Q1",
) -> Evidence:
    return Evidence(
        sub_question=sub_question,
        chunk_id=chunk_id,
        document_id=doc_id or str(uuid.uuid4()),
        filename="nist.pdf",
        text=f"Text {chunk_id}",
        page=1,
        section="Sec",
        rrf_score=0.03,
        query_matches=[EvidenceMatch(sub_question=sub_question, rank=match_rank, rrf_score=0.03)],
        global_rank=global_rank,
        global_rrf_score=0.03,
        ordinal=ordinal,
    )


def _chunk(
    chunk_id: str, doc_id: str, ordinal: int, *, text: str = "Body", page: int = 2
) -> dict[str, object]:
    return {
        "chunk_id": chunk_id,
        "document_id": doc_id,
        "filename": "nist.pdf",
        "ordinal": ordinal,
        "text": text,
        "page": page,
        "section": None,
    }


def test_neighbor_settings_defaults_and_validation(monkeypatch):
    monkeypatch.delenv("RESEARCH_NEIGHBOR_AFTER", raising=False)
    monkeypatch.delenv("RESEARCH_MAX_NEIGHBOR_CHUNKS", raising=False)
    s = Settings(_env_file=None)
    assert s.research_neighbor_after == 1 and s.research_max_neighbor_chunks == 6
    assert Settings(research_neighbor_after=0, research_max_neighbor_chunks=0, _env_file=None)
    for bad in (
        {"research_neighbor_after": -1},
        {"research_neighbor_after": 3},
        {"research_max_neighbor_chunks": -1},
    ):
        with pytest.raises(ValidationError):
            Settings(**bad, _env_file=None)


def test_load_neighbor_chunks_validation_and_empty_shortcircuit(monkeypatch):
    monkeypatch.setattr(retrieval, "get_sessionmaker", Mock(side_effect=AssertionError("No DB")))
    col_id, owner_id = uuid.uuid4(), uuid.uuid4()
    assert retrieval.load_neighbor_chunks([], col_id, owner_id) == {}
    assert retrieval.load_neighbor_chunks([(uuid.uuid4(), -1)], col_id, owner_id) == {}
    with pytest.raises(ValueError, match="collection_id"):
        retrieval.load_neighbor_chunks([], "bad", owner_id)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="owner_id"):
        retrieval.load_neighbor_chunks([], col_id, "bad")  # type: ignore[arg-type]


def test_load_neighbor_chunks_enforces_ownership_and_maps_rows(monkeypatch):
    doc_id, chunk_id = uuid.uuid4(), uuid.uuid4()
    row = SimpleNamespace(
        chunk_id=chunk_id,
        document_id=doc_id,
        filename="nist.pdf",
        ordinal=4,
        text="Body",
        page=11,
        section=None,
    )
    executed: list[object] = []

    class _Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, stmt):
            executed.append(stmt)
            return SimpleNamespace(all=lambda: [row])

    monkeypatch.setattr(retrieval, "get_sessionmaker", lambda: lambda: _Session())
    out = retrieval.load_neighbor_chunks([(doc_id, 4), (doc_id, 4)], uuid.uuid4(), uuid.uuid4())
    assert out == {(str(doc_id), 4): {**_chunk(str(chunk_id), str(doc_id), 4, page=11)}}
    sql = str(executed[0])
    for frag in (
        "documents.collection_id",
        "documents.owner_id",
        "collections.owner_id",
        "documents.status",
    ):
        assert frag in sql


def test_expand_neighbor_inserts_adjacent_chunk_and_prioritizes_top1(monkeypatch):
    doc1, doc2 = str(uuid.uuid4()), str(uuid.uuid4())
    non_top1 = _ev("p1", doc_id=doc1, ordinal=10, global_rank=1, match_rank=2, sub_question="Q1")
    top1 = _ev("p2", doc_id=doc2, ordinal=20, global_rank=2, match_rank=1, sub_question="Q2")
    already_next = _ev(
        "p3", doc_id=doc1, ordinal=11, global_rank=3, match_rank=2, sub_question="Q1"
    )

    def fake_load(*, targets, collection_id, owner_id):
        assert (uuid.UUID(doc1), 11) not in targets
        return {(doc2, 21): _chunk("n2", doc2, 21, text="Next"), (doc1, 12): _chunk("n3", doc1, 12)}

    monkeypatch.setattr(pipeline, "load_neighbor_chunks", fake_load)
    expanded = _expand_neighbor_evidence(
        [non_top1, top1, already_next], uuid.uuid4(), uuid.uuid4(), 1, 1
    )
    assert [item.chunk_id for item in expanded] == ["p1", "p2", "n2", "p3"]
    assert expanded[2].ordinal == 21 and expanded[2].page == 2 and expanded[2].query_matches == []


def test_expand_neighbor_skips_blank_missing_and_noop_cases(monkeypatch):
    doc_id = str(uuid.uuid4())
    parent_a = _ev("a", doc_id=doc_id, ordinal=1, global_rank=1, match_rank=1)
    parent_b = _ev("b", doc_id=doc_id, ordinal=5, global_rank=2, match_rank=1)
    monkeypatch.setattr(pipeline, "load_neighbor_chunks", Mock(side_effect=AssertionError("No DB")))
    assert [
        x.chunk_id for x in _expand_neighbor_evidence([parent_a], uuid.uuid4(), uuid.uuid4(), 0, 6)
    ] == ["a"]
    assert [
        x.chunk_id for x in _expand_neighbor_evidence([parent_a], uuid.uuid4(), uuid.uuid4(), 1, 0)
    ] == ["a"]
    no_ord = _ev("x", doc_id=doc_id, ordinal=None)
    assert [
        x.chunk_id for x in _expand_neighbor_evidence([no_ord], uuid.uuid4(), uuid.uuid4(), 1, 6)
    ] == ["x"]

    monkeypatch.setattr(
        pipeline,
        "load_neighbor_chunks",
        lambda **_: {
            (doc_id, 2): _chunk("blank", doc_id, 2, text="   "),
            (doc_id, 6): _chunk("ok", doc_id, 6, page=3),
        },
    )
    expanded = _expand_neighbor_evidence([parent_a, parent_b], uuid.uuid4(), uuid.uuid4(), 1, 1)
    assert [x.chunk_id for x in expanded] == ["a", "b", "ok"]


def test_retrieve_flows_ordinal_into_neighbor_expansion(monkeypatch):
    col_id, owner_id, doc_id = uuid.uuid4(), uuid.uuid4(), str(uuid.uuid4())
    hit = {**_chunk("c1", doc_id, 7, text="Part 1", page=9), "rank": 1, "rrf_score": 0.03}
    monkeypatch.setattr(pipeline, "retrieve_hybrid_many", lambda **_: [[hit]])
    monkeypatch.setattr(
        pipeline,
        "load_neighbor_chunks",
        lambda **_: {(doc_id, 8): _chunk("c2", doc_id, 8, text="Part 2", page=10)},
    )
    monkeypatch.setattr(
        pipeline,
        "get_settings",
        lambda: SimpleNamespace(
            retrieval_rrf_k=60,
            research_max_evidence=15,
            research_neighbor_after=1,
            research_max_neighbor_chunks=6,
        ),
    )
    out = pipeline.retrieve(ResearchState("Q?", col_id, owner_id, sub_questions=["Q1"]))
    assert [item.chunk_id for item in out.evidence] == ["c1", "c2"]
    assert out.evidence[0].ordinal == 7 and out.evidence[1].ordinal == 8
