from __future__ import annotations

from unittest.mock import Mock
from uuid import uuid4

import pytest

from workers.llm import LLMOutputValidationError, PlanResponse
from workers.llm.errors import (
    LLMAPIError,
    LLMConfigurationError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from workers.llm.mock import MockAdapter
from workers.research import pipeline
from workers.research.pipeline import ResearchState, run_pipeline


def _step(tag: str):
    def fn(state: ResearchState) -> ResearchState:
        state.sub_questions.append(tag)
        return state

    return fn


def test_runner_reports_progress_in_order() -> None:
    events: list[tuple[str, str]] = []
    state = run_pipeline(
        ResearchState(
            question="q",
            collection_id="c",
            owner_id=uuid4(),
        ),
        on_progress=lambda step, status, _ms: events.append((step, status)),
        steps=[("a", _step("a")), ("b", _step("b"))],
    )
    assert state.sub_questions == ["a", "b"]
    assert events == [("a", "running"), ("a", "done"), ("b", "running"), ("b", "done")]


def test_runner_stops_when_cancelled() -> None:
    events: list[tuple[str, str]] = []
    run_pipeline(
        ResearchState(
            question="q",
            collection_id="c",
            owner_id=uuid4(),
        ),
        on_progress=lambda step, status, _ms: events.append((step, status)),
        steps=[("a", _step("a"))],
        is_cancelled=lambda: True,
    )
    assert events == [("a", "cancelled")]


def test_plan_replaces_previous_questions_and_preserves_input(monkeypatch):
    question = "Vai trò PDP và PEP khác nhau thế nào?"
    state = ResearchState(question, uuid4(), uuid4(), sub_questions=["old"])
    response = MockAdapter().generate_plan(question)
    adapter = Mock(generate_plan=Mock(return_value=response))
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    for _ in range(2):
        assert pipeline.plan(state) is state
        assert state.sub_questions == list(response.sub_questions)
        assert state.question == question
    assert isinstance(response.sub_questions, tuple)
    assert state.sub_questions is not response.sub_questions
    adapter.generate_plan.assert_called_with(question)


@pytest.mark.parametrize("question", ["", " \n\t"])
def test_blank_plan_never_creates_adapter(monkeypatch, question):
    factory = Mock(side_effect=AssertionError("No LLM for blank input"))
    monkeypatch.setattr(pipeline, "get_llm_adapter", factory)
    with pytest.raises(ValueError, match="Question"):
        pipeline.plan(ResearchState(question, uuid4(), uuid4()))
    factory.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        LLMTimeoutError("Timeout", retryable=True),
        LLMRateLimitError("RPM", retryable=True),
        LLMRateLimitError("Daily quota", retryable=False),
        LLMAPIError("Empty or blocked"),
        LLMAPIError("Service unavailable", retryable=True),
        LLMConfigurationError("Missing key"),
    ],
)
def test_failed_plan_preserves_state_and_stops_runner(monkeypatch, error):
    state = ResearchState("Question?", uuid4(), uuid4(), sub_questions=["previous"])
    adapter = Mock(generate_plan=Mock(side_effect=error))
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    downstream, events = Mock(), []
    with pytest.raises(type(error)) as caught:
        run_pipeline(
            state,
            lambda *event: events.append(event),
            steps=[("plan", pipeline.plan), ("retrieve", downstream)],
        )
    assert caught.value is error
    assert state.sub_questions == ["previous"]
    assert events == [("plan", "running", None)]
    adapter.generate_plan.assert_called_once()
    downstream.assert_not_called()


def test_invalid_plan_falls_back_without_retry_or_sensitive_log(monkeypatch, caplog):
    question = "  secret question  "
    state = ResearchState(question, uuid4(), uuid4(), sub_questions=["old"])
    adapter = Mock(generate_plan=Mock(side_effect=LLMOutputValidationError("secret output")))
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    events, retrieved = [], []

    def retrieve(current):
        retrieved.extend(current.sub_questions)
        return current

    assert (
        run_pipeline(
            state,
            lambda *e: events.append(e),
            steps=[("plan", pipeline.plan), ("retrieve", retrieve)],
        )
        is state
    )
    adapter.generate_plan.assert_called_once_with(question)
    assert state.sub_questions == retrieved == [question.strip()]
    assert state.question == question
    assert [(name, status) for name, status, _ in events] == [
        ("plan", "running"),
        ("plan", "done"),
        ("retrieve", "running"),
        ("retrieve", "done"),
    ]
    assert "Research planning fallback: reason=invalid_output" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize("boundary", ["before_plan", "after_plan"])
@pytest.mark.parametrize("fallback", [False, True])
def test_planning_cancellation_at_step_boundary(monkeypatch, boundary, fallback):
    state = ResearchState("Question?", uuid4(), uuid4())
    adapter = Mock(
        generate_plan=Mock(return_value=PlanResponse(("A?", "B?", "C?"), "mock", "mock"))
    )
    if fallback:
        adapter.generate_plan.side_effect = LLMOutputValidationError("Invalid plan")
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    downstream, events = Mock(), []
    cancelled = Mock(side_effect=[True] if boundary == "before_plan" else [False, True])
    result = run_pipeline(
        state,
        lambda *event: events.append(event),
        steps=[("plan", pipeline.plan), ("retrieve", downstream)],
        is_cancelled=cancelled,
    )
    assert result is state
    downstream.assert_not_called()
    if boundary == "before_plan":
        adapter.generate_plan.assert_not_called()
        assert events == [("plan", "cancelled", None)]
    else:
        adapter.generate_plan.assert_called_once()
        assert [(name, status) for name, status, _ in events] == [
            ("plan", "running"),
            ("plan", "done"),
            ("retrieve", "cancelled"),
        ]
        assert events[1][2] >= 0
        assert result.report_markdown == "" and result.citations == []
