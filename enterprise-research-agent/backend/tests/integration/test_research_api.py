from __future__ import annotations

import contextlib
import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from rq.exceptions import NoSuchJobError
from rq.job import Job
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.logging import job_id_var
from app.core.security import create_access_token
from app.models import Collection, Document, JobStatus, ResearchJob, User
from workers.queue import get_redis

pytestmark = pytest.mark.integration

QUESTION = "NIST SP 800-53 yêu cầu gì về quản lý tài khoản?"


@pytest.fixture
def login(db_client: TestClient):
    def _login(email: str) -> dict[str, str]:
        creds = {"email": email, "password": uuid.uuid4().hex}
        assert db_client.post("/v1/auth/register", json=creds).status_code == 201
        token = db_client.post("/v1/auth/login", json=creds).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return _login


@pytest.fixture
def make_collection(migrated_engine):
    def _make(email: str) -> str:
        with Session(migrated_engine) as db:
            owner = db.scalars(select(User).where(User.email == email)).one()
            collection = Collection(owner_id=owner.id, name="NIST SP 800")
            db.add(collection)
            db.commit()
            return str(collection.id)

    return _make


@pytest.fixture
def research_jobs():
    seen: list[str] = []

    def _fetch(job_id: str) -> Job | None:
        seen.append(job_id)
        try:
            return Job.fetch(job_id, connection=get_redis())
        except NoSuchJobError:
            return None

    yield _fetch
    for job_id in seen:
        with contextlib.suppress(NoSuchJobError):
            Job.fetch(job_id, connection=get_redis()).delete()


def _submit(client: TestClient, headers: dict[str, str], collection_id: str, **extra):
    body = {"question": QUESTION, "collection_id": collection_id, **extra}
    return client.post("/v1/research", json=body, headers=headers)


def _set_job(engine, job_id: str, **values) -> None:
    with Session(engine) as db:
        db.execute(update(ResearchJob).where(ResearchJob.id == uuid.UUID(job_id)).values(**values))
        db.commit()


def test_submit_creates_queued_job_and_enqueues_it(
    db_client: TestClient, login, make_collection, migrated_engine, research_jobs
) -> None:
    alice = login("alice@example.com")
    collection_id = make_collection("alice@example.com")

    headers = {**alice, "X-Request-ID": "req-era34-submit"}
    resp = _submit(db_client, headers, collection_id, question=f"  {QUESTION}  ")
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "queued"
    job_id = body["job_id"]

    with Session(migrated_engine) as db:
        job = db.get(ResearchJob, uuid.UUID(job_id))
        assert job is not None
        assert job.owner.email == "alice@example.com"
        assert str(job.collection_id) == collection_id
        assert job.question == QUESTION
        assert (job.status, job.attempts, job.steps, job.citations) == (JobStatus.QUEUED, 0, [], [])

    queued = research_jobs(job_id)
    assert queued is not None
    assert queued.origin == "research"
    assert queued.func_name == "workers.research.tasks.run_research"
    assert queued.args == (job_id,)
    assert queued.meta["request_id"] == "req-era34-submit"


def test_get_returns_queued_job_right_after_submit(
    db_client: TestClient, login, make_collection, research_jobs
) -> None:
    alice = login("alice@example.com")
    job_id = _submit(db_client, alice, make_collection("alice@example.com")).json()["job_id"]
    research_jobs(job_id)

    resp = db_client.get(f"/v1/research/{job_id}", headers=alice)
    assert resp.status_code == 200
    body = resp.json()
    assert body["job_id"] == job_id
    assert body["question"] == QUESTION
    assert body["status"] == "queued"
    assert (body["steps"], body["report_markdown"], body["citations"], body["error"]) == (
        [],
        None,
        [],
        None,
    )


def test_get_reports_running_succeeded_and_failed(
    db_client: TestClient, login, make_collection, migrated_engine, research_jobs
) -> None:
    alice = login("alice@example.com")
    collection_id = make_collection("alice@example.com")
    job_id = _submit(db_client, alice, collection_id).json()["job_id"]
    research_jobs(job_id)
    url = f"/v1/research/{job_id}"

    plan = {"name": "plan", "status": "done", "duration_ms": 812.4}
    _set_job(migrated_engine, job_id, status=JobStatus.RUNNING, attempts=1, steps=[plan])
    body = db_client.get(url, headers=alice).json()
    assert body["status"] == "running"
    assert body["steps"] == [plan]

    with Session(migrated_engine) as db:
        document = Document(
            owner_id=db.scalars(select(User.id).where(User.email == "alice@example.com")).one(),
            collection_id=uuid.UUID(collection_id),
            filename="NIST.SP.800-53r5.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256=hashlib.sha256(b"doc").hexdigest(),
            storage_path="uploads/doc.pdf",
        )
        db.add(document)
        db.commit()
        document_id = str(document.id)
    citation = {
        "marker": "[1]",
        "document_id": document_id,
        "chunk_id": str(uuid.uuid4()),
        "filename": "NIST.SP.800-53r5.pdf",
        "page": 18,
        "section": "AC-2 Account Management",
    }
    _set_job(
        migrated_engine,
        job_id,
        status=JobStatus.SUCCEEDED,
        report_markdown="## Tóm tắt\nTổ chức phải xác định các loại tài khoản [1].",
        citations=[citation],
    )
    body = db_client.get(url, headers=alice).json()
    assert body["status"] == "succeeded"
    assert body["report_markdown"].startswith("## Tóm tắt")
    assert body["citations"] == [citation]

    _set_job(migrated_engine, job_id, status=JobStatus.FAILED, error="TimeoutError: LLM")
    body = db_client.get(url, headers=alice).json()
    assert (body["status"], body["error"]) == ("failed", "TimeoutError: LLM")


