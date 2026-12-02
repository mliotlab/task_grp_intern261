"""Benchmark BM25 index rebuilding vs. index reuse (ERA-61)."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from workers.research.hybrid_retrieval import (  # noqa: E402
    _bm25_search,
    _build_bm25_index,
    _search_bm25_index,
    _tokenize,
)

DATASET_PATH = REPO_ROOT / "eval/datasets/v0/questions.jsonl"
REPORT_PATH = REPO_ROOT / "eval/reports/bm25_benchmark.json"

TARGET_CHUNK_TOKENS = 160


def load_queries() -> list[dict[str, str]]:
    """Load real query texts from the existing evaluation dataset."""

    if not DATASET_PATH.is_file():
        raise FileNotFoundError(f"Dataset not found: {DATASET_PATH}")

    records = []

    for line in DATASET_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue

        record = json.loads(line)
        records.append(
            {
                "id": record["id"],
                "question": record["question"],
            }
        )

    if not records:
        raise ValueError("Evaluation dataset contains no questions.")

    return records


def build_synthetic_corpus(
    num_chunks: int,
    queries: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Generate one synthetic document represented by multiple chunks."""

    all_tokens = list(
        dict.fromkeys(
            token
            for query in queries
            for token in _tokenize(query["question"])
        )
    )

    if not all_tokens:
        raise ValueError("Cannot generate corpus from empty query vocabulary.")

    chunks = []

    for index in range(num_chunks):
        query = queries[index % len(queries)]["question"]
        query_tokens = _tokenize(query)

        # Rotate through the evaluation vocabulary to vary chunk content.
        extra_tokens = [
            all_tokens[(index * 13 + offset * 7) % len(all_tokens)]
            for offset in range(30)
        ]

        text = (
            f"Tài liệu tham chiếu mô tả nội dung: {query}. "
            f"Các khái niệm liên quan gồm {' '.join(query_tokens)}. "
            f"Phần này trình bày chính sách bảo mật, xác thực, "
            f"kiểm soát truy cập và kiến trúc Zero Trust. "
            f"Các thuật ngữ kỹ thuật gồm {' '.join(extra_tokens)}."
        )

        while len(_tokenize(text)) < TARGET_CHUNK_TOKENS:
            text += (
                " Quy trình quản lý rủi ro và thực thi chính sách "
                f"liên quan đến {' '.join(extra_tokens[:20])}."
            )

        chunks.append(
            {
                "chunk_id": f"synthetic-chunk-{index:06d}",
                "document_id": "synthetic-document-001",
                "filename": "synthetic_nist_reference.pdf",
                "ordinal": index,
                "text": text,
                "page": index // 20 + 1,
                "section": "Synthetic Security Reference",
            }
        )

    return chunks


def run_baseline(
    corpus: list[dict[str, Any]],
    questions: list[str],
    candidate_k: int,
) -> tuple[list[list[dict[str, Any]]], float]:
    """ERA-39 behavior: rebuild BM25 index for every query."""

    start = time.perf_counter()

    results = [
        _bm25_search(
            chunks=corpus,
            query=question,
            candidate_k=candidate_k,
        )
        for question in questions
    ]

    elapsed_ms = (time.perf_counter() - start) * 1000

    return results, elapsed_ms


def run_optimized(
    corpus: list[dict[str, Any]],
    questions: list[str],
    candidate_k: int,
) -> tuple[list[list[dict[str, Any]]], float, float, float]:
    """ERA-61 behavior: build once and reuse the index."""

    total_start = time.perf_counter()

    index = _build_bm25_index(corpus)

    build_end = time.perf_counter()

    if index is None:
        raise RuntimeError("Synthetic corpus produced an empty BM25 index.")

    results = [
        _search_bm25_index(
            index=index,
            query=question,
            candidate_k=candidate_k,
        )
        for question in questions
    ]

    search_end = time.perf_counter()

    build_ms = (build_end - total_start) * 1000
    search_ms = (search_end - build_end) * 1000
    total_ms = (search_end - total_start) * 1000

    return results, build_ms, search_ms, total_ms


def assert_same_results(
    baseline: list[list[dict[str, Any]]],
    optimized: list[list[dict[str, Any]]],
) -> None:
    """Ensure index reuse does not change BM25 retrieval results."""

    if len(baseline) != len(optimized):
        raise AssertionError("Number of query result groups differs.")

    for query_index, (old_results, new_results) in enumerate(
        zip(baseline, optimized, strict=True)
    ):
        if len(old_results) != len(new_results):
            raise AssertionError(
                f"Result count differs for query {query_index}."
            )

        for old, new in zip(old_results, new_results, strict=True):
            for key in ("chunk_id", "bm25_rank", "bm25_score"):
                if old[key] != new[key]:
                    raise AssertionError(
                        f"BM25 results differ for query {query_index}: "
                        f"{key}: {old[key]} != {new[key]}"
                    )


