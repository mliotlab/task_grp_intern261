"""Hybrid retrieval: Dense Search + BM25 + Reciprocal Rank Fusion (ERA-39)."""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any

from rank_bm25 import BM25Okapi
from sqlalchemy import and_, or_, select

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models.collection import Collection
from app.models.document import (
    Chunk,
    Document,
    DocumentStatus,
)
from workers.research.reranker import rerank_candidates
from workers.research.retrieve import retrieve_top_k

logger = logging.getLogger(__name__)

# Preserve technical terms such as 800-53, MFA and CVE-2024-1234.
TOKEN_PATTERN = re.compile(r"(?u)\b\w+(?:[-./]\w+)*\b")


# ============================================================
# Step 1: Tokenization
# ============================================================


def _tokenize(text: str) -> list[str]:
    """Normalize and tokenize text for BM25."""

    if not isinstance(text, str):
        raise TypeError("Text must be a string.")

    return TOKEN_PATTERN.findall(text.casefold())


# ============================================================
# Step 2: Resolve retrieval configuration
# ============================================================


def _resolve_retrieval_params(
    top_k: int | None = None,
    candidate_k: int | None = None,
    rrf_k: int | None = None,
) -> tuple[int, int, int]:
    """Resolve retrieval parameters from explicit arguments or Settings."""

    settings = get_settings()

    resolved = (
        settings.retrieval_top_k if top_k is None else top_k,
        settings.retrieval_candidate_k if candidate_k is None else candidate_k,
        settings.retrieval_rrf_k if rrf_k is None else rrf_k,
    )

    names = ("top_k", "candidate_k", "rrf_k")

    for name, value in zip(names, resolved, strict=True):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer.")

    resolved_top_k, resolved_candidate_k, _ = resolved

    if resolved_candidate_k < resolved_top_k:
        raise ValueError("candidate_k must be >= top_k.")

    return resolved


# ============================================================
# Step 3: Load authorized corpus
# ============================================================


def _load_authorized_chunks(
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
) -> list[dict[str, Any]]:
    """Load READY chunks from a collection owned by the requesting user."""

    with get_sessionmaker()() as db:
        # Verify collection ownership before retrieving its contents.
        collection_exists = db.execute(
            select(Collection.id).where(
                Collection.id == collection_id,
                Collection.owner_id == owner_id,
            )
        ).scalar_one_or_none()

        if collection_exists is None:
            raise PermissionError("Collection does not exist or does not belong to this owner.")

        stmt = (
            select(
                Chunk.id.label("chunk_id"),
                Document.id.label("document_id"),
                Document.filename.label("filename"),
                Chunk.ordinal.label("ordinal"),
                Chunk.text.label("text"),
                Chunk.page.label("page"),
                Chunk.section.label("section"),
            )
            .join(
                Document,
                Chunk.document_id == Document.id,
            )
            .join(
                Collection,
                Document.collection_id == Collection.id,
            )
            .where(
                Document.collection_id == collection_id,
                Document.owner_id == owner_id,
                Collection.owner_id == owner_id,
                Document.status == DocumentStatus.READY,
            )
            .order_by(Chunk.id)
        )

        rows = db.execute(stmt).all()

        return [
            {
                "chunk_id": str(row.chunk_id),
                "document_id": str(row.document_id),
                "filename": row.filename,
                "ordinal": row.ordinal,
                "text": row.text,
                "page": row.page,
                "section": row.section,
            }
            for row in rows
        ]


