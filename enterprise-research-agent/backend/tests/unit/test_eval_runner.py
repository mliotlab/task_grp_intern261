"""Unit tests for ERA-66A-2: runner orchestration, resume, quota stop, timings and CLI."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from eval.api_client import FakeResearchAPI, SubmissionUnknownError
from eval.judge import JudgeQuotaError, MockJudge
from eval.latency import METRICS, latency_summary, nearest_rank_p95
from eval.prompts import CANONICAL_NO_EVIDENCE_REPORT
from eval.run_eval import main
from eval.runner import (
    is_daily_quota_error,
    judge_saved_run,
    open_saved_run,
    run_research,
    server_timings,
    summarize,
)
from eval.schemas import (
    HarnessError,
    JudgeAssessment,
    JudgeOutput,
    Options,
    Question,
    Result,
    Snapshot,
)
from eval.storage import RunStore, read_json


def qs(n=2):
    return [
        Question(
            id=f"q{i}",
            question=f"What is policy {i}?",
            key_points=["P"],
            source_documents=["nist.pdf"],
        )
        for i in range(n)
    ]


class Clock:
    value = 0.0

    def __call__(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


class Scenario(FakeResearchAPI):
    def __init__(self, status="succeeded", error=None, report="## Tóm tắt\n\nOK [1]."):
        self.status, self.error, self.report = status, error, report
        self.submits = 0

    def submit(self, *args):
        self.submits += 1
        return super().submit(*args)

    def poll(self, *args):
        upd = {"status": self.status, "error": self.error, "report_markdown": self.report}
        return super().poll(*args).model_copy(update=upd)


def run_case(out, api, *, resume=False, options=None, selected=None):
    clock = Clock()
    opts = options or Options(job_timeout=2, poll_interval=1)
    return run_research(
        selected or qs(),
        api,
        "col",
        out,
        {"mode": "mock"},
        {},
        opts,
        resume,
        clock=clock,
        sleep=clock.sleep,
    )


@pytest.mark.parametrize("status", ["succeeded", "failed"])
def test_capture_and_resume_skips_completed(tmp_path, status):
    api = Scenario(status)
    summary = run_case(tmp_path, api)
    assert summary["research_counts"] == {status: 2} and summary["coverage"] is None
    saved = Result.model_validate(read_json(tmp_path / "results/q0.json"))
    assert saved.snapshot.status == status and saved.client_e2e_ms is not None
    assert saved.judge_status == ("pending" if status == "succeeded" else "skipped_no_report")
    run_case(tmp_path, api, resume=True)
    assert api.submits == 2
    with pytest.raises(HarnessError, match="not empty"):
        run_case(tmp_path, api)


def test_empty_report_and_poll_timeout_resume(tmp_path):
    run_case(tmp_path / "empty", Scenario("succeeded", report="  "))
    saved = Result.model_validate(read_json(tmp_path / "empty/results/q0.json"))
    assert saved.judge_status == "skipped_no_report" and "empty report" in saved.error

    api = Scenario("running")
    assert run_case(tmp_path / "poll", api)["stopped_reason"] == "polling_timeout"
    api.status = "succeeded"
    run_case(tmp_path / "poll", api, resume=True)
    resumed = read_json(tmp_path / "poll/results/q0.json")
    assert api.submits == 2 and resumed["resumed_poll"] and resumed["client_e2e_ms"] is None


def test_ambiguous_submission_never_resubmits(tmp_path):
    api = Scenario()
    api.submit = Mock(side_effect=SubmissionUnknownError("Unknown"))
    assert run_case(tmp_path, api)["stopped_reason"] == "submission_unknown"
    api.submit = Mock(side_effect=AssertionError("Must not resubmit"))
    assert run_case(tmp_path, api, resume=True)["stopped_reason"] == "submission_unknown"
    api.submit.assert_not_called()


def test_max_jobs_and_daily_quota_stop(tmp_path):
    api = Scenario()
    opts = Options(max_jobs=1, job_timeout=2)
    assert run_case(tmp_path / "cap", api, options=opts)["stopped_reason"] == "max_jobs_reached"
    assert run_case(tmp_path / "cap", api, resume=True, options=opts)["research_complete"]
    assert api.submits == 2

    for msg, stops in [
        ("Gemini daily quota exhausted.", True),
        ("Gemini quota requires a longer wait.", False),
    ]:
        assert is_daily_quota_error(msg) is stops
        q_api = Scenario("failed", msg)
        summary = run_case(tmp_path / f"q-{stops}", q_api)
        assert q_api.submits == (1 if stops else 2)
        assert (summary["stopped_reason"] == "generator_daily_quota") is stops


def test_server_timestamps():
    valid = Snapshot(
        job_id=uuid4(),
        question="Question?",
        status="succeeded",
        created_at="2026-12-04T00:00:00Z",
        started_at="2026-12-04T00:00:01+00:00",
        finished_at="2026-12-04T00:00:03Z",
        processing_ms=1500.0,
    )
    assert server_timings(valid) == {
        "server_e2e_ms": 3000.0,
        "queue_wait_ms": 1000.0,
        "server_run_ms": 2000.0,
        "processing_ms": 1500.0,
    }
    invalid = valid.model_copy(update={"started_at": "2026-12-04T00:00:05Z", "processing_ms": None})
    assert server_timings(invalid) == {}


@pytest.mark.parametrize(
    ("samples", "expected"),
    [([], None), ([120.0], 120.0), (list(range(20, 0, -1)), 19.0)],
)
def test_latency_p95_uses_nearest_rank(samples, expected):
    assert nearest_rank_p95(samples) == expected


def test_latency_summary_keeps_separate_counts_and_excludes_failed_jobs(tmp_path):
    questions = qs(6)
    store = RunStore(tmp_path, {"mode": "live"}, {}, resume=False)
    timings = [
        {"client_e2e_ms": 800, "server_e2e_ms": 600, "server_run_ms": 500, "processing_ms": 450},
        {"resumed_poll": True, "server_e2e_ms": 900, "server_run_ms": 900, "queue_wait_ms": 0},
        {"client_e2e_ms": 0, "processing_ms": -1},
        {"research_status": "failed", "client_e2e_ms": 99_000, "server_e2e_ms": 99_000},
        {"research_status": "cancelled", "processing_ms": 99_000},
        {"research_status": "polling_timeout", "client_e2e_ms": 601_000},
    ]
    for question, timing in zip(questions, timings, strict=True):
        result = Result.model_validate(
            {"question": question, "job_id": uuid4(), "research_status": "succeeded"} | timing
        )
        store.save(result)

    summary = summarize(store, questions, stopped=None)
    assert summary["research_counts"] == {
        "succeeded": 3,
        "failed": 1,
        "cancelled": 1,
        "polling_timeout": 1,
    }
    assert summary["latency_ms"] == {
        "client_e2e_ms": {"count": 2, "p95": 800.0},
        "server_e2e_ms": {"count": 2, "p95": 900.0},
        "queue_wait_ms": {"count": 1, "p95": 0.0},
        "server_run_ms": {"count": 2, "p95": 900.0},
        "processing_ms": {"count": 1, "p95": 450.0},
        "excluded_by_status": {"failed": 1, "cancelled": 1, "polling_timeout": 1},
    }
    assert read_json(tmp_path / "summary.json")["latency_ms"] == summary["latency_ms"]


def test_latency_summary_ignores_nonfinite_samples():
    result = Result(question=qs(1)[0], job_id=uuid4(), research_status="succeeded")
    sample = result.model_copy(
        update={"client_e2e_ms": float("nan"), "server_e2e_ms": float("inf"), "queue_wait_ms": -1}
    )
    summary = latency_summary([sample])
    assert all(summary[metric] == {"count": 0, "p95": None} for metric in METRICS)
    assert summary["excluded_by_status"] == {}


def test_cli_mock_offline_and_validation(tmp_path, monkeypatch, capsys):
    dataset = tmp_path / "questions.jsonl"
    dataset.write_text("\n".join(q.model_dump_json() for q in qs()), encoding="utf-8")
    monkeypatch.setattr(httpx, "Client", Mock(side_effect=AssertionError("Offline means no HTTP")))
    out = tmp_path / "run"
    base = ["--dataset", str(dataset), "--out", str(out), "--mode", "mock", "--model-version", "m1"]
    assert main(base) == 0 and main([*base, "--resume"]) == 0
    assert "MOCK MODE" in capsys.readouterr().out
    assert read_json(out / "manifest.json")["metadata"]["model_version"] == "m1"
    latency = read_json(out / "summary.json")["latency_ms"]
    assert latency["client_e2e_ms"]["count"] == 2
    assert latency["server_e2e_ms"] == {"count": 0, "p95": None}
    for bad in [["--limit", "0"], ["--resume"], ["--mode", "live"]]:
        assert main(["--dataset", str(dataset), *bad]) == 2


def test_judge_only_resumes_checkpoint_without_dataset_or_preflight(tmp_path, monkeypatch):
    dataset = tmp_path / "questions.jsonl"
    dataset.write_text("\n".join(q.model_dump_json() for q in qs()), encoding="utf-8")
    out = tmp_path / "run"
    assert main(["--dataset", str(dataset), "--out", str(out), "--skip-judge"]) == 0
    assert "judge_config" not in read_json(out / "manifest.json")
    dataset.unlink()
    monkeypatch.setattr(
        FakeResearchAPI, "preflight", Mock(side_effect=AssertionError("No research API in phase 2"))
    )
    args = ["--judge-only", "--resume", "--out", str(out), "--dataset", str(dataset)]
    assert main([*args, "--max-judges", "1"]) == 2
    summary = read_json(out / "summary.json")
    assert summary["judge_counts"] == {"completed": 1, "deferred": 1}
    assert read_json(out / "results/q1.json")["judge_error"] == "max_judges_reached"
    assert summary["end_to_end_coverage"] is None and summary["unknown_count"] == 1
    first = read_json(out / "results/q0.json")
    assert main(args) == 0
    assert read_json(out / "results/q0.json") == first
    assert read_json(out / "summary.json")["evaluation_complete"]
    assert read_json(out / "summary.json")["nfr02_passed"] is None


def test_judge_only_resume_uses_saved_live_mode_when_mode_omitted(tmp_path, monkeypatch):
    out = tmp_path / "live-run"

    # Simulate an existing live run.
    store = SimpleNamespace(manifest={"identity": {"mode": "live"}})
    questions = qs()

    open_saved = Mock(return_value=(store, questions))
    make_judge = Mock(return_value=MockJudge())
    saved_summary = {
        "research_complete": True,
        "stopped_reason": None,
        "evaluation_complete": True,
        "judge_stopped_reason": None,
    }
    score_saved = Mock(return_value=saved_summary)

    monkeypatch.setattr("eval.run_eval.open_saved_run", open_saved)
    monkeypatch.setattr("eval.run_eval._make_judge", make_judge)
    monkeypatch.setattr("eval.run_eval.judge_saved_run", score_saved)

    # Do not pass --mode.
    args = [
        "--judge-only",
        "--resume",
        "--out",
        str(out),
    ]

    assert main(args) == 0

    open_saved.assert_called_once_with(out)

    # The harness must use the saved run's mode.
    assert make_judge.call_args.args[0] == "live"

    score_saved.assert_called_once_with(
        store,
        questions,
        make_judge.return_value,
        15,
    )


def test_judge_scores_available_reports_after_research_hits_its_cap(tmp_path):
    summary = run_research(
        qs(),
        Scenario(report="## Tóm tắt\n\nP [1]."),
        "col",
        tmp_path,
        {"mode": "mock"},
        {},
        Options(max_jobs=1),
        judge=MockJudge(),
    )
    assert summary["stopped_reason"] == "max_jobs_reached"
    assert summary["scored_count"] == 1 and summary["report_coverage"] == 1.0
    assert summary["verified_report_coverage"] == 1.0
    assert summary["unknown_count"] == 1 and summary["end_to_end_coverage"] is None
    assert summary["verified_end_to_end_coverage"] is None


def test_judge_daily_quota_checkpoints_and_rejects_changed_model(tmp_path):
    run_case(tmp_path, Scenario())
    store, questions = open_saved_run(tmp_path)
    judge = MockJudge()
    judge.score = Mock(side_effect=JudgeQuotaError("judge_daily_quota"))
    summary = judge_saved_run(store, questions, judge, max_judges=10)
    judge.score.assert_called_once()
    assert summary["judge_stopped_reason"] == "judge_daily_quota"
    assert summary["judge_counts"] == {"deferred": 2}
    assert store.load("q0").judge_error == "judge_daily_quota"
    judge.model = "different-model"
    with pytest.raises(HarnessError, match="configuration changed"):
        judge_saved_run(store, questions, judge, max_judges=10)


def test_coverage_distinguishes_abstention_terminal_failure_and_unverified_excerpt(tmp_path):
    run_case(tmp_path, Scenario(), selected=qs(3))
    store, questions = open_saved_run(tmp_path)
    abstention = store.load("q1")
    abstention.snapshot.report_markdown = CANONICAL_NO_EVIDENCE_REPORT.replace("\n", "\r\n")
    abstention.snapshot.citations = []
    store.save(abstention)
    failure = store.load("q2")
    failure.research_status, failure.error = "failed", "Research failed."
    store.save(failure)
    judge = MockJudge()
    judge.score = Mock(
        return_value=JudgeOutput(
            assessments=[
                JudgeAssessment(
                    key_point_index=1,
                    covered=True,
                    report_excerpt="Not in the report",
                    reason="Mock evidence check",
                )
            ]
        )
    )
    summary = judge_saved_run(store, questions, judge, max_judges=2)
    judge.score.assert_called_once()
    assert store.load("q1").judge_status == "rule_scored"
    assert store.load("q2").error == "Research failed."
    assert summary["report_coverage"] == 0.5
    assert summary["end_to_end_coverage"] == pytest.approx(1 / 3)
    assert summary["verified_report_coverage"] == 0.0
    assert summary["verified_end_to_end_coverage"] == 0.0
    assert store.load("q0").judge_result.verified_coverage == 0.0
    assert store.load("q1").judge_result.verified_coverage == 0.0
    assert summary["unverified_excerpt_count"] == 1
    assert summary["automated_coverage_passed"] is None


def test_missing_key_point_is_unknown_and_keeps_research_error_separate(tmp_path):
    run_case(tmp_path, Scenario())
    store, questions = open_saved_run(tmp_path)
    judge = MockJudge()
    judge.score = Mock(
        return_value=JudgeOutput(
            assessments=[
                JudgeAssessment(key_point_index=2, covered=False, report_excerpt="", reason="No")
            ]
        )
    )
    summary = judge_saved_run(store, questions, judge, max_judges=None)
    assert summary["unknown_count"] == 2 and summary["report_coverage"] is None
    saved = store.load("q0")
    assert saved.judge_status == "failed" and "exactly once" in saved.judge_error
    assert saved.error is None
