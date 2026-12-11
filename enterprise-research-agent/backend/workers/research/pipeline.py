"""Research pipeline: plan → retrieve → extract → write → verify citations (FR-05).

Each step is a small, separately testable function. The runner reports progress for the UI
(FR-04); RQ retries restart the pipeline, since intermediate state is not checkpointed.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from workers.llm.base import ExtractedFinding
from workers.llm.errors import LLMOutputValidationError
from workers.llm.factory import get_llm_adapter
from workers.llm.prompts import CANONICAL_NO_EVIDENCE_REPORT, NO_EVIDENCE
from workers.research.citations import (
    deduplicate_evidence,
    normalize_and_validate_citations,
    to_llm_evidence,
)
from workers.research.hybrid_retrieval import load_neighbor_chunks, retrieve_hybrid_many

logger = logging.getLogger(__name__)


@dataclass
class EvidenceMatch:
    """Record how one sub-question retrieved an evidence chunk."""

    sub_question: str
    rank: int
    rrf_score: float
    dense_rank: int | None = None
    bm25_rank: int | None = None


@dataclass
class Evidence:
    """A unique retrieved chunk with aggregated retrieval provenance.

    A chunk may be retrieved by multiple sub-questions.

    `sub_question` and `rrf_score` are legacy compatibility fields
    representing only the first query that retrieved this chunk.

    Use `query_matches` for complete per-query provenance.
    Use `global_rrf_score` and `global_rank` for aggregate ranking.
    """

    sub_question: str
    chunk_id: str
    document_id: str
    filename: str
    text: str
    page: int | None = None
    section: str | None = None
    rrf_score: float = 0.0
    query_matches: list[EvidenceMatch] = field(default_factory=list)
    # Ranking across all sub-questions.
    global_rank: int = 0
    global_rrf_score: float = 0.0
    ordinal: int | None = None


@dataclass
class ResearchState:
    """State shared between Research Pipeline steps."""

    question: str
    collection_id: uuid.UUID
    owner_id: uuid.UUID
    sub_questions: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    findings: list[ExtractedFinding] = field(default_factory=list)
    report_markdown: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)


def _aggregate_evidence(
    sub_questions: list[str],
    results_by_question: list[list[dict[str, Any]]],
    rrf_k: int,
) -> list[Evidence]:
    """Aggregate evidence using multi-query RRF while preserving provenance."""

    if len(sub_questions) != len(results_by_question):
        raise ValueError("Number of sub-questions must match number of result groups.")

    if isinstance(rrf_k, bool) or not isinstance(rrf_k, int) or rrf_k <= 0:
        raise ValueError("rrf_k must be a positive integer.")

    evidence_by_chunk: dict[str, Evidence] = {}

    for sub_question, results in zip(
        sub_questions,
        results_by_question,
        strict=True,
    ):
        if not isinstance(sub_question, str) or not sub_question.strip():
            raise ValueError("Sub-questions must not be empty.")

        sub_question = sub_question.strip()

        for result in results:
            chunk_id = str(result["chunk_id"])
            document_id = str(result["document_id"])
            rank = int(result["rank"])

            if rank <= 0:
                raise ValueError("Retrieval rank must be positive.")

            match = EvidenceMatch(
                sub_question=sub_question,
                rank=rank,
                rrf_score=float(result["rrf_score"]),
                dense_rank=result.get("dense_rank"),
                bm25_rank=result.get("bm25_rank"),
            )

            # Global RRF contribution from this sub-question.
            contribution = 1.0 / (rrf_k + match.rank)

            existing = evidence_by_chunk.get(chunk_id)
            raw_ordinal = result.get("ordinal")
            ordinal = (
                raw_ordinal
                if isinstance(raw_ordinal, int) and not isinstance(raw_ordinal, bool)
                else None
            )

            if existing is None:
                evidence_by_chunk[chunk_id] = Evidence(
                    sub_question=sub_question,
                    chunk_id=chunk_id,
                    document_id=document_id,
                    filename=result["filename"],
                    text=result["text"],
                    page=result.get("page"),
                    section=result.get("section"),
                    rrf_score=match.rrf_score,
                    query_matches=[match],
                    global_rrf_score=contribution,
                    ordinal=ordinal,
                )
                continue

            # Ensure duplicate chunk IDs refer to identical source metadata.
            if (
                existing.document_id != document_id
                or existing.filename != result["filename"]
                or existing.text != result["text"]
                or existing.page != result.get("page")
                or existing.section != result.get("section")
            ):
                raise ValueError(f"Inconsistent metadata for chunk {chunk_id}.")
            if existing.ordinal is None and ordinal is not None:
                existing.ordinal = ordinal
            elif (
                existing.ordinal is not None and ordinal is not None and existing.ordinal != ordinal
            ):
                raise ValueError(f"Inconsistent metadata for chunk {chunk_id}.")

            # Preserve the ranking information of this sub-question.
            existing.query_matches.append(match)
            existing.global_rrf_score += contribution

    # Rank all unique chunks by global RRF score.
    ranked_evidence = sorted(
        evidence_by_chunk.values(),
        key=lambda item: (
            -item.global_rrf_score,
            item.chunk_id,
        ),
    )

    for rank, evidence in enumerate(ranked_evidence, start=1):
        evidence.global_rank = rank

    # Keep every unique chunk to preserve sub-question coverage.
    return ranked_evidence


def _limit_evidence(
    evidence: list[Evidence],
    max_evidence: int,
) -> list[Evidence]:
    """Limit evidence while preserving each sub-question's top-ranked chunk."""

    if isinstance(max_evidence, bool) or not isinstance(max_evidence, int) or max_evidence <= 0:
        raise ValueError("max_evidence must be a positive integer.")

    if not evidence:
        return []

    # Preserve the top-1 chunk of every sub-question.
    protected_ids = {
        item.chunk_id for item in evidence if any(match.rank == 1 for match in item.query_matches)
    }

    # A shared chunk is counted only once, even if it is top-1
    # for multiple sub-questions.
    if len(protected_ids) > max_evidence:
        raise ValueError(
            "max_evidence is smaller than the number of "
            "distinct top-ranked chunks across sub-questions."
        )

    ranked_evidence = sorted(
        evidence,
        key=lambda item: item.global_rank,
    )

    selected_ids = set(protected_ids)

    selected = [item for item in ranked_evidence if item.chunk_id in protected_ids]

    # Fill remaining slots according to global ranking.
    for item in ranked_evidence:
        if len(selected) >= max_evidence:
            break

        if item.chunk_id not in selected_ids:
            selected.append(item)
            selected_ids.add(item.chunk_id)

    return sorted(
        selected,
        key=lambda item: item.global_rank,
    )


