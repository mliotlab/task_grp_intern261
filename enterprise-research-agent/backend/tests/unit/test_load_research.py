import importlib
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def module(monkeypatch):
    monkeypatch.setenv("LOCUST_SKIP_MONKEY_PATCH", "1")
    return importlib.import_module("loadtest.research")


def successful_job():
    return {
        "status": "succeeded",
        "report_markdown": "Report [1]",
        "processing_ms": 3000,
        "created_at": "2026-12-08T00:00:00Z",
        "started_at": "2026-12-08T00:00:01Z",
        "finished_at": "2026-12-08T00:00:05Z",
        "updated_at": "2099-01-01T00:00:00Z",
        "citations": [{"marker": "[1]"}],
        "steps": [
            {"name": name, "status": "done"}
            for name in ("plan", "retrieve", "extract", "write", "verify_citations")
        ],
    }


def test_uses_authoritative_times_not_updated_at(module):
    assert module.job_timings(successful_job()) == {
        "research total": 5000,
        "research first queue wait": 1000,
        "research recorded processing": 3000,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"status": "failed"},
        {"processing_ms": -1},
        {"finished_at": "2025-01-01T00:00:00Z"},
        {"report_markdown": ""},
        {"citations": []},
        {"steps": []},
    ],
)
def test_rejects_failed_or_invalid_results(module, change):
    with pytest.raises(ValueError):
        module.job_timings(successful_job() | change)


def test_lifecycle_records_real_job_metrics_and_failure(module, monkeypatch):
    env = importlib.import_module("locust.env").Environment(host="http://localhost")
    monkeypatch.setattr(module.ResearchLoad, "host", env.host)
    user = module.ResearchLoad(env)
    user.collection_id = "owned"
    user.request_json = MagicMock(side_effect=[{"job_id": "job"}, successful_job()])
    user.record = MagicMock()
    user.workload()
    assert user.request_json.call_args_list[0].kwargs["json"]["collection_id"] == "owned"
    assert user.record.call_args_list[0].args == ("JOB", "research total", 5000)
    user.request_json.side_effect = [{"job_id": "job"}, successful_job() | {"status": "failed"}]
    with pytest.raises(importlib.import_module("locust.exception").StopUser):
        user.workload()
    assert user.record.call_args.args[0:2] == ("JOB", "research total")
    assert user.record.call_args.args[3] is not None


def test_research_gate_requires_successful_job_samples(module):
    stats = importlib.import_module("locust.stats").RequestStats()
    for _ in range(20):
        stats.log_request("POST", "POST /v1/research", 50, 1)
        stats.log_request("GET", "GET /v1/research/{job_id}", 50, 1)
    assert not module.summarize_research(stats)["passed"]
    for _ in range(20):
        stats.log_request("JOB", "research total", 181_000, 1)
    assert not module.summarize_research(stats)["passed"]
    stats.reset_all()
    for _ in range(20):
        stats.log_request("POST", "POST /v1/research", 50, 1)
        stats.log_request("GET", "GET /v1/research/{job_id}", 50, 1)
        stats.log_request("JOB", "research total", 5000, 1)
    assert module.summarize_research(stats)["passed"]
