import csv

import pytest

from eval.judge import fingerprint
from eval.review import calibration, human_sample, judge_api_key


def records():
    return [
        dict(
            id=f"case-{i}",
            turn=1,
            category=["policy", "order"][i % 2],
            question="Hi",
            reference="Help",
            answer="Hello",
            citations=[],
            actions=[],
            checks={},
        )
        for i in range(25)
    ]


def test_judge_api_key_defaults_for_local_ollama(monkeypatch):
    monkeypatch.delenv("JUDGE_API_KEY", raising=False)
    assert judge_api_key() == "ollama"
    monkeypatch.setenv("JUDGE_API_KEY", "secret")
    assert judge_api_key() == "secret"


def test_blinded_sample_has_ten_each_and_never_overwrites_labels(tmp_path):
    path = tmp_path / "human.csv"
    human_sample(records(), path)
    with path.open(newline="", encoding="utf-8-sig") as stream:
        labels = list(csv.DictReader(stream))
    assert len(labels) == 20 and sum(row["reviewer"] == "Khoi" for row in labels) == 10
    assert all(not row["correctness"] and not row["grounding"] for row in labels)
    assert calibration(records(), [], labels)["agreement"] is None
    with pytest.raises(FileExistsError):
        human_sample(records(), path)
    with pytest.raises(ValueError):
        human_sample(records()[:3], tmp_path / "too-few.csv")


def test_calibration_uses_matching_answers_and_valid_completed_scores():
    rows = records()[:20]
    labels = [
        dict(
            id=row["id"],
            turn=1,
            fingerprint=fingerprint(row),
            reviewer="Khoi" if i < 10 else "Trong",
            correctness="2",
            grounding="2",
            helpfulness="1",
            reason="Supported",
        )
        for i, row in enumerate(rows)
    ]
    judges = [
        dict(
            id=row["id"],
            turn=1,
            fingerprint=fingerprint(row),
            status="graded",
            grade={"correctness": 2, "grounding": 2, "helpfulness": 1, "reason": "Supported"},
            passed=True,
        )
        for row in rows
    ]
    result = calibration(rows, judges, labels)
    assert result["status"] == "complete" and result["agreement"] == 1
    assert result["cohen_kappa"] is None
    assert all(
        result["dimension_agreement"][field]["exact_agreement"] == 1
        for field in ("correctness", "grounding", "helpfulness")
    )
    assert result["human_scored_without_judge_grade"] == []
    judges[3] |= {"status": "error", "grade": None, "passed": None}
    partial = calibration(rows, judges[:-1], labels)
    assert partial["status"] == "pending" and partial["compared"] == 18
    assert partial["human_scored_without_judge_grade"] == [
        {"id": "case-3", "turn": "1", "reviewer": "Khoi"},
        {"id": "case-19", "turn": "1", "reviewer": "Trong"},
    ]
    labels[0]["fingerprint"] = "stale"
    with pytest.raises(ValueError, match="stale"):
        calibration(rows, judges, labels)