def test_citations_missing_filename_or_malformed_do_not_break_get(
    db_client: TestClient, login, make_collection, migrated_engine, research_jobs
) -> None:
    alice = login("alice@example.com")
    collection_id = make_collection("alice@example.com")
    job_id = _submit(db_client, alice, collection_id).json()["job_id"]
    research_jobs(job_id)
    with Session(migrated_engine) as db:
        owner_id = db.scalars(select(User.id).where(User.email == "alice@example.com")).one()
        document = Document(
            owner_id=owner_id,
            collection_id=uuid.UUID(collection_id),
            filename="NIST.SP.800-63b.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256=hashlib.sha256(b"other").hexdigest(),
            storage_path="uploads/other.pdf",
        )
        db.add(document)
        db.commit()
        document_id = str(document.id)
    chunk_id = str(uuid.uuid4())
    _set_job(
        migrated_engine,
        job_id,
        status=JobStatus.SUCCEEDED,
        steps=[{"name": "plan", "status": "done", "duration_ms": 1.0}, {"bad": "step"}],
        citations=[
            {"marker": "[1]", "document_id": document_id, "chunk_id": chunk_id, "page": 3},
            {"marker": "[2]", "document_id": "not-a-uuid"},
            "not-a-dict",
        ],
    )

    resp = db_client.get(f"/v1/research/{job_id}", headers=alice)
    assert resp.status_code == 200
    body = resp.json()
    assert [s["name"] for s in body["steps"]] == ["plan"]
    assert body["citations"] == [
        {
            "marker": "[1]",
            "document_id": document_id,
            "chunk_id": chunk_id,
            "filename": "NIST.SP.800-63b.pdf",
            "page": 3,
            "section": None,
        }
    ]


def test_users_cannot_use_or_read_other_users_data(
    db_client: TestClient, login, make_collection, migrated_engine, research_jobs
) -> None:
    alice, bob = login("alice@example.com"), login("bob@example.com")
    collection_id = make_collection("alice@example.com")
    job_id = _submit(db_client, alice, collection_id).json()["job_id"]
    research_jobs(job_id)

    attempts = [
        _submit(db_client, bob, collection_id),
        _submit(db_client, alice, str(uuid.uuid4())),
        db_client.get(f"/v1/research/{job_id}", headers=bob),
        db_client.get(f"/v1/research/{uuid.uuid4()}", headers=alice),
    ]
    for resp in attempts:
        assert resp.status_code == 404, resp.request.url
        assert resp.json()["error"]["code"] == "not_found"

    with Session(migrated_engine) as db:
        assert db.scalar(select(func.count()).select_from(ResearchJob)) == 1


def test_missing_or_invalid_token_is_401(
    db_client: TestClient, login, make_collection, research_jobs
) -> None:
    alice = login("alice@example.com")
    job_id = _submit(db_client, alice, make_collection("alice@example.com")).json()["job_id"]
    research_jobs(job_id)

    bad_headers = [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": f"Bearer {create_access_token(str(uuid.uuid4()))}"},
    ]
    for headers in bad_headers:
        for resp in (
            db_client.post(
                "/v1/research",
                json={"question": QUESTION, "collection_id": str(uuid.uuid4())},
                headers=headers,
            ),
            db_client.get(f"/v1/research/{job_id}", headers=headers),
        ):
            assert resp.status_code == 401, headers
            assert resp.json()["error"]["code"] == "unauthorized"


@pytest.mark.parametrize(
    "body",
    [
        {"question": "too short", "collection_id": str(uuid.uuid4())},
        {"question": " " * 10, "collection_id": str(uuid.uuid4())},
        {"question": "    abc     ", "collection_id": str(uuid.uuid4())},
        {"question": "x" * 2001, "collection_id": str(uuid.uuid4())},
        {"question": QUESTION, "collection_id": "not-a-uuid"},
        {"question": QUESTION},
    ],
)
def test_invalid_body_is_422(db_client: TestClient, login, body: dict) -> None:
    alice = login("alice@example.com")
    resp = db_client.post("/v1/research", json=body, headers=alice)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_invalid_job_id_is_422(db_client: TestClient, login) -> None:
    alice = login("alice@example.com")
    resp = db_client.get("/v1/research/not-a-uuid", headers=alice)
    assert resp.status_code == 422


def test_submit_succeeds_even_if_queue_is_down(
    db_client: TestClient, login, make_collection, monkeypatch
) -> None:
    seen_job_ids = []

    def broken_enqueue(*args, **kwargs):
        seen_job_ids.append(job_id_var.get())
        raise ConnectionError("redis down")

    monkeypatch.setattr("app.api.v1.research.enqueue", broken_enqueue)
    alice = login("alice@example.com")
    resp = _submit(db_client, alice, make_collection("alice@example.com"))
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    assert seen_job_ids == [job_id]
    assert job_id_var.get() is None
    assert db_client.get(f"/v1/research/{job_id}", headers=alice).json()["status"] == "queued"
