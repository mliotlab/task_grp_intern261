import uuid
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from workers.research import pipeline
from workers.research.pipeline import (
    ResearchState,
    _aggregate_evidence,
    _limit_evidence,
)


def make_result(
    chunk_id,
    rank,
    rrf_score,
    *,
    filename="nist.pdf",
    text="Sample evidence",
    document_id="doc-1",
    page=10,
    section="Authentication",
):
    return {
        "chunk_id": chunk_id,
        "document_id": document_id,
        "filename": filename,
        "text": text,
        "page": page,
        "section": section,
        "rank": rank,
        "rrf_score": rrf_score,
        "dense_rank": rank,
        "bm25_rank": rank,
    }


def test_aggregate_deduplicates_and_preserves_provenance():
    questions = ["Q1", "Q2"]

    results = [
        [
            make_result("A", 1, 0.031),
            make_result("B", 2, 0.028),
        ],
        [
            make_result("A", 2, 0.029),
            make_result("C", 1, 0.034),
        ],
    ]

    evidence = _aggregate_evidence(
        sub_questions=questions,
        results_by_question=results,
        rrf_k=60,
    )

    # Each chunk appears only once.
    assert len(evidence) == 3
    assert {item.chunk_id for item in evidence} == {"A", "B", "C"}

    # A was retrieved by both sub-questions.
    item_a = next(item for item in evidence if item.chunk_id == "A")

    assert [match.sub_question for match in item_a.query_matches] == [
        "Q1",
        "Q2",
    ]

    assert [match.rank for match in item_a.query_matches] == [1, 2]

    # Original metadata is preserved.
    assert item_a.document_id == "doc-1"
    assert item_a.filename == "nist.pdf"
    assert item_a.page == 10
    assert item_a.section == "Authentication"


def test_aggregate_calculates_global_rrf_correctly():
    evidence = _aggregate_evidence(
        sub_questions=["Q1", "Q2"],
        results_by_question=[
            [
                make_result("A", 1, 0.031),
                make_result("B", 2, 0.028),
            ],
            [
                make_result("A", 2, 0.029),
                make_result("C", 1, 0.034),
            ],
        ],
        rrf_k=60,
    )

    by_id = {item.chunk_id: item for item in evidence}

    assert by_id["A"].global_rrf_score == pytest.approx((1 / 61) + (1 / 62))
    assert by_id["B"].global_rrf_score == pytest.approx(1 / 62)
    assert by_id["C"].global_rrf_score == pytest.approx(1 / 61)


def test_aggregate_sorts_global_ranking_deterministically():
    evidence = _aggregate_evidence(
        sub_questions=["Q1"],
        results_by_question=[
            [
                make_result("B", 1, 0.03),
                make_result("A", 1, 0.03),
            ]
        ],
        rrf_k=60,
    )

    # Equal global scores use chunk_id as tie-breaker.
    assert [item.chunk_id for item in evidence] == ["A", "B"]

    assert [item.global_rank for item in evidence] == [1, 2]


def test_aggregate_preserves_coverage_without_global_top_k():
    evidence = _aggregate_evidence(
        sub_questions=["Q1", "Q2"],
        results_by_question=[
            [
                make_result("A", 1, 0.03),
                make_result("B", 2, 0.02),
                make_result("C", 3, 0.01),
            ],
            [
                make_result("D", 1, 0.03),
                make_result("E", 2, 0.02),
            ],
        ],
        rrf_k=60,
    )

    # All unique chunks survive global ranking.
    assert len(evidence) == 5
    assert {item.chunk_id for item in evidence} == {"A", "B", "C", "D", "E"}


def test_aggregate_rejects_mismatched_result_groups():
    with pytest.raises(ValueError, match="must match"):
        _aggregate_evidence(
            sub_questions=["Q1", "Q2"],
            results_by_question=[[make_result("A", 1, 0.03)]],
            rrf_k=60,
        )


def test_aggregate_rejects_inconsistent_chunk_metadata():
    with pytest.raises(ValueError, match="Inconsistent metadata"):
        _aggregate_evidence(
            sub_questions=["Q1", "Q2"],
            results_by_question=[
                [make_result("A", 1, 0.03)],
                [
                    make_result(
                        "A",
                        1,
                        0.02,
                        filename="different.pdf",
                    )
                ],
            ],
            rrf_k=60,
        )


