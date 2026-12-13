from __future__ import annotations

import ast
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jwt
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

import app.api.v1.documents as documents_router
import app.api.v1.research as research_router
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import Collection, Document, JobStatus, ResearchJob, User

pytestmark = pytest.mark.integration

QUESTION = "NIST SP 800-53 yêu cầu gì về quản lý tài khoản?"
PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("POST", "/v1/auth/register"),
    ("POST", "/v1/auth/login"),
}
PROTECTED_ROUTES = [
    ("GET", "/v1/auth/me"),
    ("GET", "/v1/collections"),
    ("POST", "/v1/collections"),
    ("DELETE", "/v1/collections/{collection_id}"),
    ("POST", "/v1/collections/{collection_id}/documents"),
    ("GET", "/v1/collections/{collection_id}/documents"),
    ("GET", "/v1/documents/{document_id}"),
    ("GET", "/v1/chunks/{chunk_id}"),
    ("POST", "/v1/research"),
    ("GET", "/v1/research"),
    ("GET", "/v1/research/{job_id}"),
    ("POST", "/v1/research/{job_id}/cancel"),
    ("POST", "/v1/research/{job_id}/retry"),
]
OPS_ROUTES = {
    ("GET", "/v1/ops/metrics"),
}
OWN = "test_ownership.py::test_user_cannot_reach_another_users_data"
CROSS_USER_EVIDENCE = {
    (
        "GET",
        "/v1/auth/me",
    ): "test_auth_api.py::test_protected_endpoint_accepts_token_and_rejects_bad_ones",
    ("GET", "/v1/collections"): OWN,
    ("POST", "/v1/collections"): OWN,
    ("DELETE", "/v1/collections/{collection_id}"): (
        "test_collection_delete_api.py::test_other_user_gets_same_404_and_nothing_is_deleted"
    ),
    ("POST", "/v1/collections/{collection_id}/documents"): OWN,
    ("GET", "/v1/collections/{collection_id}/documents"): OWN,
    ("GET", "/v1/documents/{document_id}"): OWN,
    (
        "GET",
        "/v1/chunks/{chunk_id}",
    ): "test_chunks_api.py::test_other_user_gets_same_404_as_missing_chunk",
    ("POST", "/v1/research"): OWN,
    (
        "GET",
        "/v1/research",
    ): "test_research_history_api.py::test_history_only_returns_the_callers_jobs",
    ("GET", "/v1/research/{job_id}"): OWN,
    ("POST", "/v1/research/{job_id}/cancel"): (
        "test_research_cancel_retry_api.py::test_other_users_cannot_cancel_or_retry"
    ),
    ("POST", "/v1/research/{job_id}/retry"): (
        "test_research_cancel_retry_api.py::test_other_users_cannot_cancel_or_retry"
    ),
}


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    try:
        doc.new_page().insert_text((72, 72), text)
        return doc.tobytes()
    finally:
        doc.close()


def _register(client: TestClient, email: str) -> tuple[str, dict[str, str]]:
    creds = {"email": email, "password": uuid.uuid4().hex}
    resp = client.post("/v1/auth/register", json=creds)
    assert resp.status_code == 201, resp.text
    token = client.post("/v1/auth/login", json=creds).json()["access_token"]
    return resp.json()["id"], {"Authorization": f"Bearer {token}"}


def _send(client: TestClient, method: str, path: str, headers: dict[str, str]) -> Any:
    target = path.format(
        collection_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        chunk_id=uuid.uuid4(),
        job_id=uuid.uuid4(),
    )
    kwargs: dict[str, Any] = {"headers": headers}
    if (method, path) == ("POST", "/v1/collections"):
        kwargs["json"] = {"name": "Probe"}
    elif (method, path) == ("POST", "/v1/collections/{collection_id}/documents"):
        kwargs["files"] = {"file": ("probe.pdf", _pdf("probe"), "application/pdf")}
    elif (method, path) == ("POST", "/v1/research"):
        kwargs["json"] = {"question": QUESTION, "collection_id": str(uuid.uuid4())}
    return client.request(method, target, **kwargs)


def _assert_error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, f"{resp.request.method} {resp.request.url}: {resp.text}"
    error = resp.json()["error"]
    assert error["code"] == code
    assert error["request_id"] == resp.headers["X-Request-ID"]
    return error


