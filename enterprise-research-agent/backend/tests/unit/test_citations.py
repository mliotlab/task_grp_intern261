"""Research pipeline/citation contracts with mock retrieval and mock LLM."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from markdown_it import MarkdownIt

from app.schemas.research import CitationOut
from workers.llm.mock import MockAdapter
from workers.llm.prompts import CANONICAL_NO_EVIDENCE_REPORT, NO_EVIDENCE
from workers.research import pipeline
from workers.research.citations import (
    INVALID_CITATION_TAG,
    ReportContractError,
    deduplicate_evidence,
    normalize_and_validate_citations,
)
from workers.research.pipeline import (
    WALKING_SKELETON_STEPS,
    Evidence,
    make_research_state,
    make_walking_skeleton_state,
    run_pipeline,
    verify_citations,
    write,
)


def report(body):
    return f"## Tóm tắt\n\n{body}\n\n## Các phát hiện\n\nChi tiết.\n\n## Kết luận\n\nKết thúc."


@pytest.fixture
def sources():
    return [
        Evidence(
            "question", str(uuid4()), str(uuid4()), "nist.pdf", "Policy enforcement", 12, "PEP"
        ),
        Evidence("question", str(uuid4()), str(uuid4()), "ssdf.pdf", "Secure software", 8, None),
        Evidence("question", str(uuid4()), str(uuid4()), "ir.pdf", "Incident response", 2, "IR"),
    ]


@pytest.mark.parametrize("markers", ["[1][2]", "[1, 2]", "[1] [2]", "[01, 2]"])
def test_normalization_and_json_metadata(markers, sources):
    result = normalize_and_validate_citations(report(markers), sources)
    assert [item["marker"] for item in result.citations] == ["[1]", "[2]"]
    for citation, source in zip(result.citations, sources, strict=False):
        parsed = CitationOut.model_validate(citation)
        assert str(parsed.chunk_id) == source.chunk_id
        assert str(parsed.document_id) == source.document_id
        assert (parsed.filename, parsed.page, parsed.section) == (
            source.filename,
            source.page,
            source.section,
        )
    assert result.invalid_markers == ()


def test_deduplication_keeps_first_source_and_original_list(sources):
    a, b, c = sources
    original = [a, b, replace(a, filename="must-not-replace.pdf"), c]
    unique = deduplicate_evidence(original)
    assert unique == [a, b, c]
    assert len(original) == 4
    result = normalize_and_validate_citations(report("[3] [1] [3]"), unique)
    assert [item["chunk_id"] for item in result.citations] == [c.chunk_id, a.chunk_id]


@pytest.mark.parametrize("marker", ["[0]", "[99]", "[2026]", "[999999999999999999999]"])
def test_mixed_invalid_citations_are_visible(marker, sources):
    result = normalize_and_validate_citations(report(f"Claim [1]. Other claim {marker}."), sources)
    assert marker not in result.report_markdown
    assert INVALID_CITATION_TAG in result.report_markdown
    assert len(result.citations) == 1
    assert result.invalid_markers == (marker,)


@pytest.mark.parametrize("body", ["[99]", "No citation", "[1-3]", "[1; 2]"])
def test_missing_invalid_or_unsupported_citations_fail(body, sources):
    with pytest.raises(ReportContractError):
        normalize_and_validate_citations(report(body), sources)


@pytest.mark.parametrize(
    "body",
    [
        "[1] `literal [99]`",
        "[1]\n\n```python\n[99]\n```",
        "[1]\n\n~~~\n[99]\n~~~",
        "[1]\n\n    [99]",
        r"[1] escaped \[99\]",
        "[1] [label [99]](https://example.test)",
        "[1] [99](https://example.test)",
        "[1] ![image [99]](https://example.test/image.png)",
        "[1] [link][99]\n\n[99]: https://example.test",
        "[1] [99][ref]\n\n[ref]: https://example.test",
    ],
)
def test_markdown_code_links_and_escapes_are_not_citations(body, sources):
    result = normalize_and_validate_citations(report(body), sources)
    assert [item["marker"] for item in result.citations] == ["[1]"]
    assert not result.invalid_markers
    assert result.report_markdown == report(body)


@pytest.mark.parametrize(
    "body",
    [
        "Claim [3]. Real link [1][2].\n\n[2]: https://example.test",
        "Claim [3]. Shortcut link [1].\n\n[1]: https://example.test",
    ],
)
def test_real_reference_link_takes_precedence_over_adjacent_markers(body, sources):
    result = normalize_and_validate_citations(report(body), sources)
    assert [item["marker"] for item in result.citations] == ["[3]"]
    with pytest.raises(ReportContractError):
        normalize_and_validate_citations(report("[1].\n\n[1]: https://example.test"), sources)


def test_grouped_citations_are_separated_by_commas(sources):
    result = normalize_and_validate_citations(report("Claim [1, 2]."), sources)
    assert "Claim [1], [2]." in result.report_markdown
    assert [item["marker"] for item in result.citations] == ["[1]", "[2]"]


def test_grouped_citation_does_not_turn_into_markdown_reference_link(sources):
    result = normalize_and_validate_citations(
        report("Claim [1, 2].\n\n[2]: https://example.test"), sources
    )
    assert r"Claim [1], \[2]." in result.report_markdown
    assert [item["marker"] for item in result.citations] == ["[1]", "[2]"]
    assert "<a " not in MarkdownIt("commonmark").render(result.report_markdown)


def test_headings_in_code_do_not_satisfy_structure(sources):
    with pytest.raises(ReportContractError):
        normalize_and_validate_citations("```\n" + report("[1]") + "\n```", sources)


def test_heading_order_and_exact_abstention(sources):
    result = normalize_and_validate_citations(CANONICAL_NO_EVIDENCE_REPORT, sources)
    assert result.is_abstention and result.citations == []
    with pytest.raises(ReportContractError):
        normalize_and_validate_citations(report(NO_EVIDENCE + " Claim without source."), sources)
    with pytest.raises(ReportContractError):
        normalize_and_validate_citations(report("[1]").replace("## Kết luận", "## Khác"), sources)


def test_empty_evidence_never_constructs_llm(monkeypatch):
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: pytest.fail("Must not call LLM"))
    state = make_walking_skeleton_state("A question?", uuid4(), uuid4())
    verify_citations(write(state))
    assert state.report_markdown == CANONICAL_NO_EVIDENCE_REPORT
    assert state.citations == []


def test_llm_exact_refusal_is_wrapped_and_sent_sources_keep_metadata(monkeypatch, sources):
    received = []

    def generate(question, evidence, findings=()):
        received.extend(evidence)
        return SimpleNamespace(report_markdown=NO_EVIDENCE)

    monkeypatch.setattr(
        pipeline, "get_llm_adapter", lambda: SimpleNamespace(generate_answer=generate)
    )
    state = make_walking_skeleton_state("Question?", uuid4(), uuid4())
    state.evidence = [sources[0], sources[1], sources[0], sources[2]]
    verify_citations(write(state))
    assert [item.chunk_id for item in received] == [item.chunk_id for item in sources]
    assert received[0].filename == sources[0].filename
    assert state.report_markdown == CANONICAL_NO_EVIDENCE_REPORT
    assert len(state.evidence) == 4 and state.citations == []


def test_mock_source_markup_does_not_become_generated_citations(monkeypatch, sources):
    monkeypatch.setattr(pipeline, "get_llm_adapter", MockAdapter)
    state = make_walking_skeleton_state("Question?", uuid4(), uuid4())
    state.evidence = [replace(sources[0], text="Source [99] and [1, 99]\n## Kết luận\n```\n[88]")]
    verify_citations(write(state))
    assert len(state.citations) == 1
    assert INVALID_CITATION_TAG not in state.report_markdown
    assert r"\[99\]" in state.report_markdown


def test_cancelled_pipeline_return_is_partial_and_not_success(monkeypatch):
    # Worker lifecycle (Part B) must check cancellation, not treat return as success.
    state = make_walking_skeleton_state("Question?", uuid4(), uuid4())
    events = []
    result = run_pipeline(
        state,
        lambda name, status, duration: events.append((name, status)),
        steps=WALKING_SKELETON_STEPS,
        is_cancelled=lambda: True,
    )
    assert result.report_markdown == "" and result.citations == []
    assert events == [("retrieve", "cancelled")]


@pytest.mark.parametrize("explicit_none", [False, True])
def test_default_pipeline_runs_all_five_steps(monkeypatch, sources, explicit_none):
    mock_llm = MockAdapter()
    plan_spy = Mock(wraps=mock_llm.generate_plan)
    extract_spy = Mock(wraps=mock_llm.extract_findings)
    generate_spy = Mock(wraps=mock_llm.generate_answer)

    def fake_retrieve_many(*, questions, collection_id, owner_id):
        group = [
            {
                "chunk_id": source.chunk_id,
                "document_id": source.document_id,
                "filename": source.filename,
                "text": source.text,
                "page": source.page,
                "section": source.section,
                "rank": index,
                "rrf_score": 0.1,
                "dense_rank": index,
                "bm25_rank": index,
            }
            for index, source in enumerate(sources, start=1)
        ]
        return [group for _ in questions]

    retrieval = Mock(side_effect=fake_retrieve_many)
    monkeypatch.setattr(pipeline, "retrieve_hybrid_many", retrieval)
    monkeypatch.setattr(
        pipeline,
        "get_llm_adapter",
        lambda: SimpleNamespace(
            generate_plan=plan_spy,
            extract_findings=extract_spy,
            generate_answer=generate_spy,
        ),
    )

    state = make_research_state(" Question? ", uuid4(), uuid4())
    events = []
    options = {"steps": None} if explicit_none else {}

    result = run_pipeline(
        state,
        lambda name, status, ms: events.append((name, status)),
        **options,
    )

    plan_spy.assert_called_once_with("Question?")
    retrieval.assert_called_once_with(
        questions=state.sub_questions,
        collection_id=state.collection_id,
        owner_id=state.owner_id,
    )
    extract_spy.assert_called_once()
    generate_spy.assert_called_once()
    assert len(generate_spy.call_args.kwargs["findings"]) == len(sources)
    assert [name for name, status in events if status == "done"] == [
        "plan",
        "retrieve",
        "extract",
        "write",
        "verify_citations",
    ]
    assert result.report_markdown
    assert len(result.citations) == len(sources)


def test_explicit_empty_steps_does_not_use_default_pipeline(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "retrieve_hybrid_many",
        lambda **kw: pytest.fail("No retrieval"),
    )
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: pytest.fail("No generation"))
    state = make_walking_skeleton_state("Question?", uuid4(), uuid4())
    progress = Mock()
    assert run_pipeline(state, progress, steps=[]) is state
    progress.assert_not_called()
    assert state.report_markdown == "" and state.citations == []
