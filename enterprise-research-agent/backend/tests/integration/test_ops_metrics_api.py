# ruff: noqa: S105, S106 - fake credentials in tests
from __future__ import annotations

import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    Collection,
    Document,
    DocumentStatus,
    JobStatus,
    ResearchJob,
    User,
)

pytestmark = pytest.mark.integration

OPS_TOKEN = "test-ops-token"
OPS_URL = "/v1/ops/metrics"


@pytest.fixture(autouse=True)
def configure_ops_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use an isolated ops token for each test."""
    monkeypatch.setenv("OPS_API_TOKEN", OPS_TOKEN)
    get_settings.cache_clear()

    yield

    get_settings.cache_clear()


def _seed_metrics_data(engine) -> None:  # type: ignore[no-untyped-def]
    """Create research jobs and documents with known statuses and step durations."""
    with Session(engine) as db:
        owner = User(
            email="ops-metrics@example.test",
            password_hash="test-password-hash",
        )
        db.add(owner)
        db.flush()

        collection = Collection(
            owner_id=owner.id,
            name="Ops metrics test collection",
        )
        db.add(collection)
        db.flush()

        research_data = [
            (JobStatus.QUEUED, []),
            (JobStatus.QUEUED, []),
            (JobStatus.RUNNING, []),
            (
                JobStatus.SUCCEEDED,
                [
                    {"name": "plan", "status": "done", "duration_ms": 100},
                    {"name": "retrieve", "status": "done", "duration_ms": 200},
                ],
            ),
            (
                JobStatus.SUCCEEDED,
                [
                    {"name": "plan", "status": "done", "duration_ms": 300},
                    {"name": "retrieve", "status": "done", "duration_ms": 400},
                ],
            ),
            (
                JobStatus.FAILED,
                [{"name": "plan", "status": "failed"}],
            ),
            (JobStatus.CANCELLED, []),
        ]

        for index, (job_status, steps) in enumerate(research_data):
            db.add(
                ResearchJob(
                    owner_id=owner.id,
                    collection_id=collection.id,
                    question=f"Test research question {index}",
                    status=job_status,
                    steps=steps,
                )
            )

        ingestion_data = [
            (DocumentStatus.QUEUED, []),
            (DocumentStatus.PROCESSING, []),
            (
                DocumentStatus.READY,
                [
                    {"name": "parse", "status": "completed", "duration_ms": 1000},
                    {"name": "chunk", "status": "completed", "duration_ms": 500},
                    {"name": "embed", "status": "completed", "duration_ms": 3000},
                    {"name": "persist", "status": "completed", "duration_ms": 100},
                ],
            ),
            (
                DocumentStatus.READY,
                [
                    {"name": "parse", "status": "completed", "duration_ms": 2000},
                    {"name": "chunk", "status": "completed", "duration_ms": 700},
                    {"name": "embed", "status": "completed", "duration_ms": 5000},
                    {"name": "persist", "status": "completed", "duration_ms": 200},
                ],
            ),
            (
                DocumentStatus.FAILED,
                [
                    {"name": "parse", "status": "completed", "duration_ms": 3000},
                    {"name": "chunk", "status": "completed", "duration_ms": 400},
                    {"name": "embed", "status": "failed", "duration_ms": 900},
                ],
            ),
        ]

        for index, (document_status, steps) in enumerate(ingestion_data):
            db.add(
                Document(
                    owner_id=owner.id,
                    collection_id=collection.id,
                    filename=f"ops-test-{index}.pdf",
                    content_type="application/pdf",
                    size_bytes=100,
                    sha256=hashlib.sha256(f"ops-test-{uuid.uuid4()}".encode()).hexdigest(),
                    storage_path=f"uploads/ops-test-{index}.pdf",
                    status=document_status,
                    steps=steps,
                )
            )

        db.commit()


def test_ops_metrics_requires_token(db_client: TestClient) -> None:
    """Missing and invalid ops tokens must be rejected."""
    for headers in (
        {},
        {"X-Ops-Token": "wrong-token"},
    ):
        response = db_client.get(OPS_URL, headers=headers)

        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"


def test_ops_metrics_returns_503_when_token_is_not_configured(
    db_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The endpoint must not become public when the ops token is missing."""
    monkeypatch.setenv("OPS_API_TOKEN", "")
    get_settings.cache_clear()

    response = db_client.get(
        OPS_URL,
        headers={"X-Ops-Token": OPS_TOKEN},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"

    get_settings.cache_clear()


def test_ops_metrics_returns_aggregated_metrics(
    db_client: TestClient,
    migrated_engine,
) -> None:  # type: ignore[no-untyped-def]
    """Aggregate status counts, step durations and error rates."""
    _seed_metrics_data(migrated_engine)

    response = db_client.get(
        OPS_URL,
        headers={"X-Ops-Token": OPS_TOKEN},
    )

    assert response.status_code == 200

    body = response.json()

    research = body["research_jobs"]

    assert research["jobs_by_status"] == {
        "queued": 2,
        "running": 1,
        "succeeded": 2,
        "failed": 1,
        "cancelled": 1,
    }

    assert research["error_rate"] == {
        "failed": 1,
        "terminal_jobs": 4,
        "percentage": 25.0,
    }

    assert research["step_durations"]["plan"] == {
        "count": 2,
        "avg_ms": 200.0,
        "p95_ms": 300.0,
    }

    assert research["step_durations"]["retrieve"] == {
        "count": 2,
        "avg_ms": 300.0,
        "p95_ms": 400.0,
    }

    ingestion = body["ingestion_jobs"]

    assert ingestion["jobs_by_status"] == {
        "queued": 1,
        "processing": 1,
        "ready": 2,
        "failed": 1,
    }

    assert "cancelled" not in ingestion["jobs_by_status"]

    assert ingestion["error_rate"] == {
        "failed": 1,
        "terminal_jobs": 3,
        "percentage": 33.33,
    }

    assert ingestion["step_durations"]["parse"] == {
        "count": 3,
        "avg_ms": 2000.0,
        "p95_ms": 3000.0,
    }

    assert ingestion["step_durations"]["chunk"] == {
        "count": 3,
        "avg_ms": 533.33,
        "p95_ms": 700.0,
    }

    assert ingestion["step_durations"]["embed"] == {
        "count": 3,
        "avg_ms": 2966.67,
        "p95_ms": 5000.0,
    }

    assert ingestion["step_durations"]["persist"] == {
        "count": 2,
        "avg_ms": 150.0,
        "p95_ms": 200.0,
    }


def test_ops_metrics_returns_zero_values_when_database_is_empty(
    db_client: TestClient,
) -> None:
    """Empty tables must produce zero counts and zero error rates."""
    response = db_client.get(
        OPS_URL,
        headers={"X-Ops-Token": OPS_TOKEN},
    )

    assert response.status_code == 200

    body = response.json()

    assert body["research_jobs"]["jobs_by_status"] == {
        "queued": 0,
        "running": 0,
        "succeeded": 0,
        "failed": 0,
        "cancelled": 0,
    }

    assert body["research_jobs"]["step_durations"] == {}
    assert body["research_jobs"]["error_rate"] == {
        "failed": 0,
        "terminal_jobs": 0,
        "percentage": 0.0,
    }

    assert body["ingestion_jobs"]["jobs_by_status"] == {
        "queued": 0,
        "processing": 0,
        "ready": 0,
        "failed": 0,
    }

    assert body["ingestion_jobs"]["step_durations"] == {}
    assert body["ingestion_jobs"]["error_rate"] == {
        "failed": 0,
        "terminal_jobs": 0,
        "percentage": 0.0,
    }


def test_ops_metrics_openapi_contract(db_client: TestClient) -> None:
    """OpenAPI must expose the endpoint, response schema and token authentication."""
    response = db_client.get("/openapi.json")

    assert response.status_code == 200

    openapi = response.json()
    operation = openapi["paths"]["/v1/ops/metrics"]["get"]

    response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]

    assert response_schema["$ref"].endswith("/OpsMetricsOut")

    security = operation["security"]
    assert security

    scheme_name = next(iter(security[0]))
    scheme = openapi["components"]["securitySchemes"][scheme_name]

    assert scheme["type"] == "apiKey"
    assert scheme["in"] == "header"
    assert scheme["name"] == "X-Ops-Token"
