import pytest
from pydantic import ValidationError

from eval.contracts_v1 import EvalCaseV1, TurnExpectation, load_v1


def case_data():
    return dict(
        id="case-1",
        category="session",
        turns=["Help"],
        expected_answer="Ask for details",
        expected_doc_ids=[],
        expected_tool=None,
        expected_tool_args=None,
        must_handoff=False,
        expected_by_turn=[{}],
    )


def test_turn_contract_rejects_ambiguous_or_incomplete_labels():
    assert EvalCaseV1(**case_data()).expected_by_turn[0].ticket == "forbidden"
    for change in (
        {"turns": ["Help", "Then?"]},
        {"expected_tool": "create_ticket"},
        {"must_handoff": True},
        {"turns": [" "]},
    ):
        with pytest.raises(ValidationError):
            EvalCaseV1(**(case_data() | change))
    with pytest.raises(ValidationError):
        TurnExpectation(handoff=True)
    with pytest.raises(ValidationError):
        TurnExpectation(order="verified", tools=["get_order_status"])
    with pytest.raises(ValidationError):
        TurnExpectation(unknown_check=True)


def test_duplicate_and_empty_datasets_are_rejected(tmp_path):
    data = tmp_path / "cases.jsonl"
    data.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        load_v1(data)
    row = EvalCaseV1(**case_data()).model_dump_json()
    data.write_text(row + "\n" + row, encoding="utf-8")
    with pytest.raises(ValueError):
        load_v1(data)