def _expand_neighbor_evidence(
    selected: list[Evidence],
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
    neighbor_after: int,
    max_neighbor_chunks: int,
) -> list[Evidence]:
    """Pull consecutive neighbor chunks (ordinal + offset) after prioritized hits (ERA-91)."""

    if not selected or neighbor_after <= 0 or max_neighbor_chunks <= 0:
        return list(selected)

    top1_parents = sorted(
        (item for item in selected if any(match.rank == 1 for match in item.query_matches)),
        key=lambda item: item.global_rank,
    )
    top1_ids = {item.chunk_id for item in top1_parents}
    other_parents = sorted(
        (item for item in selected if item.chunk_id not in top1_ids),
        key=lambda item: item.global_rank,
    )
    prioritized_parents = [*top1_parents, *other_parents]

    existing_chunk_ids = {item.chunk_id for item in selected}
    existing_doc_ordinals = {
        (item.document_id, item.ordinal) for item in selected if item.ordinal is not None
    }

    candidate_targets: list[tuple[uuid.UUID, int]] = []
    for parent in prioritized_parents:
        if parent.ordinal is None:
            continue
        try:
            doc_uuid = uuid.UUID(parent.document_id)
        except ValueError:
            continue
        for offset in range(1, neighbor_after + 1):
            target_ordinal = parent.ordinal + offset
            if (parent.document_id, target_ordinal) not in existing_doc_ordinals:
                candidate_targets.append((doc_uuid, target_ordinal))

    if not candidate_targets:
        return list(selected)

    fetched = load_neighbor_chunks(
        targets=candidate_targets,
        collection_id=collection_id,
        owner_id=owner_id,
    )
    if not fetched:
        return list(selected)

    seen_chunk_ids = set(existing_chunk_ids)
    neighbors_by_parent: dict[str, list[Evidence]] = {}
    added = 0

    for parent in prioritized_parents:
        if added >= max_neighbor_chunks:
            break
        if parent.ordinal is None:
            continue
        for offset in range(1, neighbor_after + 1):
            if added >= max_neighbor_chunks:
                break
            chunk = fetched.get((parent.document_id, parent.ordinal + offset))
            if chunk is None:
                continue
            chunk_id = chunk["chunk_id"]
            if chunk_id in seen_chunk_ids or not str(chunk.get("text", "")).strip():
                continue
            seen_chunk_ids.add(chunk_id)
            added += 1
            neighbors_by_parent.setdefault(parent.chunk_id, []).append(
                Evidence(
                    sub_question=parent.sub_question,
                    chunk_id=chunk_id,
                    document_id=chunk["document_id"],
                    filename=chunk["filename"],
                    text=chunk["text"],
                    page=chunk.get("page"),
                    section=chunk.get("section"),
                    rrf_score=0.0,
                    query_matches=[],
                    global_rank=0,
                    global_rrf_score=0.0,
                    ordinal=chunk.get("ordinal"),
                )
            )

    expanded: list[Evidence] = []
    for item in selected:
        expanded.append(item)
        expanded.extend(neighbors_by_parent.get(item.chunk_id, ()))
    return expanded