def _count(engine: Any, model: Any) -> int:
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(model)) or 0


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    settings = SimpleNamespace(
        upload_dir=tmp_path / "uploads", max_upload_mb=get_settings().max_upload_mb
    )
    monkeypatch.setattr(documents_router, "get_settings", lambda: settings)
    enqueued: list[tuple[str, tuple[Any, ...]]] = []

    def fake_enqueue(queue: str, func: Any, *args: Any, **kwargs: Any) -> str:
        enqueued.append((queue, args))
        return str(kwargs.get("job_id"))

    monkeypatch.setattr(documents_router, "enqueue", fake_enqueue)
    monkeypatch.setattr(research_router, "enqueue", fake_enqueue)
    return SimpleNamespace(upload_dir=settings.upload_dir, enqueued=enqueued)


def _uploads(api: SimpleNamespace) -> list[Path]:
    return sorted(api.upload_dir.iterdir()) if api.upload_dir.exists() else []


def test_protected_route_list_matches_openapi() -> None:
    bearer_secured = set()
    api_key_secured = set()
    public = set()

    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            security = operation.get("security", [])
            schemes = {scheme for requirement in security for scheme in requirement}

            route = (method.upper(), path)

            if "HTTPBearer" in schemes:
                bearer_secured.add(route)
            elif "APIKeyHeader" in schemes:
                api_key_secured.add(route)
            else:
                public.add(route)

    assert bearer_secured == set(PROTECTED_ROUTES)
    assert api_key_secured == OPS_ROUTES
    assert public == PUBLIC_ROUTES


def test_every_protected_route_has_a_cross_user_test() -> None:
    assert set(CROSS_USER_EVIDENCE) == set(PROTECTED_ROUTES)
    for node in set(CROSS_USER_EVIDENCE.values()):
        module, name = node.split("::")
        tree = ast.parse((Path(__file__).parent / module).read_text(encoding="utf-8"))
        assert name in {f.name for f in tree.body if isinstance(f, ast.FunctionDef)}, node


@pytest.mark.parametrize(("method", "path"), PROTECTED_ROUTES)
def test_every_protected_route_rejects_unauthenticated_requests(
    db_client: TestClient, migrated_engine: Any, api: SimpleNamespace, method: str, path: str
) -> None:
    settings = get_settings()
    secret = settings.jwt_secret.get_secret_value()
    ghost_id, ghost_headers = _register(db_client, "ghost@example.com")
    valid_token = ghost_headers["Authorization"].removeprefix("Bearer ")
    with Session(migrated_engine) as db:
        db.execute(delete(User).where(User.id == uuid.UUID(ghost_id)))
        db.commit()

    future = datetime.now(UTC) + timedelta(hours=1)
    bad_tokens = {
        "missing": None,
        "wrong scheme": f"Basic {valid_token}",
        "malformed": "Bearer not-a-jwt",
        "wrong signature": "Bearer "
        + jwt.encode({"sub": ghost_id, "exp": future}, secret + "x", settings.jwt_algorithm),
        "alg none": "Bearer " + jwt.encode({"sub": ghost_id, "exp": future}, None, "none"),
        "no expiry": "Bearer " + jwt.encode({"sub": ghost_id}, secret, settings.jwt_algorithm),
        "expired": f"Bearer {create_access_token(ghost_id, expires_minutes=-1)}",
        "subject not a uuid": f"Bearer {create_access_token('not-a-uuid')}",
        "deleted user": f"Bearer {valid_token}",
    }
    for case, authorization in bad_tokens.items():
        headers = {"Authorization": authorization} if authorization else {}
        resp = _send(db_client, method, path, headers)
        error = _assert_error(resp, 401, "unauthorized")
        assert resp.headers["WWW-Authenticate"] == "Bearer", case
        assert error["message"] == "Not authenticated", case

    assert api.enqueued == []
    assert _uploads(api) == []
    for model in (Collection, Document, ResearchJob):
        assert _count(migrated_engine, model) == 0


