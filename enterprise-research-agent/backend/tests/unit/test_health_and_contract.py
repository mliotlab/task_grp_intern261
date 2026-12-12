from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_health_is_public(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.headers["X-Request-ID"]


def test_request_id_is_propagated(client: TestClient) -> None:
    resp = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert resp.headers["X-Request-ID"] == "abc123"


@pytest.mark.parametrize("raw", ["a" * 65, "id with spaces", "<script>", "x;drop"])
def test_unsafe_request_id_is_replaced(client: TestClient, raw: str) -> None:
    returned = client.get("/health", headers={"X-Request-ID": raw}).headers["X-Request-ID"]
    assert returned != raw and len(returned) == 32 and returned.isalnum()


def test_openapi_exposes_required_endpoints(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for path in (
        "/v1/auth/register",
        "/v1/auth/login",
        "/v1/collections",
        "/v1/collections/{collection_id}/documents",
        "/v1/research",
        "/v1/research/{job_id}",
    ):
        assert path in paths, path


def test_cors_allows_only_the_configured_origin(client: TestClient) -> None:
    preflight = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    allowed = client.options(
        "/v1/research", headers={"Origin": "http://localhost:5173", **preflight}
    )
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" not in allowed.headers
    other = client.options("/v1/research", headers={"Origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in other.headers
    exposed = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert "x-request-id" in exposed.headers["access-control-expose-headers"].lower()
