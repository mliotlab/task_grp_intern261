"""Unit tests for ERA-66A-2: runner orchestration, resume, quota stop, timings and CLI."""

from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from eval.api_client import FakeResearchAPI, SubmissionUnknownError
from eval.run_eval import main
from eval.runner import is_daily_quota_error, run_research, server_timings
from eval.schemas import HarnessError, Options, Question, Result, Snapshot
from eval.storage import read_json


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


def test_cli_mock_offline_and_validation(tmp_path, monkeypatch, capsys):
    dataset = tmp_path / "questions.jsonl"
    dataset.write_text("\n".join(q.model_dump_json() for q in qs()), encoding="utf-8")
    monkeypatch.setattr(httpx, "Client", Mock(side_effect=AssertionError("Offline means no HTTP")))
    out = tmp_path / "run"
    base = ["--dataset", str(dataset), "--out", str(out), "--mode", "mock", "--model-version", "m1"]
    assert main(base) == 0 and main([*base, "--resume"]) == 0
    assert "MOCK MODE" in capsys.readouterr().out
    assert read_json(out / "manifest.json")["metadata"]["model_version"] == "m1"
    for bad in [["--limit", "0"], ["--resume"], ["--mode", "live"]]:
        assert main(["--dataset", str(dataset), *bad]) == 2
