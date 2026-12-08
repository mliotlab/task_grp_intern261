"""Shared authenticated Locust user and strict, sample-aware NFR-03 reporting."""

from __future__ import annotations

import json
import os
import platform
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from locust import HttpUser, between, events
from locust.exception import StopUser


def summarize(stats, mode: str, minimum: int = 20) -> dict:
    rows = [
        {
            "type": entry.method,
            "name": entry.name,
            "count": entry.num_requests,
            "failures": entry.num_failures,
            "p95_ms": entry.get_response_time_percentile(0.95),
        }
        for entry in stats.entries.values()
    ]
    api = [
        r
        for r in rows
        if r["type"] in {"GET", "POST"} and not r["name"].startswith(("setup/", "cleanup/"))
    ]
    jobs = [r for r in rows if r["type"] == "JOB" and r["name"] == "research total"]
    expected = 3 if mode == "api" else 2
    api_ok = len(api) == expected and all(
        r["count"] >= minimum and r["p95_ms"] is not None and r["p95_ms"] <= 300 for r in api
    )
    jobs_ok = mode == "api" or (
        bool(jobs)
        and all(
            r["count"] >= minimum and r["p95_ms"] is not None and r["p95_ms"] <= 180_000
            for r in jobs
        )
    )
    return {
        "mode": mode,
        "minimum_samples_per_endpoint": minimum,
        "metrics": rows,
        "passed": mode in {"api", "research"}
        and api_ok
        and jobs_ok
        and not any(r["failures"] for r in rows),
        "not_measured": ["ingestion"] + (["research"] if mode == "api" else []),
    }


class AuthenticatedUser(HttpUser):
    abstract = True
    wait_time = between(0.1, 0.5)

    def request_json(self, method, path, expected=200, name=None, **kwargs):
        with self.client.request(
            method, path, name=name or f"{method} {path}", catch_response=True, timeout=15, **kwargs
        ) as response:
            if response.status_code != expected:
                response.failure(f"Expected HTTP {expected}, got {response.status_code}")
                raise StopUser()
            try:
                return response.json()
            except ValueError:
                response.failure("Invalid JSON response")
                raise StopUser() from None

    def record(self, kind, name, duration, error=None):
        self.environment.events.request.fire(
            request_type=kind, name=name, response_time=duration, response_length=0, exception=error
        )

    def on_start(self):
        credentials = {
            "email": f"era-load-{uuid.uuid4()}@example.com",
            "password": uuid.uuid4().hex,
        }
        try:
            self.request_json("POST", "/v1/auth/register", 201, "setup/register", json=credentials)
            token = self.request_json(
                "POST", "/v1/auth/login", name="setup/login", json=credentials
            )
            self.client.headers["Authorization"] = f"Bearer {token['access_token']}"
        except Exception as error:
            self.record("SETUP", "authenticate user", 0, error)
            raise StopUser() from None


@events.quitting.add_listener
def write_report(environment, **kwargs):
    mode = os.getenv("ERA_LOAD_MODE", "api")
    report = summarize(
        environment.stats, mode, max(20, int(os.getenv("ERA_LOAD_MIN_SAMPLES", "20")))
    )
    target = urlsplit(environment.host or "")
    port = target.port or (443 if target.scheme == "https" else 80)
    report.update(
        {
            "recorded_at": datetime.now(UTC).isoformat(),
            "target": f"{target.scheme}://{target.hostname}:{port}",
            "target_environment": os.getenv("ERA_LOAD_ENVIRONMENT", "unspecified"),
            "target_hardware": os.getenv("ERA_LOAD_HARDWARE", "unspecified"),
            "client_platform": platform.platform(),
            "client_cpus": os.cpu_count(),
            "llm_provider": os.getenv("LLM_PROVIDER", "unspecified"),
            "embedding_provider": os.getenv("EMBEDDING_PROVIDER", "unspecified"),
            "embedding_model": os.getenv("LOCAL_EMBEDDING_MODEL", "unspecified"),
            "llm_model": os.getenv("LLM_MODEL", "unspecified"),
            "users": getattr(environment.parsed_options, "num_users", None),
            "duration_seconds": getattr(environment.parsed_options, "run_time", None),
            "target_commit": os.getenv("ERA_LOAD_TARGET_COMMIT", "unspecified"),
            "tool_commit": os.getenv("GITHUB_SHA", "unspecified"),
        }
    )
    path = Path(os.getenv("ERA_LOAD_REPORT", "loadtest/results/summary.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if not report["passed"]:
        environment.process_exit_code = 1
