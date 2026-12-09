"""Pipeline end-to-end: real PostgreSQL/pgvector + hybrid + mock embeddings/LLM.

RQ/job lifecycle is covered separately in test_research_worker.py.
"""

from unittest.mock import Mock, call
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from app.models import Chunk, Collection, Document, DocumentStatus, User
from app.models.document import EMBEDDING_DIM
from app.schemas.research import CitationOut, StepOut
from workers.llm import LLMOutputValidationError
from workers.llm.mock import MockAdapter
from workers.llm.prompts import CANONICAL_NO_EVIDENCE_REPORT
from workers.research import hybrid_retrieval, pipeline, retrieve
from workers.research.pipeline import (
    STEPS,
    WALKING_SKELETON_STEPS,
    make_research_state,
    make_walking_skeleton_state,
    run_pipeline,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def corpus(migrated_engine, monkeypatch):
    factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
    # Patch where each dependency is consumed, not just where it was defined.
    monkeypatch.setattr(hybrid_retrieval, "get_sessionmaker", lambda: factory)
    monkeypatch.setattr(retrieve, "get_sessionmaker", lambda: factory)
    vector = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    embedding = Mock(return_value=vector)
    monkeypatch.setattr(retrieve, "embed_query", embedding)
    monkeypatch.setattr(pipeline, "get_llm_adapter", MockAdapter)

    with factory() as db:
        owner = User(email="owner@example.test", password_hash=uuid4().hex)
        other = User(email="other@example.test", password_hash=uuid4().hex)
        collection = Collection(owner=owner, name="NIST")
        empty = Collection(owner=owner, name="Empty")
        foreign = Collection(owner=other, name="Private")
        db.add_all([owner, other, collection, empty, foreign])
        db.flush()
        ids = {}
        for name, parent, status, content in [
            (
                "nist.pdf",
                collection,
                DocumentStatus.READY,
                "PEP thực thi quyết định truy cập [99].",
            ),
            ("draft.pdf", collection, DocumentStatus.QUEUED, "PEP draft must stay hidden."),
            ("private.pdf", foreign, DocumentStatus.READY, "PEP private data must stay hidden."),
        ]:
            doc = Document(
                owner_id=parent.owner_id,
                collection_id=parent.id,
                filename=name,
                content_type="application/pdf",
                size_bytes=100,
                sha256=name.ljust(64, "0"),
                storage_path=f"test-only/{name}",
                status=status,
            )
            db.add(doc)
            db.flush()
            chunk = Chunk(
                document_id=doc.id,
                ordinal=0,
                text=content,
                page=12,
                section="PEP",
                embedding=vector,
            )
            db.add(chunk)
            db.flush()
            ids[name] = (str(doc.id), str(chunk.id))
        db.commit()
        return owner.id, other.id, collection.id, empty.id, foreign.id, ids, embedding


def test_pipeline_end_to_end_with_real_hybrid_and_postgres(corpus):
    owner, _, collection, _, _, ids, embedding = corpus
    state = make_walking_skeleton_state("Vai trò của PEP là gì?", collection, owner)
    events = []
    run_pipeline(
        state,
        lambda name, status, duration: events.append(
            StepOut(name=name, status=status, duration_ms=duration).model_dump(mode="json")
        ),
        steps=WALKING_SKELETON_STEPS,
    )
    assert [event["name"] for event in events if event["status"] == "done"] == [
        "retrieve",
        "write",
        "verify_citations",
    ]
    assert len(state.evidence) == len(state.citations) == 1
    citation = CitationOut.model_validate(state.citations[0])
    assert (str(citation.document_id), str(citation.chunk_id)) == ids["nist.pdf"]
    assert (citation.filename, citation.page, citation.section) == ("nist.pdf", 12, "PEP")
    assert "private" not in state.report_markdown and "draft" not in state.report_markdown
    assert r"\[99\]" in state.report_markdown
    embedding.assert_called_once_with("Vai trò của PEP là gì?")


def test_empty_collection_abstains_without_embedding_or_llm(corpus, monkeypatch):
    owner, _, _, empty, _, _, embedding = corpus
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: pytest.fail("No LLM for empty corpus"))
    state = make_walking_skeleton_state("Vai trò của PEP là gì?", empty, owner)
    run_pipeline(state, lambda *args: None, steps=WALKING_SKELETON_STEPS)
    assert state.report_markdown == CANONICAL_NO_EVIDENCE_REPORT
    assert state.citations == []
    embedding.assert_not_called()


