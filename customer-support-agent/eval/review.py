"""Prepare blinded human labels, run a configured judge, and compare matching results."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from eval.judge import RUBRIC_VERSION, Grade, fingerprint, judge_record
from support_agent.llm.compatible import CompatibleLLM


def judge_api_key() -> str:
    """Return the configured judge key, defaulting to a local Ollama placeholder.

    Ollama does not verify bearer tokens, so a non-empty placeholder keeps local
    runs working with gateways that reject a missing Authorization header.
    """

    return os.getenv("JUDGE_API_KEY") or "ollama"


def load_rows(path: Path) -> list[dict]:
    rows = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    keys = [(row["id"], row["turn"]) for row in rows]
    if not rows or len(set(keys)) != len(keys):
        raise ValueError("Results must be nonempty with unique case/turn pairs")
    return rows


def human_sample(rows: list[dict], output: Path) -> None:
    cases = defaultdict(list)
    for row in sorted(rows, key=lambda item: (item["id"], item["turn"])):
        cases[row["id"]].append(row)
    last = {case_id: case_rows[-1] for case_id, case_rows in cases.items()}
    groups = defaultdict(list)
    for row in last.values():
        if row.get("answer") and not row.get("error"):
            groups[row["category"]].append(row)
    for group in groups.values():
        group.sort(key=lambda row: hashlib.sha256(("42/" + row["id"]).encode()).hexdigest())
    selected = []
    while len(selected) < 20:
        added = 0
        for category in sorted(groups):
            if groups[category] and len(selected) < 20:
                selected.append(groups[category].pop())
                added += 1
        if not added:
            raise ValueError("Need at least 20 distinct cases with returned answers")
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "id",
        "turn",
        "reviewer",
        "fingerprint",
        "conversation_context",
        "question",
        "reference",
        "answer",
        "citations",
        "actions",
        "correctness",
        "grounding",
        "helpfulness",
        "reason",
    ]
    # Exclusive create protects labels already entered by a human.
    with output.open("x", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for index, row in enumerate(selected):
            record = {key: row.get(key, "") for key in fields}
            previous_turns = [item for item in cases[row["id"]] if item["turn"] < row["turn"]]
            record["conversation_context"] = "\n\n".join(
                f"Customer: {item.get('question', '')}\nAssistant: {item.get('answer', '')}"
                for item in previous_turns
            )
            record.update(
                reviewer="Khoi" if index < 10 else "Trong",
                fingerprint=fingerprint(row),
                citations=json.dumps(row.get("citations", []), ensure_ascii=False),
                actions=json.dumps(row.get("actions", []), ensure_ascii=False),
            )
            writer.writerow(record)


def calibration(rows: list[dict], judgments: list[dict], labels: list[dict]) -> dict:
    sources = {(row["id"], str(row["turn"])): fingerprint(row) for row in rows}
    judges = {(row["id"], str(row["turn"])): row for row in judgments}
    compared = []
    dimension_matches = Counter()
    dimension_counts = Counter()
    reviewers = Counter()
    unjudged = []
    seen = set()
    for label in labels:
        key = label["id"], str(label["turn"])
        if key in seen or label["fingerprint"] != sources.get(key):
            raise ValueError("Duplicate or stale human review sample")
        seen.add(key)
        values = [
            label.get(field, "").strip() for field in ("correctness", "grounding", "helpfulness")
        ]
        if not any(values):
            continue
        if not all(values) or label["reviewer"] not in {"Khoi", "Trong"}:
            raise ValueError("Human labels require all three scores and a known reviewer")
        grade = Grade(
            correctness=int(values[0]),
            grounding=int(values[1]),
            helpfulness=int(values[2]),
            reason=label.get("reason") or "Human review",
        )
        judge = judges.get(key)
        if not judge or judge["status"] != "graded":
            unjudged.append({"id": key[0], "turn": key[1], "reviewer": label["reviewer"]})
            continue
        if judge["fingerprint"] != label["fingerprint"]:
            raise ValueError("Judge and human reviewed different results")
        compared.append((grade.passed, judge["passed"]))
        for field in ("correctness", "grounding", "helpfulness"):
            dimension_counts[field] += 1
            dimension_matches[field] += getattr(grade, field) == judge["grade"][field]
        reviewers[label["reviewer"]] += 1
    count = len(compared)
    agreement = sum(human == judge for human, judge in compared) / count if count else None
    kappa = None
    if count:
        human_rate = sum(h for h, _ in compared) / count
        judge_rate = sum(j for _, j in compared) / count
        chance = human_rate * judge_rate + (1 - human_rate) * (1 - judge_rate)
        if chance < 1:
            kappa = (agreement - chance) / (1 - chance)
    return {
        "status": "complete"
        if count == 20 and reviewers == {"Khoi": 10, "Trong": 10}
        else "pending",
        "compared": count,
        "required": 20,
        "reviewers": dict(reviewers),
        # Scored by a human but excluded because the judge has no grade for the same turn.
        "human_scored_without_judge_grade": unjudged,
        "agreement": agreement,
        "cohen_kappa": kappa,
        "dimension_agreement": {
            field: {
                "compared": dimension_counts[field],
                "exact_agreement": (
                    dimension_matches[field] / dimension_counts[field]
                    if dimension_counts[field]
                    else None
                ),
            }
            for field in ("correctness", "grounding", "helpfulness")
        },
        "note": "Human versus judge agreement; does not measure inter-human agreement.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("eval/reports/s3-review"))
    parser.add_argument("--human-csv", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--prepare-human", action="store_true")
    modes.add_argument("--compare-human", action="store_true")
    modes.add_argument("--judge-model")
    parser.add_argument("--judge-base-url")
    parser.add_argument("--judge-timeout", type=float, default=120)
    parser.add_argument(
        "--judge-structured",
        action="store_true",
        help="Request a JSON Schema grade from a compatible judge endpoint.",
    )
    parser.add_argument("--kb-dir", type=Path, default=Path("kb"))
    args = parser.parse_args()
    rows = load_rows(args.results)
    args.out.mkdir(parents=True, exist_ok=True)
    human_csv = args.human_csv or args.out / "human.csv"
    if args.prepare_human:
        human_sample(rows, human_csv)
        print(f"Prepared {human_csv}: 10 samples per reviewer; all scores remain blank.")
        return
    if args.compare_human:
        with human_csv.open(newline="", encoding="utf-8-sig") as stream:
            labels = list(csv.DictReader(stream))
        summary = calibration(rows, load_rows(args.out / "judge.jsonl"), labels)
        (args.out / "calibration.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
    else:
        if not args.judge_base_url:
            parser.error("--judge-base-url is required with --judge-model")
        llm = CompatibleLLM(
            args.judge_model, args.judge_base_url, judge_api_key(), args.judge_timeout
        )
        try:
            judgments = [
                judge_record(llm, row, args.kb_dir, structured=args.judge_structured)
                for row in rows
            ]
        finally:
            llm.client.close()
        (args.out / "judge.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in judgments),
            encoding="utf-8",
        )
        scored = [row for row in judgments if row["status"] == "graded"]
        correctness_2 = sum(row["grade"]["correctness"] == 2 for row in scored)
        correctness_rate = correctness_2 / len(scored) if scored else None
        summary = {
            "judge_model": args.judge_model,
            "rubric_version": RUBRIC_VERSION,
            "structured_output": args.judge_structured,
            "graded": len(scored),
            "skipped": sum(row["status"] == "skipped" for row in judgments),
            "passed": sum(row["passed"] for row in scored),
            "correctness_score_2": correctness_2,
            "correctness_rate": correctness_rate,
            "correctness_target": 0.8,
            "correctness_target_met": correctness_rate is not None and correctness_rate >= 0.8,
            "grounding_score_2": sum(row["grade"]["grounding"] == 2 for row in scored),
            "helpfulness_score_2": sum(row["grade"]["helpfulness"] == 2 for row in scored),
            "errors": sum(row["status"] == "error" for row in judgments),
            "human_calibration": "pending",
        }
        (args.out / "judge_summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary.get("errors", 0) or summary.get("status") == "pending":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
