import pytest

from workers.research.pipeline import _aggregate_evidence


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
