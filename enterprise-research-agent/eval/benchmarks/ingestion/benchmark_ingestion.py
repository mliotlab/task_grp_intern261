"""Benchmark the production ingestion pipeline with a 100-page PDF."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pymupdf
from sqlalchemy import delete, func, select

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_sessionmaker  # noqa: E402
from app.models import Collection, Document, DocumentStatus, User  # noqa: E402
from app.models.document import Chunk  # noqa: E402
from workers.embedding import BATCH_SIZE  # noqa: E402
from workers.ingestion.tasks import process_document  # noqa: E402

RESULTS_DIR = REPO_ROOT / "eval/benchmarks/ingestion/results"
TARGET_SECONDS = 120.0


def _ram_bytes() -> int | None:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None


def _git_commit() -> str | None:
    git_executable = shutil.which("git")
    if git_executable is None:
        return None

    try:
        result = subprocess.run(  # noqa: S603 - fixed executable and arguments; shell is disabled.
            [git_executable, "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _cleanup(factory, user_id, collection_id, document_id) -> None:
    with factory() as db:
        if document_id:
            db.execute(delete(Chunk).where(Chunk.document_id == document_id))
            db.execute(delete(Document).where(Document.id == document_id))
        if collection_id:
            db.execute(delete(Collection).where(Collection.id == collection_id))
        if user_id:
            db.execute(delete(User).where(User.id == user_id))
        db.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="Path to the 100-page PDF")
    args = parser.parse_args()
    pdf_path = args.pdf.expanduser().resolve()
    if not pdf_path.is_file():
        parser.error(f"PDF does not exist: {pdf_path}")

    with pymupdf.open(pdf_path) as pdf:
        page_count = len(pdf)
    if page_count != 100:
        parser.error(f"Expected 100 pages, got {page_count}")

    settings = get_settings()
    provider = settings.embedding_provider
    model = settings.embedding_model if provider == "gemini" else settings.local_embedding_model
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    result_file = RESULTS_DIR / f"{run_id}-{provider}.json"
    log_file = RESULTS_DIR / f"{run_id}-{provider}.log"
    logging.basicConfig(
        filename=log_file,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=True,
    )
    logger = logging.getLogger("ingestion_benchmark")
    factory = get_sessionmaker()
    user_id = collection_id = document_id = None
    timings: dict[str, float] = {}
    result: dict = {"status": "not_started", "chunk_count": 0}
    file_bytes = pdf_path.read_bytes()
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()
    git_commit = _git_commit()



    try:
        with factory() as db:
            user = User(
                email=f"benchmark-{uuid.uuid4().hex}@example.com",
                password_hash=uuid.uuid4().hex,
            )
            db.add(user)
            db.flush()
            collection = Collection(owner_id=user.id, name=f"ERA-62 {run_id}")
            db.add(collection)
            db.flush()
            document = Document(
                owner_id=user.id,
                collection_id=collection.id,
                filename=pdf_path.name,
                content_type="application/pdf",
                size_bytes=len(file_bytes),
                sha256=file_sha256,
                storage_path=str(pdf_path),
                status=DocumentStatus.QUEUED,
                attempts=0,
            )
            db.add(document)
            db.flush()
            user_id, collection_id, document_id = user.id, collection.id, document.id
            db.commit()
        git_commit = _git_commit()
        started = time.perf_counter()
        process_document(str(document_id), timings=timings)
        pipeline_seconds = time.perf_counter() - started
        with factory() as db:
            document = db.get(Document, document_id)
            result.update(
                status=document.status.value if document else "missing",
                error=document.error if document else "Document disappeared",
                chunk_count=db.scalar(
                    select(func.count()).select_from(Chunk).where(Chunk.document_id == document_id)
                ),
                pipeline_seconds=pipeline_seconds,
            )
    except Exception as exc:
        logger.exception("Benchmark ingestion raised an exception")
        result.update(status="error", error=f"{type(exc).__name__}: {exc}")
    finally:
        total = timings.get("total_seconds")
        embed = timings.get("embed_seconds", 0.0)
        result.update(
            timings=timings,
            embedding_chunks_per_second=(result["chunk_count"] / embed if embed else None),
            nfr03_target_seconds=TARGET_SECONDS,
            nfr03_passed=(
                result["status"] == "ready" and total is not None and total <= TARGET_SECONDS
            ),
            input={
                "path": pdf_path.name,
                "pages": page_count,
                "size_bytes": len(file_bytes),
                "sha256": file_sha256,
            },
            configuration={
                "embedding_provider": provider,
                "embedding_model": model,
                "embedding_dim": settings.embedding_dim,
                "batch_size": BATCH_SIZE,
                "embedding_max_texts_per_minute": settings.embedding_max_texts_per_minute,
                "chunk_strategy": settings.chunk_strategy,
                "chunk_size": settings.chunk_size,
                "chunk_overlap": settings.chunk_overlap,
            },
            environment={
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "os": platform.platform(),
                "architecture": platform.machine(),
                "processor": platform.processor(),
                "cpu_count": os.cpu_count(),
                "ram_bytes": _ram_bytes(),
                "python": sys.version,
                "git_commit": git_commit,
            },
            log_file=str(log_file.relative_to(REPO_ROOT)),
        )
        try:
            _cleanup(factory, user_id, collection_id, document_id)
        except Exception:
            logger.exception("Benchmark database cleanup failed")
            result["cleanup_warning"] = True
        result_file.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        logger.info("Benchmark result: %s", json.dumps(result, ensure_ascii=False))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print(f"\nResult: {result_file}\nLog:    {log_file}")

    return 0 if result["nfr03_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