def load_neighbor_chunks(
    targets: list[tuple[uuid.UUID, int]],
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
) -> dict[tuple[str, int], dict[str, Any]]:
    """Load authorized READY neighbor chunks by (document_id, ordinal) pairs (ERA-91)."""

    if not isinstance(collection_id, uuid.UUID):
        raise ValueError("Invalid collection_id.")

    if not isinstance(owner_id, uuid.UUID):
        raise ValueError("Invalid owner_id.")

    unique_targets: list[tuple[uuid.UUID, int]] = []
    seen_targets: set[tuple[uuid.UUID, int]] = set()
    for doc_id, ordinal in targets:
        if (
            isinstance(doc_id, uuid.UUID)
            and isinstance(ordinal, int)
            and not isinstance(ordinal, bool)
            and ordinal >= 0
            and (doc_id, ordinal) not in seen_targets
        ):
            seen_targets.add((doc_id, ordinal))
            unique_targets.append((doc_id, ordinal))

    if not unique_targets:
        return {}

    pair_filters = or_(
        *(
            and_(Chunk.document_id == doc_id, Chunk.ordinal == ordinal)
            for doc_id, ordinal in unique_targets
        )
    )

    stmt = (
        select(
            Chunk.id.label("chunk_id"),
            Document.id.label("document_id"),
            Document.filename.label("filename"),
            Chunk.ordinal.label("ordinal"),
            Chunk.text.label("text"),
            Chunk.page.label("page"),
            Chunk.section.label("section"),
        )
        .join(
            Document,
            Chunk.document_id == Document.id,
        )
        .join(
            Collection,
            Document.collection_id == Collection.id,
        )
        .where(
            Document.collection_id == collection_id,
            Document.owner_id == owner_id,
            Collection.owner_id == owner_id,
            Document.status == DocumentStatus.READY,
            pair_filters,
        )
        .order_by(Chunk.document_id, Chunk.ordinal, Chunk.id)
    )

    with get_sessionmaker()() as db:
        rows = db.execute(stmt).all()

    neighbors: dict[tuple[str, int], dict[str, Any]] = {}
    for row in rows:
        key = (str(row.document_id), int(row.ordinal))
        neighbors.setdefault(
            key,
            {
                "chunk_id": str(row.chunk_id),
                "document_id": str(row.document_id),
                "filename": row.filename,
                "ordinal": int(row.ordinal),
                "text": row.text,
                "page": row.page,
                "section": row.section,
            },
        )
    return neighbors


# ============================================================
# Step 4: Dense Retrieval
# ============================================================


def _dense_search(
    question: str,
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
    candidate_k: int,
) -> list[dict[str, Any]]:
    """Retrieve dense candidates using the ERA-11 baseline."""

    baseline_results = retrieve_top_k(
        question=question,
        collection_id=collection_id,
        owner_id=owner_id,
        top_k=candidate_k,
    )

    results: list[dict[str, Any]] = []

    for item in baseline_results:
        result = {key: value for key, value in item.items() if key not in {"rank", "score"}}

        result["dense_rank"] = item["rank"]
        result["dense_score"] = item["score"]

        results.append(result)

    return results


# ============================================================
# Step 5: BM25 Retrieval
# ============================================================


@dataclass(frozen=True)
class _BM25Index:
    """BM25 index built from one authorized corpus."""

    retriever: BM25Okapi
    chunks: tuple[dict[str, Any], ...]
    tokenized_documents: tuple[tuple[str, ...], ...]


def _build_bm25_index(
    chunks: list[dict[str, Any]],
) -> _BM25Index | None:
    """Build a BM25 index from the supplied corpus."""

    if not chunks:
        return None

    # Tokenize each document exactly once during index construction.
    tokenized_documents = [_tokenize(chunk["text"]) for chunk in chunks]

    # Exclude documents without searchable tokens.
    valid_documents = [
        (chunk, tokens)
        for chunk, tokens in zip(
            chunks,
            tokenized_documents,
            strict=True,
        )
        if tokens
    ]

    if not valid_documents:
        return None

    valid_chunks = tuple(chunk for chunk, _ in valid_documents)

    corpus = [tokens for _, tokens in valid_documents]

    retriever = BM25Okapi(corpus)

    return _BM25Index(
        retriever=retriever,
        chunks=valid_chunks,
        tokenized_documents=tuple(tuple(tokens) for tokens in corpus),
    )


def _search_bm25_index(
    index: _BM25Index | None,
    query: str,
    candidate_k: int,
) -> list[dict[str, Any]]:
    """Search an existing BM25 index without rebuilding the corpus."""

    query_tokens = _tokenize(query)

    if index is None or not query_tokens:
        return []

    scores = index.retriever.get_scores(query_tokens)

    # Preserve ERA-39 behavior: only include documents
    # sharing at least one token with the query.
    query_token_set = set(query_tokens)

    ranked_indices = [
        position
        for position, tokens in enumerate(index.tokenized_documents)
        if query_token_set.intersection(tokens)
    ]

    # Sort by BM25 score descending.
    # Use chunk_id as deterministic tie-breaker.
    ranked_indices.sort(
        key=lambda position: (
            -float(scores[position]),
            index.chunks[position]["chunk_id"],
        )
    )

    results: list[dict[str, Any]] = []

    for rank, position in enumerate(
        ranked_indices[:candidate_k],
        start=1,
    ):
        results.append(
            {
                **index.chunks[position],
                "bm25_rank": rank,
                "bm25_score": round(float(scores[position]), 6),
            }
        )

    return results


def _bm25_search(
    chunks: list[dict[str, Any]],
    query: str,
    candidate_k: int,
) -> list[dict[str, Any]]:
    """Backward-compatible BM25 search for a single query."""

    index = _build_bm25_index(chunks)

    return _search_bm25_index(
        index=index,
        query=query,
        candidate_k=candidate_k,
    )


