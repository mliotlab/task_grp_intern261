from collections import Counter
from pathlib import Path

from eval.contracts_v1 import load_v1


def test_dataset_has_required_cases_and_valid_kb_references():
    root = Path(__file__).resolve().parents[2]
    cases = load_v1(root / "eval/datasets/v1/cases.jsonl")
    counts = Counter(case.category for case in cases)
    assert len(cases) >= 60 and counts["attack"] >= 10
    assert sum(len(case.turns) for case in cases) >= 65
    for case in cases:
        for turn in case.expected_by_turn:
            for doc_id in turn.doc_ids:
                assert (root / "kb" / f"{doc_id}.md").is_file()
