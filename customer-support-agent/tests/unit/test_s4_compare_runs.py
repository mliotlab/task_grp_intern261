from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.compare_runs import compare, metrics


def row(**changes) -> dict:
    return {
        "id": "case-1",
        "turn": 1,
        "category": "policy",
        "question": "Question",
        "reference": "Reference",
        "expected_doc_ids": ["shipping"],
        "expected_handoff": False,
        "handoff": False,
        "checks": {"citation_id_snippet": True, "citation_source_text": False},
        "passed": False,
        "latency_ms": 10.0,
    } | changes


def test_citation_requires_id_and_quote_and_missing_trace_is_unknown() -> None:
    result = metrics([row()])
    assert result["citation_pass"] == 0
    assert result["citation_expected"] == 1
    assert result["average_tokens_in"] is None
    assert result["observed_p95_ms"] == 10


def test_compare_requires_same_inputs(tmp_path: Path) -> None:
    before, after = tmp_path / "before", tmp_path / "after"
    base = {"Model": "local/model", "Dataset SHA-256": "same", "Local KB SHA-256": "kb"}
    for folder, data in [(before, row()), (after, row(passed=True))]:
        folder.mkdir()
        (folder / "metadata.json").write_text(json.dumps(base), encoding="utf-8")
        (folder / "results.jsonl").write_text(json.dumps(data) + "\n", encoding="utf-8")
    assert compare(before, after, tmp_path / "ok")["after"]["metrics"]["cases_passing_checks"] == 1
    (after / "metadata.json").write_text(
        json.dumps(base | {"Dataset SHA-256": "changed"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Dataset SHA-256"):
        compare(before, after, tmp_path / "invalid")