# ============================================================
# Step 1: Plan
# ============================================================


def plan(state: ResearchState) -> ResearchState:
    """Phân rã câu hỏi; chỉ fallback khi nội dung plan không đạt hợp đồng."""
    if not state.question.strip():
        raise ValueError("Question must not be blank.")
    try:
        response = get_llm_adapter().generate_plan(state.question)
    except LLMOutputValidationError:
        # Bỏ toàn bộ plan lỗi, giữ câu hỏi gốc đầy đủ. Adapter vẫn strict 3–5;
        # lỗi timeout/API/quota/cấu hình phải truyền về worker, không bị nuốt ở đây.
        logger.warning("Research planning fallback: reason=invalid_output", extra={"step": "plan"})
        sub_questions = [state.question.strip()]
    else:
        sub_questions = list(response.sub_questions)
    # Thay toàn bộ sau khi có kết quả: không nối câu cũ hoặc cập nhật dở khi lỗi hạ tầng.
    state.sub_questions = sub_questions
    return state


# ============================================================
# Step 2: Hybrid Retrieval
# ============================================================


def retrieve(state: ResearchState) -> ResearchState:
    """Retrieve and globally rank evidence for all sub-questions."""

    # 1. Validate required state.
    if not isinstance(state.collection_id, uuid.UUID):
        raise ValueError("Invalid collection_id.")

    if not isinstance(state.owner_id, uuid.UUID):
        raise ValueError("Invalid owner_id.")

    if not state.sub_questions:
        raise ValueError("No sub-questions available. Run plan() before retrieve().")

    normalized_questions: list[str] = []

    for sub_question in state.sub_questions:
        if not isinstance(sub_question, str) or not sub_question.strip():
            raise ValueError("Sub-questions must not be empty.")

        normalized_questions.append(sub_question.strip())

    # 2. Retrieve for all sub-questions using one shared BM25 index.
    results_by_question = retrieve_hybrid_many(
        questions=normalized_questions,
        collection_id=state.collection_id,
        owner_id=state.owner_id,
    )

    # 3. Aggregate, deduplicate and calculate global ranking.
    settings = get_settings()

    aggregated_evidence = _aggregate_evidence(
        sub_questions=normalized_questions,
        results_by_question=results_by_question,
        rrf_k=settings.retrieval_rrf_k,
    )

    # 4. Limit evidence while preserving sub-question coverage.
    selected_evidence = _limit_evidence(
        evidence=aggregated_evidence,
        max_evidence=settings.research_max_evidence,
    )

    # 5. Expand consecutive neighbor chunks after top hits (ERA-91).
    neighbor_after = int(getattr(settings, "research_neighbor_after", 0))
    max_neighbor_chunks = int(getattr(settings, "research_max_neighbor_chunks", 0))
    state.evidence = _expand_neighbor_evidence(
        selected=selected_evidence,
        collection_id=state.collection_id,
        owner_id=state.owner_id,
        neighbor_after=neighbor_after,
        max_neighbor_chunks=max_neighbor_chunks,
    )

    return state


