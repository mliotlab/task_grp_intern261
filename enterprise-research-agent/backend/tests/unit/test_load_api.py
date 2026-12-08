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
    assert not common.summarize(stats, "api")["passed"]
    populate(stats, count=19)
    assert not common.summarize(stats, "api")["passed"]
    populate(stats, count=1)
    assert common.summarize(stats, "api")["passed"]
    assert common.summarize(stats, "api")["not_measured"] == ["ingestion", "research"]


def test_rejects_slow_or_failed_requests(modules):
    common, _, stats = modules
    populate(stats, delay=400)
    assert not common.summarize(stats, "api")["passed"]
    stats.reset_all()
    populate(stats)
    stats.log_error("GET", "GET /v1/auth/me", RuntimeError("failure"))
    assert not common.summarize(stats, "api")["passed"]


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
        {"items": [], "total": 0},
        {"items": [], "total": 0},
    ]
    user.workload()
    assert [call.args[1] for call in user.client.request.call_args_list] == [
        "/v1/auth/me",
        "/v1/collections",
        "/v1/research",
    ]
    response.status_code = 401
    with pytest.raises(importlib.import_module("locust.exception").StopUser):
        common.AuthenticatedUser.request_json(user, "GET", "/v1/auth/me")
    response.failure.assert_called()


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
    )
    common.write_report(env)
    assert env.process_exit_code == 1
    data = json.loads(path.read_text())
    assert data["target"] == "https://example.test:443"
    assert "secret" not in path.read_text()
    assert data["minimum_samples_per_endpoint"] == 20
