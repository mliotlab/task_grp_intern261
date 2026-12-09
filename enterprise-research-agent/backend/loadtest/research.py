"""Research lifecycle workload; requires ERA_LOAD_MODE=research and ERA_LOAD_PDF."""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime
from pathlib import Path

import gevent
from locust import task
from locust.exception import StopUser

from loadtest.common import SUMMARIZERS, AuthenticatedUser, metric_rows


def summarize_research(stats, minimum: int = 20) -> dict:
    rows = metric_rows(stats)
    api = [
        r
        for r in rows
        if r["type"] in {"GET", "POST"} and not r["name"].startswith(("setup/", "cleanup/"))
    ]
    totals = [r for r in rows if r["type"] == "JOB" and r["name"] == "research total"]
    return {
        "mode": "research",
        "minimum_samples_per_endpoint": minimum,
        "metrics": rows,
        "passed": len(api) == 2
        and bool(totals)
        and all(
            r["count"] >= minimum and r["p95_ms"] is not None and r["p95_ms"] <= limit
            for group, limit in ((api, 300), (totals, 180_000))
            for r in group
        )
        and not any(r["failures"] for r in rows),
        "not_measured": ["ingestion"],
    }


SUMMARIZERS["research"] = summarize_research


def job_timings(job: dict) -> dict[str, float]:
    """Use ERA-81 fields, never updated_at or a sum of pipeline step durations."""
    if (
        job.get("status") != "succeeded"
        or not job.get("report_markdown")
        or not job.get("citations")
    ):
        raise ValueError("Research did not produce a successful report")
    steps = {step["name"]: step["status"] for step in job.get("steps", [])}
    if any(
        steps.get(name) != "done"
        for name in ("plan", "retrieve", "extract", "write", "verify_citations")
    ):
        raise ValueError("A no-evidence/partial pipeline is not a representative research sample")
    created, started, finished = [
        datetime.fromisoformat(job[key].replace("Z", "+00:00"))
        for key in ("created_at", "started_at", "finished_at")
    ]
    processing = job["processing_ms"]
    if not created.tzinfo or not started.tzinfo or not finished.tzinfo:
        raise ValueError("Job timestamps must include a timezone")
    if not created <= started <= finished or processing < 0:
        raise ValueError("Invalid job timing order")
    return {
        "research total": (finished - created).total_seconds() * 1000,
        "research first queue wait": (started - created).total_seconds() * 1000,
        "research recorded processing": processing,
    }


class ResearchLoad(AuthenticatedUser):
    def on_start(self):
        self.collection_id = None
        super().on_start()
        start = time.monotonic()
        try:
            self.prepare_documents()
        except Exception as error:
            self.record("SETUP", "prepare dataset", (time.monotonic() - start) * 1000, error)
            raise StopUser() from None

    def prepare_documents(self):
        path = Path(os.environ["ERA_LOAD_PDF"])
        if not path.is_file() or path.stat().st_size > 20 * 1024 * 1024:
            raise ValueError("ERA_LOAD_PDF must be a PDF no larger than 20 MB")
        collection = self.request_json(
            "POST",
            "/v1/collections",
            201,
            "setup/collection",
            json={"name": f"Load {uuid.uuid4()}"},
        )
        self.collection_id = collection["id"]
        with path.open("rb") as stream:
            doc = self.request_json(
                "POST",
                f"/v1/collections/{self.collection_id}/documents",
                202,
                "setup/upload",
                files={"file": (path.name, stream, "application/pdf")},
            )
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            doc = self.request_json("GET", f"/v1/documents/{doc['id']}", name="setup/ingestion")
            if doc["status"] == "ready":
                return
            if doc["status"] == "failed":
                raise ValueError("Fixture ingestion failed")
            gevent.sleep(0.5)
        raise TimeoutError("Fixture ingestion timed out")

    @task
    def workload(self):
        start = time.monotonic()
        try:
            accepted = self.request_json(
                "POST",
                "/v1/research",
                202,
                json={
                    "collection_id": self.collection_id,
                    "question": "What controls protect privileged accounts?",
                },
            )
            deadline = start + 210
            while time.monotonic() < deadline:
                job = self.request_json(
                    "GET", f"/v1/research/{accepted['job_id']}", name="GET /v1/research/{job_id}"
                )
                if job["status"] in {"succeeded", "failed", "cancelled"}:
                    metrics = job_timings(job)
                    for name, duration in metrics.items():
                        self.record("JOB", name, duration)
                    return
                gevent.sleep(0.5)
            raise TimeoutError("Research job timed out")
        except Exception as error:
            self.record("JOB", "research total", (time.monotonic() - start) * 1000, error)
            raise StopUser() from None

    def on_stop(self):
        if self.collection_id:
            self.client.delete(f"/v1/collections/{self.collection_id}", name="cleanup/collection")