def test_user_cannot_reach_another_users_data(
    db_client: TestClient, migrated_engine: Any, api: SimpleNamespace
) -> None:
    _, alice = _register(db_client, "alice@example.com")
    _, bob = _register(db_client, "bob@example.com")

    collection = db_client.post("/v1/collections", json={"name": "Alice"}, headers=alice).json()
    document = db_client.post(
        f"/v1/collections/{collection['id']}/documents",
        files={"file": ("alice.pdf", _pdf("Alice private"), "application/pdf")},
        headers=alice,
    ).json()
    job = db_client.post(
        "/v1/research",
        json={"question": QUESTION, "collection_id": collection["id"]},
        headers=alice,
    ).json()
    bob_collection = db_client.post("/v1/collections", json={"name": "Bob"}, headers=bob).json()

    counts = {m: _count(migrated_engine, m) for m in (Collection, Document, ResearchJob)}
    files = _uploads(api)
    enqueued = list(api.enqueued)

    def requests(collection_id: str, document_id: str, job_id: str) -> list[tuple[str, Any]]:
        return [
            (
                "list documents",
                lambda h: db_client.get(f"/v1/collections/{collection_id}/documents", headers=h),
            ),
            (
                "upload document",
                lambda h: db_client.post(
                    f"/v1/collections/{collection_id}/documents",
                    files={"file": ("x.pdf", _pdf("intruder"), "application/pdf")},
                    headers=h,
                ),
            ),
            ("get document", lambda h: db_client.get(f"/v1/documents/{document_id}", headers=h)),
            (
                "submit research",
                lambda h: db_client.post(
                    "/v1/research",
                    json={"question": QUESTION, "collection_id": collection_id},
                    headers=h,
                ),
            ),
            ("get research", lambda h: db_client.get(f"/v1/research/{job_id}", headers=h)),
        ]

    owned = requests(collection["id"], document["id"], job["job_id"])
    missing = requests(str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()))
    for (name, foreign_call), (_, missing_call) in zip(owned, missing, strict=True):
        foreign = _assert_error(foreign_call(bob), 404, "not_found")
        absent = _assert_error(missing_call(bob), 404, "not_found")
        assert foreign["message"] == absent["message"], name

    assert {m: _count(migrated_engine, m) for m in counts} == counts
    assert _uploads(api) == files
    assert api.enqueued == enqueued

    for name, call in owned:
        assert call(alice).status_code in (200, 202), name

    bob_list = db_client.get("/v1/collections", headers=bob).json()
    assert [c["id"] for c in bob_list["items"]] == [bob_collection["id"]]
    alice_list = db_client.get("/v1/collections", headers=alice).json()
    assert [c["id"] for c in alice_list["items"]] == [collection["id"]]
    bob_docs = db_client.get(f"/v1/collections/{bob_collection['id']}/documents", headers=bob)
    assert bob_docs.json()["total"] == 0


def test_state_changing_routes_never_act_on_another_users_data(
    db_client: TestClient, migrated_engine: Any, api: SimpleNamespace
) -> None:
    _, alice = _register(db_client, "alice@example.com")
    _, bob = _register(db_client, "bob@example.com")
    collection = db_client.post("/v1/collections", json={"name": "Alice"}, headers=alice).json()
    job_id = db_client.post(
        "/v1/research",
        json={"question": QUESTION, "collection_id": collection["id"]},
        headers=alice,
    ).json()["job_id"]

    for resp in (
        db_client.delete(f"/v1/collections/{collection['id']}", headers=bob),
        db_client.post(f"/v1/research/{job_id}/cancel", headers=bob),
        db_client.post(f"/v1/research/{job_id}/retry", headers=bob),
    ):
        _assert_error(resp, 404, "not_found")

    with Session(migrated_engine) as db:
        assert db.get(Collection, uuid.UUID(collection["id"])) is not None
        assert db.get(ResearchJob, uuid.UUID(job_id)).status == JobStatus.QUEUED


def test_citations_never_expose_another_users_document(
    db_client: TestClient, migrated_engine: Any, api: SimpleNamespace
) -> None:
    _, alice = _register(db_client, "alice@example.com")
    _, bob = _register(db_client, "bob@example.com")
    alice_collection = db_client.post("/v1/collections", json={"name": "A"}, headers=alice).json()
    bob_collection = db_client.post("/v1/collections", json={"name": "B"}, headers=bob).json()
    bob_document = db_client.post(
        f"/v1/collections/{bob_collection['id']}/documents",
        files={"file": ("bob-secret.pdf", _pdf("Bob private"), "application/pdf")},
        headers=bob,
    ).json()
    job_id = db_client.post(
        "/v1/research",
        json={"question": QUESTION, "collection_id": alice_collection["id"]},
        headers=alice,
    ).json()["job_id"]

    with Session(migrated_engine) as db:
        job = db.get(ResearchJob, uuid.UUID(job_id))
        job.citations = [
            {"marker": "[1]", "chunk_id": str(uuid.uuid4()), "document_id": bob_document["id"]}
        ]
        db.commit()

    resp = db_client.get(f"/v1/research/{job_id}", headers=alice)
    assert resp.status_code == 200
    assert resp.json()["citations"] == []
    assert "bob-secret.pdf" not in resp.text