# ============================================================
# Step 6: Reciprocal Rank Fusion
# ============================================================


def _reciprocal_rank_fusion(
    dense_results: list[dict[str, Any]],
    bm25_results: list[dict[str, Any]],
    rrf_k: int,
) -> list[dict[str, Any]]:
    """Merge Dense and BM25 rankings using Reciprocal Rank Fusion."""

    if isinstance(rrf_k, bool) or not isinstance(rrf_k, int) or rrf_k <= 0:
        raise ValueError("rrf_k must be a positive integer.")

    fused: dict[str, dict[str, Any]] = {}

    rankings = [
        ("dense", dense_results),
        ("bm25", bm25_results),
    ]

    for method, ranking in rankings:
        for rank, result in enumerate(ranking, start=1):
            chunk_id = result["chunk_id"]

            # Create or update the candidate.
            if chunk_id not in fused:
                fused[chunk_id] = dict(result)
                fused[chunk_id]["rrf_score"] = 0.0
            else:
                fused[chunk_id].update(result)

            # RRF contribution = 1 / (k + rank).
            fused[chunk_id]["rrf_score"] += 1.0 / (rrf_k + rank)

            fused[chunk_id][f"{method}_rank"] = rank

    # Sort by fused score descending.
    ranked_results = sorted(
        fused.values(),
        key=lambda item: (
            -item["rrf_score"],
            item["chunk_id"],
        ),
    )

    results: list[dict[str, Any]] = []

    for rank, item in enumerate(ranked_results, start=1):
        results.append(
            {
                **item,
                "rank": rank,
                "rrf_score": round(item["rrf_score"], 6),
            }
        )

    return results


# ============================================================
# Step 7: Hybrid Retrieval service
# ============================================================


def retrieve_hybrid(
    question: str,
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
    top_k: int | None = None,
    candidate_k: int | None = None,
    rrf_k: int | None = None,
) -> list[dict[str, Any]]:
    """Backward-compatible single-query Hybrid Retrieval."""

    results_by_question = retrieve_hybrid_many(
        questions=[question],
        collection_id=collection_id,
        owner_id=owner_id,
        top_k=top_k,
        candidate_k=candidate_k,
        rrf_k=rrf_k,
    )

    return results_by_question[0]


# ============================================================
# Step 8: Multi-query Hybrid Retrieval (ERA-61)
# ============================================================


def retrieve_hybrid_many(
    questions: list[str],
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
    top_k: int | None = None,
    candidate_k: int | None = None,
    rrf_k: int | None = None,
) -> list[list[dict[str, Any]]]:
    """Retrieve Hybrid Top-K evidence for multiple questions.

    The corpus and BM25 index are shared across all questions.
    Each question retains its own Dense, BM25 and RRF ranking.
    """

    # 1. Validate inputs.
    if not isinstance(questions, list) or not questions:
        raise ValueError("Questions must be a non-empty list.")

    normalized_questions: list[str] = []

    for question in questions:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Questions must not contain empty values.")

        normalized_questions.append(question.strip())

    if not isinstance(collection_id, uuid.UUID):
        raise ValueError("Invalid collection_id.")

    if not isinstance(owner_id, uuid.UUID):
        raise ValueError("Invalid owner_id.")

    # 2. Resolve retrieval parameters once.
    top_k, candidate_k, rrf_k = _resolve_retrieval_params(
        top_k=top_k,
        candidate_k=candidate_k,
        rrf_k=rrf_k,
    )

    # 3. Load authorized corpus once.
    authorized_chunks = _load_authorized_chunks(
        collection_id=collection_id,
        owner_id=owner_id,
    )

    if not authorized_chunks:
        return [[] for _ in normalized_questions]

    # 4. Build BM25 index once for the shared corpus.
    bm25_index = _build_bm25_index(authorized_chunks)

    # 5. Retrieve independently for each question.
    reranker_enabled = bool(getattr(get_settings(), "reranker_enabled", False))
    results_by_question: list[list[dict[str, Any]]] = []

    for question in normalized_questions:
        dense_results = _dense_search(
            question=question,
            collection_id=collection_id,
            owner_id=owner_id,
            candidate_k=candidate_k,
        )

        bm25_results = _search_bm25_index(
            index=bm25_index,
            query=question,
            candidate_k=candidate_k,
        )

        fused_results = _reciprocal_rank_fusion(
            dense_results=dense_results,
            bm25_results=bm25_results,
            rrf_k=rrf_k,
        )

        if reranker_enabled:
            top_results = rerank_candidates(
                query=question,
                candidates=fused_results,
                top_k=top_k,
            )
        else:
            top_results = fused_results[:top_k]

        results_by_question.append(top_results)

    return results_by_question
