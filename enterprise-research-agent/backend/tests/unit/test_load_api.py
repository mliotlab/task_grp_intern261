import importlib
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.setenv("LOCUST_SKIP_MONKEY_PATCH", "1")
    common = importlib.import_module("loadtest.common")
    api = importlib.import_module("loadtest.api")
    stats = importlib.import_module("locust.stats").RequestStats()
    return common, api, stats


def populate(stats, delay=50, count=20):
    for endpoint in ("/v1/auth/me", "/v1/collections", "/v1/research"):
        for _ in range(count):
            stats.log_request("GET", f"GET {endpoint}", delay, 1)


def test_requires_enough_samples_and_all_endpoints(modules):
    common, _, stats = modules
    assert not common.summarize(stats)["passed"]
    populate(stats, count=19)
    assert not common.summarize(stats)["passed"]
    populate(stats, count=1)
    assert common.summarize(stats)["passed"]
    assert common.summarize(stats)["not_measured"] == ["ingestion", "research"]


def test_rejects_slow_or_failed_requests(modules):
    common, _, stats = modules
    populate(stats, delay=400)
    assert not common.summarize(stats)["passed"]
    stats.reset_all()
    populate(stats)
    stats.log_error("GET", "GET /v1/auth/me", RuntimeError("failure"))
    assert not common.summarize(stats)["passed"]


def test_api_uses_authenticated_owned_read_routes(modules, monkeypatch):
    common, api, _ = modules
    env = importlib.import_module("locust.env").Environment(host="http://localhost")
    monkeypatch.setattr(api.ApiLoad, "host", env.host)
    user = api.ApiLoad(env)
    user.client = MagicMock()
    response = user.client.request.return_value.__enter__.return_value
    response.status_code = 200
    response.json.side_effect = [
        {"id": "owner", "email": "owner@example.com"},
        {"items": [{"id": "owned"}] * 2, "total": 3},
        {"items": [{"job_id": "j1"}] * 20, "total": 50},
    ]
    user.workload()
    assert [call.args[1] for call in user.client.request.call_args_list] == [
        "/v1/auth/me",
        "/v1/collections?limit=2&offset=1",
        "/v1/research?limit=20&offset=20",
    ]
    response.status_code = 401
    with pytest.raises(importlib.import_module("locust.exception").StopUser):
        common.AuthenticatedUser.request_json(user, "GET", "/v1/auth/me")
    response.failure.assert_called()


def test_seeds_nonempty_history_before_measuring_and_records_volume(modules, monkeypatch):
    common, api, _ = modules
    env = importlib.import_module("locust.env").Environment(host="http://localhost")
    monkeypatch.setattr(api.ApiLoad, "host", env.host)
    monkeypatch.setattr(common.AuthenticatedUser, "on_start", lambda _: None)
    user = api.ApiLoad(env)
    user.request_json = MagicMock(
        side_effect=[{"id": str(i)} for i in range(3)]
        + [{}] * 50
        + [{"items": [{"status": "failed"}] * 50, "total": 50}]
    )
    user.on_start()
    assert user.request_json.call_count == 54
    assert [c.kwargs["json"]["collection_id"] for c in user.request_json.call_args_list[3:53]] == [
        str(i % 3) for i in range(50)
    ]
    assert env.era_dataset["research_jobs"] == 50
    assert env.era_dataset["collections"] == 3
    assert env.era_dataset["accounts"] == 1


def test_empty_dataset_cannot_silently_pass(modules, monkeypatch):
    _, api, _ = modules
    env = importlib.import_module("locust.env").Environment(host="http://localhost")
    monkeypatch.setattr(api.ApiLoad, "host", env.host)
    user = api.ApiLoad(env)
    user.request_json = MagicMock(
        side_effect=[{"id": "owner", "email": "e"}, {"items": [], "total": 0}]
    )
    with pytest.raises(importlib.import_module("locust.exception").StopUser):
        user.workload()


def test_report_scrubs_credentials_and_sets_failure_exit(modules, monkeypatch, tmp_path):
    common, _, stats = modules
    path = tmp_path / "result.json"
    monkeypatch.setenv("ERA_LOAD_REPORT", str(path))
    monkeypatch.setenv("ERA_LOAD_MODE", "api")
    env = SimpleNamespace(
        stats=stats,
        host="https://user:secret@example.test?token=secret",
        parsed_options=None,
        process_exit_code=None,
        era_dataset={"accounts": 1, "collections": 3, "research_jobs": 50},
    )
    common.write_report(env)
    assert env.process_exit_code == 1
    data = json.loads(path.read_text())
    assert data["target"] == "https://example.test:443"
    assert "secret" not in path.read_text()
    assert data["minimum_samples_per_endpoint"] == 20
    assert data["dataset"]["research_jobs"] == 50
