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


def _ev(cid: str, doc: str, ordinal: int | None, rank: int = 1, mrank: int = 1, q: str = "Q1"):
    return Evidence(
        q,
        cid,
        doc,
        "nist.pdf",
        f"Text {cid}",
        1,
        "Sec",
        0.03,
        [EvidenceMatch(q, mrank, 0.03)],
        rank,
        0.03,
        ordinal,
    )


def _chunk(cid: str, doc: str, ordinal: int, text: str = "Body", page: int = 2) -> dict:
    return {
        "chunk_id": cid,
        "document_id": doc,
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
    assert (s.research_neighbor_after, s.research_max_neighbor_chunks) == (1, 6)
    assert Settings(research_neighbor_after=0, research_max_neighbor_chunks=0, _env_file=None)
    for kw in (
        {"research_neighbor_after": -1},
        {"research_neighbor_after": 3},
        {"research_max_neighbor_chunks": -1},
    ):
        with pytest.raises(ValidationError):
            Settings(**kw, _env_file=None)


def test_load_neighbor_chunks_validation_and_empty_shortcircuit(monkeypatch):
    monkeypatch.setattr(retrieval, "get_sessionmaker", Mock(side_effect=AssertionError("No DB")))
    col, owner = uuid.uuid4(), uuid.uuid4()
    assert retrieval.load_neighbor_chunks([], col, owner) == {}
    assert retrieval.load_neighbor_chunks([(uuid.uuid4(), -1)], col, owner) == {}
    with pytest.raises(ValueError, match="collection_id"):
        retrieval.load_neighbor_chunks([], "bad", owner)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="owner_id"):
        retrieval.load_neighbor_chunks([], col, "bad")  # type: ignore[arg-type]


def test_load_neighbor_chunks_enforces_ownership_and_maps_rows(monkeypatch):
    doc, cid = uuid.uuid4(), uuid.uuid4()
    row = SimpleNamespace(
        chunk_id=cid,
        document_id=doc,
        filename="nist.pdf",
        ordinal=4,
        text="Body",
        page=11,
        section=None,
    )
    stmts: list[object] = []

    class _Session:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, stmt):
            stmts.append(stmt)
            return SimpleNamespace(all=lambda: [row])

    monkeypatch.setattr(retrieval, "get_sessionmaker", lambda: lambda: _Session())
    out = retrieval.load_neighbor_chunks([(doc, 4), (doc, 4)], uuid.uuid4(), uuid.uuid4())
    assert out == {(str(doc), 4): _chunk(str(cid), str(doc), 4, page=11)}
    sql = str(stmts[0])
    assert all(
        f in sql
        for f in (
            "documents.collection_id",
            "documents.owner_id",
            "collections.owner_id",
            "documents.status",
        )
    )


def test_expand_neighbor_inserts_adjacent_and_prioritizes_top1(monkeypatch):
    d1, d2 = str(uuid.uuid4()), str(uuid.uuid4())
    p1, p2, p3 = (
        _ev("p1", d1, 10, 1, 2, "Q1"),
        _ev("p2", d2, 20, 2, 1, "Q2"),
        _ev("p3", d1, 11, 3, 2, "Q1"),
    )

    def fake_load(*, targets, collection_id, owner_id):
        assert (uuid.UUID(d1), 11) not in targets
        return {(d2, 21): _chunk("n2", d2, 21, "Next"), (d1, 12): _chunk("n3", d1, 12)}

    monkeypatch.setattr(pipeline, "load_neighbor_chunks", fake_load)
    expanded = _expand_neighbor_evidence([p1, p2, p3], uuid.uuid4(), uuid.uuid4(), 1, 1)
    assert [x.chunk_id for x in expanded] == ["p1", "p2", "n2", "p3"]
    assert expanded[2].ordinal == 21 and expanded[2].page == 2 and expanded[2].query_matches == []


def test_expand_neighbor_skips_blank_missing_and_noop_cases(monkeypatch):
    doc = str(uuid.uuid4())
    pa, pb = _ev("a", doc, 1, 1, 1), _ev("b", doc, 5, 2, 1)
    monkeypatch.setattr(pipeline, "load_neighbor_chunks", Mock(side_effect=AssertionError("No DB")))
    col, owner = uuid.uuid4(), uuid.uuid4()
    assert [x.chunk_id for x in _expand_neighbor_evidence([pa], col, owner, 0, 6)] == ["a"]
    assert [x.chunk_id for x in _expand_neighbor_evidence([pa], col, owner, 1, 0)] == ["a"]
    assert [
        x.chunk_id for x in _expand_neighbor_evidence([_ev("x", doc, None)], col, owner, 1, 6)
    ] == ["x"]

    monkeypatch.setattr(
        pipeline,
        "load_neighbor_chunks",
        lambda **_: {
            (doc, 2): _chunk("blank", doc, 2, "   "),
            (doc, 6): _chunk("ok", doc, 6, page=3),
        },
    )
    assert [x.chunk_id for x in _expand_neighbor_evidence([pa, pb], col, owner, 1, 1)] == [
        "a",
        "b",
        "ok",
    ]


def test_retrieve_flows_ordinal_into_neighbor_expansion(monkeypatch):
    col, owner, doc = uuid.uuid4(), uuid.uuid4(), str(uuid.uuid4())
    hit = {**_chunk("c1", doc, 7, "Part 1", 9), "rank": 1, "rrf_score": 0.03}
    monkeypatch.setattr(pipeline, "retrieve_hybrid_many", lambda **_: [[hit]])
    monkeypatch.setattr(
        pipeline, "load_neighbor_chunks", lambda **_: {(doc, 8): _chunk("c2", doc, 8, "Part 2", 10)}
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
    out = pipeline.retrieve(ResearchState("Q?", col, owner, sub_questions=["Q1"]))
    assert [x.chunk_id for x in out.evidence] == ["c1", "c2"]
    assert (out.evidence[0].ordinal, out.evidence[1].ordinal) == (7, 8)