def test_limit_evidence_preserves_top1_and_global_ranking():
    evidence = _aggregate_evidence(
        sub_questions=["Q1", "Q2"],
        results_by_question=[
            [
                make_result("A", 1, 0.03),
                make_result("B", 2, 0.02),
                make_result("C", 3, 0.01),
            ],
            [
                make_result("D", 1, 0.03),
                make_result("B", 2, 0.02),
                make_result("E", 3, 0.01),
            ],
        ],
        rrf_k=60,
    )

    limited = _limit_evidence(evidence, max_evidence=3)

    # A is Q1's top-1; D is Q2's top-1.
    # B fills the remaining slot based on global RRF.
    assert {item.chunk_id for item in limited} == {"A", "B", "D"}

    assert len(limited) == 3

    # Preserve global ranking order.
    assert [item.global_rank for item in limited] == sorted(item.global_rank for item in limited)

    # Both sub-questions retain their top-1 evidence.
    protected_questions = {
        match.sub_question for item in limited for match in item.query_matches if match.rank == 1
    }

    assert protected_questions == {"Q1", "Q2"}


def test_limit_evidence_counts_shared_top1_only_once():
    evidence = _aggregate_evidence(
        sub_questions=["Q1", "Q2"],
        results_by_question=[
            [
                make_result("A", 1, 0.03),
            ],
            [
                make_result("A", 1, 0.03),
            ],
        ],
        rrf_k=60,
    )

    limited = _limit_evidence(evidence, max_evidence=1)

    assert len(limited) == 1
    assert limited[0].chunk_id == "A"
    assert len(limited[0].query_matches) == 2


def test_limit_evidence_rejects_insufficient_budget():
    evidence = _aggregate_evidence(
        sub_questions=["Q1", "Q2"],
        results_by_question=[
            [make_result("A", 1, 0.03)],
            [make_result("B", 1, 0.03)],
        ],
        rrf_k=60,
    )

    with pytest.raises(ValueError, match="distinct top-ranked chunks"):
        _limit_evidence(evidence, max_evidence=1)


@pytest.mark.parametrize(
    "max_evidence",
    [0, -1, True, 1.5],
)
def test_limit_evidence_rejects_invalid_budget(max_evidence):
    with pytest.raises(ValueError, match="positive integer"):
        _limit_evidence([], max_evidence=max_evidence)


def test_limit_evidence_handles_empty_evidence():
    assert _limit_evidence([], max_evidence=10) == []


def test_retrieve_applies_configured_evidence_limit(monkeypatch):
    collection_id = uuid.uuid4()
    owner_id = uuid.uuid4()

    questions = ["Q1", "Q2"]

    results_by_question = [
        [
            make_result("A", 1, 0.03),
            make_result("B", 2, 0.02),
        ],
        [
            make_result("C", 1, 0.03),
            make_result("B", 2, 0.02),
        ],
    ]

    def fake_retrieve_many(**kwargs):
        assert kwargs["questions"] == questions
        assert kwargs["collection_id"] == collection_id
        assert kwargs["owner_id"] == owner_id
        return results_by_question

    monkeypatch.setattr(
        pipeline,
        "retrieve_hybrid_many",
        fake_retrieve_many,
    )

    monkeypatch.setattr(
        pipeline,
        "get_settings",
        lambda: SimpleNamespace(
            retrieval_rrf_k=60,
            research_max_evidence=2,
            research_neighbor_after=0,
            research_max_neighbor_chunks=0,
        ),
    )

    state = ResearchState(
        question="Research question",
        collection_id=collection_id,
        owner_id=owner_id,
        sub_questions=questions,
    )

    result = pipeline.retrieve(state)

    # The configured limit must be respected.
    assert len(result.evidence) == 2

    # Q1's top-1 is A; Q2's top-1 is C.
    assert {item.chunk_id for item in result.evidence} == {"A", "C"}

    # Every sub-question retains its top-1 evidence.
    protected_questions = {
        match.sub_question
        for item in result.evidence
        for match in item.query_matches
        if match.rank == 1
    }

    assert protected_questions == {"Q1", "Q2"}

    # Retrieval updates and returns the same state.
    assert result is state


def test_settings_rejects_research_max_evidence_below_five():
    # Tối thiểu 5 slot để không xung đột với tối đa 5 câu hỏi con của bước plan.
    with pytest.raises(ValidationError):
        Settings(research_max_evidence=4, _env_file=None)


def test_default_research_max_evidence_and_retrieval_top_k(monkeypatch):
    monkeypatch.delenv("RESEARCH_MAX_EVIDENCE", raising=False)
    monkeypatch.delenv("RETRIEVAL_TOP_K", raising=False)

    settings = Settings(_env_file=None)

    assert settings.research_max_evidence == 15
    assert settings.retrieval_top_k == 5
