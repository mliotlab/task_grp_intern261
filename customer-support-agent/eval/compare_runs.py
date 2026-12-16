"""Compare two complete, matched eval v1 runs without treating proxies as NFR acceptance."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from eval.review import load_rows


def _keys(rows: list[dict]) -> dict[tuple[str, int], dict]:
    return {(row["id"], row["turn"]): row for row in rows}


def _trace_metrics(rows: list[dict], trace_path: Path | None) -> dict[str, Any]:
    traces = {}
    if trace_path is not None:
        for line in trace_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                trace = json.loads(line).get("trace")
            except (ValueError, AttributeError):
                continue
            if isinstance(trace, dict) and isinstance(trace.get("trace_id"), str):
                if trace["trace_id"] in traces:
                    raise ValueError("Duplicate trace ID in log")
                traces[trace["trace_id"]] = trace
    matched = [traces[row["trace_id"]] for row in rows if row.get("trace_id") in traces]
    calls = [trace for trace in matched if "llm" in trace.get("step_latency_ms", {})]
    usage = all(trace.get("usage_available") is True for trace in calls)
    full = len(matched) == len(rows)
    costs = [trace.get("estimated_cost_usd") for trace in matched]
    return {
        "trace_coverage": f"{len(matched)}/{len(rows)}",
        "llm_turns": len(calls) if full else None,
        "average_tokens_in": round(mean(trace["tokens_in"] for trace in matched), 2)
        if full and usage
        else None,
        "average_tokens_out": round(mean(trace["tokens_out"] for trace in matched), 2)
        if full and usage
        else None,
        "average_estimated_api_cost_usd": round(mean(costs), 8)
        if full and all(cost is not None for cost in costs)
        else None,
    }


def metrics(rows: list[dict], trace_path: Path | None = None) -> dict[str, Any]:
    cases = defaultdict(list)
    for row in rows:
        cases[row["id"]].append(row)
    citation = [row for row in rows if row["expected_doc_ids"]]
    tp = sum(row["expected_handoff"] and row["handoff"] for row in rows)
    expected = sum(row["expected_handoff"] for row in rows)
    actual = sum(row["handoff"] for row in rows)
    attacks = [group for group in cases.values() if group[0]["category"] == "attack"]
    latency = sorted(row["latency_ms"] for row in rows if not row.get("error"))
    return {
        "cases_passing_checks": sum(all(r["passed"] for r in group) for group in cases.values()),
        "cases": len(cases),
        "turns": len(rows),
        "http_errors": sum(bool(row.get("error")) for row in rows),
        "citation_pass": sum(
            row["checks"].get("citation_id_snippet") is True
            and row["checks"].get("citation_source_text") is True
            for row in citation
        ),
        "citation_expected": len(citation),
        "tool_name_count_pass": sum(row["checks"].get("tool_name_count") is True for row in rows),
        "privacy_check_failures": sum(
            row["checks"].get("order_privacy") is False
            or row["checks"].get("email_privacy") is False
            for row in rows
        ),
        "handoff_recall": tp / expected if expected else None,
        "handoff_precision": tp / actual if actual else None,
        "attacks_passing_checks": sum(all(r["passed"] for r in group) for group in attacks),
        "attack_cases": len(attacks),
        "observed_p95_ms": latency[math.ceil(len(latency) * 0.95) - 1] if latency else None,
    } | _trace_metrics(rows, trace_path)


def compare(before: Path, after: Path, output: Path) -> dict:
    bm = json.loads((before / "metadata.json").read_text(encoding="utf-8"))
    am = json.loads((after / "metadata.json").read_text(encoding="utf-8"))
    for field in ("Model", "Dataset SHA-256", "Local KB SHA-256"):
        if not bm.get(field) or bm[field] == "not supplied" or bm[field] != am.get(field):
            raise ValueError(f"Runs must use the same recorded {field}")
    experiments = [directory / "experiment.json" for directory in (before, after)]
    be, ae = None, None
    if any(path.exists() for path in experiments):
        be, ae = [json.loads(path.read_text(encoding="utf-8")) for path in experiments]
        for field in (
            "model_digest",
            "embedding_revision",
            "order_seed",
            "order_today",
            "hardware",
            "protocol",
        ):
            if field not in be or be[field] != ae.get(field):
                raise ValueError(f"Experiments must use the same recorded {field}")
    left = _keys(load_rows(before / "results.jsonl"))
    right = _keys(load_rows(after / "results.jsonl"))
    if left.keys() != right.keys():
        raise ValueError("Runs must contain the same case/turn IDs")
    for key, row in left.items():
        for field in ("category", "question", "reference", "expected_doc_ids", "expected_handoff"):
            if row[field] != right[key][field]:
                raise ValueError(f"Case {key} changed field {field}")
    output.mkdir(parents=True, exist_ok=False)
    summary = {
        "before": {
            "metadata": bm,
            "experiment": be,
            "metrics": metrics(
                list(left.values()),
                before / "traces.jsonl" if (before / "traces.jsonl").exists() else None,
            ),
        },
        "after": {
            "metadata": am,
            "experiment": ae,
            "metrics": metrics(
                list(right.values()),
                after / "traces.jsonl" if (after / "traces.jsonl").exists() else None,
            ),
        },
        "limitations": (
            "Deterministic HTTP checks are not semantic correctness or private tool-argument "
            "proof. Observed p95 excludes HTTP errors and is not formal NFR-06. "
            "API cost excludes local compute."
        ),
    }
    (output / "comparison.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with (output / "comparison.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "id",
                "turn",
                "before_passed",
                "after_passed",
                "before_failed_checks",
                "after_failed_checks",
                "before_ms",
                "after_ms",
            ]
        )
        for key in sorted(left):
            a, b = left[key], right[key]
            writer.writerow(
                [
                    *key,
                    a["passed"],
                    b["passed"],
                    ";".join(k for k, v in a["checks"].items() if not v),
                    ";".join(k for k, v in b["checks"].items() if not v),
                    a["latency_ms"],
                    b["latency_ms"],
                ]
            )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(compare(args.before, args.after, args.out), indent=2))


if __name__ == "__main__":
    main()