def benchmark_configuration(
    corpus: list[dict[str, Any]],
    query_records: list[dict[str, str]],
    repeats: int,
    candidate_k: int,
) -> dict[str, Any]:
    """Benchmark one corpus size and one query count."""

    questions = [record["question"] for record in query_records]
    query_count = len(questions)

    # Warm-up: exclude initial runtime overhead from measurements.
    baseline_warmup, _ = run_baseline(corpus, questions, candidate_k)
    optimized_warmup, _, _, _ = run_optimized(corpus, questions, candidate_k)

    assert_same_results(baseline_warmup, optimized_warmup)

    baseline_times = []
    optimized_build_times = []
    optimized_search_times = []
    optimized_total_times = []

    for _ in range(repeats):
        baseline_results, baseline_ms = run_baseline(
            corpus, questions, candidate_k
        )

        (
            optimized_results,
            build_ms,
            search_ms,
            total_ms,
        ) = run_optimized(corpus, questions, candidate_k)

        assert_same_results(baseline_results, optimized_results)

        baseline_times.append(baseline_ms)
        optimized_build_times.append(build_ms)
        optimized_search_times.append(search_ms)
        optimized_total_times.append(total_ms)

    baseline_median = statistics.median(baseline_times)
    optimized_median = statistics.median(optimized_total_times)

    speedup = (
        baseline_median / optimized_median
        if optimized_median > 0
        else None
    )

    reduction_pct = (
        (1 - optimized_median / baseline_median) * 100
        if baseline_median > 0
        else None
    )

    return {
        "chunk_count": len(corpus),
        "query_count": query_count,
        "candidate_k": candidate_k,
        "repeats": repeats,
        "baseline": {
            "index_build_count": query_count,
            "total_bm25_time_ms_median": round(baseline_median, 3),
        },
        "optimized": {
            "index_build_count": 1,
            "index_build_time_ms_median": round(
                statistics.median(optimized_build_times), 3
            ),
            "search_time_ms_median": round(
                statistics.median(optimized_search_times), 3
            ),
            "total_bm25_time_ms_median": round(optimized_median, 3),
        },
        "speedup": round(speedup, 3) if speedup is not None else None,
        "time_reduction_pct": (
            round(reduction_pct, 2)
            if reduction_pct is not None
            else None
        ),
        "results_identical": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark BM25 index rebuilding vs. reuse."
    )

    parser.add_argument(
        "--sizes",
        nargs="+",
        type=int,
        default=[100, 1000, 5000],
    )
    parser.add_argument(
        "--query-counts",
        nargs="+",
        type=int,
        default=[1, 3, 5, 10, 15],
    )
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=20)

    args = parser.parse_args()

    if args.repeats <= 0 or args.candidate_k <= 0:
        parser.error("repeats and candidate-k must be positive.")

    if any(size <= 0 for size in args.sizes):
        parser.error("All corpus sizes must be positive.")

    query_records = load_queries()

    if any(
        count <= 0 or count > len(query_records)
        for count in args.query_counts
    ):
        parser.error(
            f"query-counts must be between 1 and {len(query_records)}."
        )

    results = []

    for chunk_count in args.sizes:
        print(f"\nGenerating synthetic corpus: {chunk_count} chunks")

        corpus = build_synthetic_corpus(chunk_count, query_records)

        for query_count in args.query_counts:
            print(
                f"Benchmarking {chunk_count} chunks, "
                f"{query_count} queries..."
            )

            result = benchmark_configuration(
                corpus=corpus,
                query_records=query_records[:query_count],
                repeats=args.repeats,
                candidate_k=args.candidate_k,
            )

            results.append(result)

            print(
                f"  Baseline:  "
                f"{result['baseline']['total_bm25_time_ms_median']:.3f} ms"
            )
            print(
                f"  Optimized: "
                f"{result['optimized']['total_bm25_time_ms_median']:.3f} ms"
            )
            print(
                f"  Speedup:   {result['speedup']}x"
            )

    report = {
        "benchmark": "ERA-61 BM25 index reuse",
        "generated_at": datetime.now(UTC).isoformat(),
        "corpus": {
            "type": "synthetic",
            "document_count": 1,
            "description": (
                "One synthetic technical reference document "
                "represented by multiple chunks."
            ),
            "target_chunk_tokens": TARGET_CHUNK_TOKENS,
            "query_source": "eval/datasets/v0/questions.jsonl",
        },
        "methodology": {
            "baseline": "Build BM25 index separately for every query.",
            "optimized": "Build BM25 index once and reuse for all queries.",
            "timing": "Median wall-clock time after one warm-up.",
            "correctness": (
                "Baseline and optimized BM25 rankings and scores "
                "must be identical."
            ),
            "excluded": [
                "PostgreSQL loading",
                "Dense retrieval",
                "Embedding generation",
                "LLM generation",
            ],
        },
        "results": results,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nBenchmark completed. Report saved to: {REPORT_PATH}")


if __name__ == "__main__":
    main()