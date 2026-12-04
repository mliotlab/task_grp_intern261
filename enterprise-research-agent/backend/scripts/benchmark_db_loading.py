"""Benchmark production authorized chunk loading from PostgreSQL (ERA-61)."""

from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from workers.research.hybrid_retrieval import _load_authorized_chunks

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_REPORT_PATH = REPO_ROOT / "eval/reports/database_loading_benchmark.json"


def benchmark(
    collection_id: uuid.UUID,
    owner_id: uuid.UUID,
    expected_chunks: int,
    repeats: int,
) -> dict:
    """Measure the complete production loader, excluding one warm-up."""

    warmup_chunks = _load_authorized_chunks(collection_id, owner_id)

    if len(warmup_chunks) != expected_chunks:
        raise ValueError(
            f"Expected {expected_chunks:,} chunks, but loader returned {len(warmup_chunks):,}."
        )

    del warmup_chunks
    timings_ms = []

    for run in range(1, repeats + 1):
        start = time.perf_counter()
        chunks = _load_authorized_chunks(collection_id, owner_id)
        elapsed_ms = (time.perf_counter() - start) * 1000

        if len(chunks) != expected_chunks:
            raise ValueError(
                f"Run {run}: expected {expected_chunks:,} chunks, "
                f"but loader returned {len(chunks):,}."
            )

        timings_ms.append(elapsed_ms)
        print(f"Run {run}/{repeats}: {elapsed_ms:.3f} ms")
        del chunks

    return {
        "chunk_count": expected_chunks,
        "repeats": repeats,
        "warmup_runs": 1,
        "median_loading_time_ms": round(statistics.median(timings_ms), 3),
        "min_loading_time_ms": round(min(timings_ms), 3),
        "max_loading_time_ms": round(max(timings_ms), 3),
        "individual_timings_ms": [round(value, 3) for value in timings_ms],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark PostgreSQL authorized chunk loading.")
    parser.add_argument("--collection-id", required=True, type=uuid.UUID)
    parser.add_argument("--owner-id", required=True, type=uuid.UUID)
    parser.add_argument("--expected-chunks", type=int, default=30000)
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument(
        "--report-path",
        type=Path,
        default=DEFAULT_REPORT_PATH,
    )
    args = parser.parse_args()

    if args.expected_chunks <= 0 or args.repeats <= 0:
        parser.error("expected-chunks and repeats must be positive.")

    result = benchmark(
        collection_id=args.collection_id,
        owner_id=args.owner_id,
        expected_chunks=args.expected_chunks,
        repeats=args.repeats,
    )

    report = {
        "benchmark": "ERA-61 PostgreSQL authorized chunk loading",
        "generated_at": datetime.now(UTC).isoformat(),
        "loader": "_load_authorized_chunks(collection_id, owner_id)",
        "methodology": {
            "warmup": "One complete loader call, excluded from measurements.",
            "timing": "Wall-clock time measured around the production loader.",
            "summary": "Median across repeated measurements.",
            "scope": (
                "Includes database session creation, ownership verification, "
                "SQL query, row fetching, and conversion to Python dictionaries."
            ),
            "embedding": (
                "Embeddings are stored to satisfy the schema but are not selected by the loader."
            ),
        },
        "result": result,
    }

    report_path = args.report_path.expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nMedian DB loading time: {result['median_loading_time_ms']:.3f} ms")
    print(f"Report saved to: {report_path}")


if __name__ == "__main__":
    main()
