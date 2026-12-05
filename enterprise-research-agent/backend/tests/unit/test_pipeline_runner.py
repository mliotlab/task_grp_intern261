from __future__ import annotations

from unittest.mock import Mock
from uuid import uuid4

import pytest

from workers.llm import ExtractedFinding, ExtractResponse, LLMOutputValidationError, PlanResponse
from workers.llm.errors import (
    LLMAPIError,
    LLMConfigurationError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from workers.llm.mock import MockAdapter
from workers.llm.prompts import build_prompt
from workers.research import pipeline
from workers.research.pipeline import Evidence, ResearchState, make_research_state, run_pipeline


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


def _evidence(
    chunk_id: str, filename: str = "nist.pdf", text: str = "PEP enforces access."
) -> Evidence:
    return Evidence("q", chunk_id, str(uuid4()), filename, text, 12, "PEP")


def test_make_research_state_validates_and_leaves_sub_questions_for_plan():
    state = make_research_state("  Vai trò PEP?  ", uuid4(), uuid4())
    assert state.question == "Vai trò PEP?"
    assert state.sub_questions == [] and state.findings == []
    with pytest.raises(ValueError, match="Question"):
        make_research_state("   ", uuid4(), uuid4())


def test_extract_skips_llm_on_empty_evidence_or_blank_question(monkeypatch):
    factory = Mock(side_effect=AssertionError("No LLM call expected"))
    monkeypatch.setattr(pipeline, "get_llm_adapter", factory)
    empty_state = ResearchState(
        "Question?",
        uuid4(),
        uuid4(),
        findings=[ExtractedFinding("stale", "c0")],
    )
    assert pipeline.extract(empty_state) is empty_state
    assert empty_state.findings == []
    with pytest.raises(ValueError, match="Question"):
        pipeline.extract(ResearchState("  ", uuid4(), uuid4(), evidence=[_evidence("c1")]))
    factory.assert_not_called()


def test_extract_deduplicates_sources_and_replaces_findings(monkeypatch):
    c1, c2 = _evidence("c1", text="PDP decides."), _evidence("c2", text="PEP enforces.")
    state = ResearchState(
        "PDP vs PEP?",
        uuid4(),
        uuid4(),
        sub_questions=["PDP?", "PEP?"],
        evidence=[c1, c1, c2],
        findings=[ExtractedFinding("stale", "old")],
    )
    adapter = Mock(wraps=MockAdapter())
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    assert pipeline.extract(state) is state
    adapter.extract_findings.assert_called_once()
    q_arg, ev_arg = adapter.extract_findings.call_args.args
    assert q_arg == "PDP vs PEP?" and [e.chunk_id for e in ev_arg] == ["c1", "c2"]
    assert adapter.extract_findings.call_args.kwargs["sub_questions"] == ["PDP?", "PEP?"]
    assert [f.chunk_id for f in state.findings] == ["c1", "c2"]


@pytest.mark.parametrize(
    "error",
    [
        LLMTimeoutError("Timeout", retryable=True),
        LLMRateLimitError("RPM", retryable=True),
        LLMRateLimitError("Daily quota", retryable=False),
        LLMAPIError("Empty or blocked"),
        LLMConfigurationError("Missing key"),
    ],
)
def test_failed_extract_preserves_state_and_stops_runner(monkeypatch, error):
    prior = [ExtractedFinding("prior claim", "c1")]
    state = ResearchState(
        "Question?", uuid4(), uuid4(), evidence=[_evidence("c1")], findings=list(prior)
    )
    adapter = Mock(extract_findings=Mock(side_effect=error))
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    downstream, events = Mock(), []
    with pytest.raises(type(error)) as caught:
        run_pipeline(
            state,
            lambda *event: events.append(event),
            steps=[("extract", pipeline.extract), ("write", downstream)],
        )
    assert caught.value is error and state.findings == prior
    assert events == [("extract", "running", None)]
    downstream.assert_not_called()


def test_invalid_extraction_falls_back_to_empty_findings_for_writer(monkeypatch, caplog):
    ev = _evidence("c1", text="secret source text")
    state = ResearchState(
        "secret question?",
        uuid4(),
        uuid4(),
        evidence=[ev],
        findings=[ExtractedFinding("stale", "c1")],
    )
    mock = MockAdapter()
    adapter = Mock(
        extract_findings=Mock(side_effect=LLMOutputValidationError("secret bad output")),
        generate_answer=Mock(wraps=mock.generate_answer),
    )
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    events = []
    run_pipeline(
        state,
        lambda *e: events.append(e),
        steps=[("extract", pipeline.extract), ("write", pipeline.write)],
    )
    assert state.findings == []
    assert adapter.generate_answer.call_args.kwargs["findings"] == []
    assert [(n, s) for n, s, _ in events] == [
        ("extract", "running"),
        ("extract", "done"),
        ("write", "running"),
        ("write", "done"),
    ]
    assert "Research extraction fallback: reason=invalid_output" in caplog.text
    assert "secret" not in caplog.text


def test_duplicate_evidence_alignment_across_extract_write_and_verify(monkeypatch):
    chunk_a = _evidence(str(uuid4()), "a.pdf", "General context.")
    chunk_b = _evidence(str(uuid4()), "b.pdf", "PEP enforces decisions.")
    state = ResearchState(
        "What does PEP do?",
        uuid4(),
        uuid4(),
        sub_questions=["What does PEP do?"],
        evidence=[chunk_a, chunk_a, chunk_b],
    )
    finding_b = ExtractedFinding("PEP enforces decisions.", chunk_b.chunk_id)
    captured_prompt = []

    def generate_citing_second(question, evidence, findings=()):
        captured_prompt.append(build_prompt(question, evidence, findings))
        report_md = (
            "## Tóm tắt\n\nPEP thực thi quyết định [2].\n\n"
            "## Các phát hiện\n\nChi tiết [2].\n\n"
            "## Kết luận\n\nTổng kết [2]."
        )
        return Mock(report_markdown=report_md)

    adapter = Mock(
        extract_findings=Mock(return_value=ExtractResponse((finding_b,), "mock", "mock")),
        generate_answer=Mock(side_effect=generate_citing_second),
    )
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    run_pipeline(
        state,
        lambda *_: None,
        steps=[
            ("extract", pipeline.extract),
            ("write", pipeline.write),
            ("verify_citations", pipeline.verify_citations),
        ],
    )
    assert state.findings == [finding_b]
    assert '"marker": "[2]"' in captured_prompt[0]
    assert len(state.citations) == 1
    assert state.citations[0]["marker"] == "[2]"
    assert state.citations[0]["chunk_id"] == chunk_b.chunk_id
    assert state.citations[0]["filename"] == "b.pdf"


@pytest.mark.parametrize("boundary", ["before_extract", "after_extract"])
@pytest.mark.parametrize("fallback", [False, True])
def test_extraction_cancellation_at_step_boundary(monkeypatch, boundary, fallback):
    ev = _evidence("c1")
    state = ResearchState("Question?", uuid4(), uuid4(), sub_questions=["Q1?"], evidence=[ev])
    finding = ExtractedFinding("PEP enforces access.", "c1")
    adapter = Mock(extract_findings=Mock(return_value=ExtractResponse((finding,), "mock", "mock")))
    if fallback:
        adapter.extract_findings.side_effect = LLMOutputValidationError("Invalid findings")
    monkeypatch.setattr(pipeline, "get_llm_adapter", lambda: adapter)
    downstream, events = Mock(), []
    cancelled = Mock(side_effect=[True] if boundary == "before_extract" else [False, True])
    result = run_pipeline(
        state,
        lambda *event: events.append(event),
        steps=[("extract", pipeline.extract), ("write", downstream)],
        is_cancelled=cancelled,
    )
    assert result is state
    downstream.assert_not_called()
    if boundary == "before_extract":
        adapter.extract_findings.assert_not_called()
        assert events == [("extract", "cancelled", None)]
    else:
        adapter.extract_findings.assert_called_once()
        assert [(name, status) for name, status, _ in events] == [
            ("extract", "running"),
            ("extract", "done"),
            ("write", "cancelled"),
        ]
        assert state.findings == ([] if fallback else [finding])