def test_foreign_collection_rejected_before_embedding(corpus):
    owner, _, _, _, foreign, _, embedding = corpus
    state = make_walking_skeleton_state("Vai trò của PEP là gì?", foreign, owner)
    with pytest.raises(PermissionError):
        run_pipeline(state, lambda *args: None, steps=WALKING_SKELETON_STEPS)
    embedding.assert_not_called()


def test_pipeline_retrieves_multiple_subquestions_with_global_ranking(
    corpus,
    monkeypatch,
):
    owner, _, collection, _, _, ids, embedding = corpus

    build_index = Mock(wraps=hybrid_retrieval._build_bm25_index)
    monkeypatch.setattr(
        hybrid_retrieval,
        "_build_bm25_index",
        build_index,
    )

    state = make_walking_skeleton_state(
        "How does PEP enforce access decisions?",
        collection,
        owner,
    )

    state.sub_questions = [
        "What role does PEP perform?",
        "How does PEP enforce access decisions?",
    ]

    pipeline.retrieve(state)

    # One BM25 index shared across both sub-questions.
    build_index.assert_called_once()

    # Dense retrieval still runs independently per sub-question.
    assert embedding.call_count == 2

    # The same authorized chunk is found by both queries.
    assert len(state.evidence) == 1

    evidence = state.evidence[0]

    assert (evidence.document_id, evidence.chunk_id) == ids["nist.pdf"]
    assert evidence.global_rank == 1
    assert evidence.global_rrf_score > 0

    # Preserve provenance from both sub-questions.
    assert [match.sub_question for match in evidence.query_matches] == state.sub_questions


@pytest.mark.parametrize("target", ["ready", "empty", "foreign"])
@pytest.mark.parametrize("mode", ["normal", "plan_fallback", "extract_fallback"])
def test_default_five_step_pipeline_with_real_retrieval(corpus, monkeypatch, target, mode):
    owner, _, collection, empty, foreign, ids, embedding = corpus
    question = "Vai trò của PEP là gì?"
    adapter = Mock(wraps=MockAdapter())
    if mode == "plan_fallback":
        adapter.generate_plan.side_effect = LLMOutputValidationError("Invalid plan")
    elif mode == "extract_fallback":
        adapter.extract_findings.side_effect = LLMOutputValidationError("Invalid extraction")
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    state = make_research_state(
        question, {"ready": collection, "empty": empty, "foreign": foreign}[target], owner
    )
    events = []

    def progress(name, status, ms):
        events.append(StepOut(name=name, status=status, duration_ms=ms))

    if target == "foreign":
        with pytest.raises(PermissionError):
            run_pipeline(state, progress)
        embedding.assert_not_called()
        adapter.extract_findings.assert_not_called()
        adapter.generate_answer.assert_not_called()
        assert [(e.name, e.status) for e in events] == [
            ("plan", "running"),
            ("plan", "done"),
            ("retrieve", "running"),
        ]
    else:
        run_pipeline(state, progress)
        assert [(e.name, e.status) for e in events] == [
            (name, status) for name, _ in STEPS for status in ("running", "done")
        ]
        assert all(e.duration_ms >= 0 for e in events if e.status == "done")
        if target == "empty":
            embedding.assert_not_called()
            adapter.extract_findings.assert_not_called()
            adapter.generate_answer.assert_not_called()
            assert state.findings == []
            assert state.report_markdown == CANONICAL_NO_EVIDENCE_REPORT
            assert state.citations == []
        else:
            assert embedding.call_args_list == [call(q) for q in state.sub_questions]
            assert len(state.evidence) == 1
            assert [
                match.sub_question for match in state.evidence[0].query_matches
            ] == state.sub_questions
            adapter.extract_findings.assert_called_once()
            adapter.generate_answer.assert_called_once()
            original_question, sources = adapter.generate_answer.call_args.args
            passed_findings = adapter.generate_answer.call_args.kwargs["findings"]
            assert original_question == question and len(sources) == 1
            if mode == "extract_fallback":
                assert state.findings == passed_findings == []
            else:
                assert len(passed_findings) == 1
                assert passed_findings[0].chunk_id == ids["nist.pdf"][1]
            assert len(state.citations) == 1
            citation = CitationOut.model_validate(state.citations[0])
            assert (str(citation.document_id), str(citation.chunk_id)) == ids["nist.pdf"]
            assert (citation.filename, citation.page, citation.section) == ("nist.pdf", 12, "PEP")
            assert "private" not in state.report_markdown and "draft" not in state.report_markdown
    adapter.generate_plan.assert_called_once_with(question)
    assert len(state.sub_questions) == (1 if mode == "plan_fallback" else 3)
    if mode == "plan_fallback":
        assert state.sub_questions == [question]
