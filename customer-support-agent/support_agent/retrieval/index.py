"""Persistent, exact cosine vector index for the small Sprint 2 corpus."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Protocol
from zipfile import BadZipFile

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from support_agent.retrieval.ingest import Chunk

INDEX_FILENAME = "policy-index.npz"
INDEX_VERSION = 1


class Embedder(Protocol):
    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


class SentenceEmbedder:
    def __init__(self, model_id: str, revision: str | None = None) -> None:
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_id, revision=revision)
        self.is_e5 = "e5-" in model_id.rsplit("/", 1)[-1].lower()

    def encode(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        if self.is_e5:
            prefix = "query: " if query else "passage: "
            texts = [prefix + text for text in texts]
        return self.model.encode(texts, show_progress_bar=False).tolist()


def normalized_vectors(vectors: list[list[float]], expected: int) -> NDArray:
    import numpy as np

    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[0] != expected or not matrix.shape[1]:
        raise ValueError("Embedder returned an incompatible vector matrix.")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms == 0):
        raise ValueError("Embedder returned a non-finite or zero vector.")
    return matrix / norms


def _passage(chunk: Chunk) -> str:
    section = chunk.metadata.get("section")
    return f"{section}\n{chunk.text}" if section else chunk.text


def _cached_passages(directory: Path, model: str, revision: str) -> dict[str, NDArray]:
    """Read reusable vectors only from a compatible, valid published snapshot."""
    import numpy as np

    from support_agent.retrieval.ingest import Chunk

    try:
        with np.load(directory / INDEX_FILENAME, allow_pickle=False) as snapshot:
            info = json.loads(snapshot["metadata"].item())
            vectors = snapshot["vectors"]
        if (info["version"], info["model"], info["revision"]) != (INDEX_VERSION, model, revision):
            return {}
        chunks = [Chunk(**chunk) for chunk in info["chunks"]]
        if (
            vectors.ndim != 2
            or not vectors.shape[1]
            or len(chunks) != len(vectors)
            or not np.isfinite(vectors).all()
            or not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
        ):
            return {}
    except (OSError, ValueError, KeyError, TypeError, BadZipFile):
        return {}
    return {_passage(chunk): vector for chunk, vector in zip(chunks, vectors, strict=True)}


def write_index(
    directory: Path,
    chunks: list[Chunk],
    model: str,
    revision: str | None,
    embedder: Embedder | None,
    *,
    reuse_embeddings: bool = False,
) -> None:
    import numpy as np

    if reuse_embeddings and not (revision and re.fullmatch(r"[0-9a-fA-F]{40}", revision)):
        raise ValueError("Embedding reuse requires a pinned 40-character embedding revision.")
    if chunks:
        passages = [_passage(chunk) for chunk in chunks]
        if reuse_embeddings and revision:
            cached = _cached_passages(directory, model, revision)
            missing = list(dict.fromkeys(passage for passage in passages if passage not in cached))
            if missing:
                embedder = embedder or SentenceEmbedder(model, revision)
                encoded = normalized_vectors(embedder.encode(missing), len(missing))
                if cached and encoded.shape[1] != next(iter(cached.values())).shape[0]:
                    raise ValueError("Cached embedding dimensions differ; rebuild without reuse.")
                cached.update(zip(missing, encoded, strict=True))
            vectors = np.stack([cached[passage] for passage in passages])
        else:
            embedder = embedder or SentenceEmbedder(model, revision)
            vectors = normalized_vectors(embedder.encode(passages), len(passages))
    else:
        vectors = np.empty((0, 0), dtype=np.float32)

    payload = json.dumps(
        {
            "version": INDEX_VERSION,
            "model": model,
            "revision": revision,
            "chunks": [asdict(chunk) for chunk in chunks],
        },
        ensure_ascii=False,
    )
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, suffix=".npz", delete=False) as stream:
        pending = Path(stream.name)
    try:
        np.savez_compressed(pending, metadata=payload, vectors=vectors)
        os.replace(pending, directory / INDEX_FILENAME)
    finally:
        pending.unlink(missing_ok=True)