def extract(state: ResearchState) -> ResearchState:
    """Rút trích phát hiện gắn chunk_id; chỉ fallback khi output sai hợp đồng."""
    if not state.question.strip():
        raise ValueError("Question must not be blank.")
    sources = deduplicate_evidence(state.evidence)
    if not sources:
        state.findings = []
        return state
    try:
        response = get_llm_adapter().extract_findings(
            state.question,
            to_llm_evidence(sources),
            sub_questions=state.sub_questions,
        )
    except LLMOutputValidationError:
        # Bỏ toàn bộ findings lỗi để write tự tổng hợp từ evidence gốc; không nuốt lỗi hạ tầng.
        logger.warning(
            "Research extraction fallback: reason=invalid_output", extra={"step": "extract"}
        )
        findings: list[ExtractedFinding] = []
    else:
        findings = list(response.findings)
    state.findings = findings
    return state


def write(state: ResearchState) -> ResearchState:
    """Generate once from ordered sources; empty evidence never calls the LLM."""
    sources = deduplicate_evidence(state.evidence)
    if not sources:
        state.report_markdown = CANONICAL_NO_EVIDENCE_REPORT
    else:
        response = get_llm_adapter().generate_answer(
            state.question,
            to_llm_evidence(sources),
            findings=state.findings,
        )
        answer = response.report_markdown.strip()
        state.report_markdown = CANONICAL_NO_EVIDENCE_REPORT if answer == NO_EVIDENCE else answer
    state.citations = []
    return state


def verify_citations(state: ResearchState) -> ResearchState:
    """Validate source membership; semantic support is measured separately in evaluation."""
    result = normalize_and_validate_citations(
        state.report_markdown, deduplicate_evidence(state.evidence)
    )
    state.report_markdown = result.report_markdown
    state.citations = result.citations
    return state


# Luồng đầy đủ 5 bước (bật mặc định từ ERA-64B).
STEPS: list[tuple[str, Callable[[ResearchState], ResearchState]]] = [
    ("plan", plan),
    ("retrieve", retrieve),
    ("extract", extract),
    ("write", write),
    ("verify_citations", verify_citations),
]

# Giữ lại luồng 3 bước của Sprint 2 cho các test/caller truyền `steps` tường minh.
WALKING_SKELETON_STEPS: list[tuple[str, Callable[[ResearchState], ResearchState]]] = [
    ("retrieve", retrieve),
    ("write", write),
    ("verify_citations", verify_citations),
]


def make_research_state(
    question: str,
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
) -> ResearchState:
    if not question.strip():
        raise ValueError("Question must not be blank.")
    return ResearchState(
        question=question.strip(),
        collection_id=collection_id,
        owner_id=owner_id,
    )


def make_walking_skeleton_state(
    question: str,
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
) -> ResearchState:
    if not question.strip():
        raise ValueError("Question must not be blank.")
    return ResearchState(
        question=question.strip(),
        collection_id=collection_id,
        owner_id=owner_id,
        sub_questions=[question.strip()],
    )


ProgressCallback = Callable[[str, str, float | None], None]


def run_pipeline(
    state: ResearchState,
    on_progress: ProgressCallback,
    steps: list[tuple[str, Callable[[ResearchState], ResearchState]]] | None = None,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> ResearchState:
    """Run the 5-step research pipeline by default; callers may explicitly supply other steps."""
    if steps is None:
        steps = STEPS
    for name, step in steps:
        if is_cancelled():
            on_progress(name, "cancelled", None)
            break
        on_progress(name, "running", None)
        start = time.perf_counter()
        state = step(state)

        duration_ms = round(
            (time.perf_counter() - start) * 1000,
            1,
        )

        on_progress(name, "done", duration_ms)

    return state
