from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from threading import Barrier, BrokenBarrierError
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

import app.api.v1.research as research_router
from app.models import Collection, JobStatus, ResearchJob, User

pytestmark = pytest.mark.integration

DONE_STEP = {"name": "retrieve", "status": "done", "duration_ms": 12.0}
FAILED_STEP = {"name": "write", "status": "failed", "duration_ms": None}


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    calls: list[tuple] = []

    def fake_enqueue(queue: str, func: str, *args, **kwargs) -> str:
        calls.append((queue, func, *args, kwargs["job_id"]))
        return kwargs["job_id"]

    monkeypatch.setattr(research_router, "enqueue", fake_enqueue)
    return calls


@pytest.fixture
def login(db_client: TestClient):
    def _login(email: str) -> dict[str, str]:
        creds = {"email": email, "password": uuid.uuid4().hex}
        assert db_client.post("/v1/auth/register", json=creds).status_code == 201
        token = db_client.post("/v1/auth/login", json=creds).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return _login


@pytest.fixture
def jobs(migrated_engine):
    def add(email: str, status: JobStatus, **values) -> str:
        with Session(migrated_engine) as db:
            owner = db.scalars(select(User).where(User.email == email)).one()
            collection = Collection(owner_id=owner.id, name="NIST")
            job = ResearchJob(owner=owner, collection=collection, question="PEP?", status=status)
            for key, value in values.items():
                setattr(job, key, value)
            db.add(job)
            db.commit()
            return str(job.id)

    def load(job_id: str) -> SimpleNamespace:
        with Session(migrated_engine) as db:
            job = db.get(ResearchJob, uuid.UUID(job_id))
            fields = ("status", "attempts", "steps", "report_markdown", "citations", "error")
            return SimpleNamespace(**{name: getattr(job, name) for name in fields})

    return SimpleNamespace(add=add, load=load)


def _assert_error(resp, status: int, code: str, message: str) -> None:
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code
    assert resp.json()["error"]["message"] == message


@pytest.mark.parametrize("status", [JobStatus.QUEUED, JobStatus.RUNNING])
def test_cancel_active_job(db_client: TestClient, login, jobs, status: JobStatus) -> None:
    alice = login("alice@example.com")
    job_id = jobs.add("alice@example.com", status, attempts=1, steps=[DONE_STEP])

    resp = db_client.post(f"/v1/research/{job_id}/cancel", headers=alice)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["job_id"], body["status"]) == (job_id, "cancelled")
    assert body["steps"] == [DONE_STEP]
    saved = jobs.load(job_id)
    assert (saved.status, saved.attempts, saved.steps) == (JobStatus.CANCELLED, 1, [DONE_STEP])


@pytest.mark.parametrize("status", [JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED])
def test_cancel_finished_job_is_409(db_client: TestClient, login, jobs, status) -> None:
    alice = login("alice@example.com")
    job_id = jobs.add("alice@example.com", status, report_markdown="## Tóm tắt", error="x")
    before = jobs.load(job_id)

    resp = db_client.post(f"/v1/research/{job_id}/cancel", headers=alice)

    _assert_error(resp, 409, "conflict", "Job has already finished")
    assert jobs.load(job_id) == before


def test_retry_failed_job_resets_it_and_enqueues_once(
    db_client: TestClient, login, jobs, enqueued
) -> None:
    alice = login("alice@example.com")
    job_id = jobs.add(
        "alice@example.com",
        JobStatus.FAILED,
        attempts=3,
        steps=[DONE_STEP, FAILED_STEP],
        error="Temporary model failure.",
    )

    resp = db_client.post(f"/v1/research/{job_id}/retry", headers=alice)

    assert resp.status_code == 202, resp.text
    assert resp.json() == {"job_id": job_id, "status": "queued"}
    saved = jobs.load(job_id)
    assert (saved.status, saved.attempts, saved.steps, saved.error) == (
        JobStatus.QUEUED,
        0,
        [],
        None,
    )
    assert enqueued == [("research", research_router.RESEARCH_TASK_PATH, job_id, job_id)]

    again = db_client.post(f"/v1/research/{job_id}/retry", headers=alice)
    _assert_error(again, 409, "conflict", "Only failed jobs can be retried")
    assert len(enqueued) == 1


@pytest.mark.parametrize(
    "status",
    [JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.SUCCEEDED, JobStatus.CANCELLED],
)
def test_retry_non_failed_job_is_409(
    db_client: TestClient, login, jobs, enqueued, status: JobStatus
) -> None:
    alice = login("alice@example.com")
    job_id = jobs.add("alice@example.com", status, attempts=1, steps=[DONE_STEP])
    before = jobs.load(job_id)

    resp = db_client.post(f"/v1/research/{job_id}/retry", headers=alice)

    _assert_error(resp, 409, "conflict", "Only failed jobs can be retried")
    assert jobs.load(job_id) == before
    assert enqueued == []


def test_concurrent_retries_enqueue_once(
    db_client: TestClient, login, jobs, enqueued, migrated_engine
) -> None:
    alice = login("alice@example.com")
    job_id = jobs.add("alice@example.com", JobStatus.FAILED, attempts=3)
    both_read = Barrier(2, timeout=1)

    def wait_for_other_reader(conn, cursor, statement, *args) -> None:
        if statement.startswith("SELECT research_jobs.") and "research_jobs.owner_id" in statement:
            with suppress(BrokenBarrierError):
                both_read.wait()

    def retry(_: int) -> int:
        client = TestClient(db_client.app)
        return client.post(f"/v1/research/{job_id}/retry", headers=alice).status_code

    event.listen(migrated_engine, "after_cursor_execute", wait_for_other_reader)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(retry, range(2)))
    finally:
        event.remove(migrated_engine, "after_cursor_execute", wait_for_other_reader)

    assert codes == [202, 409]
    assert len(enqueued) == 1
    assert jobs.load(job_id).status == JobStatus.QUEUED


def test_retry_is_accepted_when_queue_is_down(
    db_client: TestClient, login, jobs, monkeypatch
) -> None:
    alice = login("alice@example.com")
    job_id = jobs.add("alice@example.com", JobStatus.FAILED, attempts=1)

    def broken_enqueue(*args, **kwargs):
        raise ConnectionError("redis down")

    monkeypatch.setattr(research_router, "enqueue", broken_enqueue)
    resp = db_client.post(f"/v1/research/{job_id}/retry", headers=alice)

    assert resp.status_code == 202
    assert jobs.load(job_id).status == JobStatus.QUEUED


def test_other_users_cannot_cancel_or_retry(db_client: TestClient, login, jobs, enqueued) -> None:
    login("alice@example.com")
    bob = login("bob@example.com")
    queued = jobs.add("alice@example.com", JobStatus.QUEUED)
    failed = jobs.add("alice@example.com", JobStatus.FAILED, attempts=3)
    before = {job_id: jobs.load(job_id) for job_id in (queued, failed)}

    for action, job_id in (("cancel", queued), ("retry", failed)):
        for target in (job_id, str(uuid.uuid4())):
            resp = db_client.post(f"/v1/research/{target}/{action}", headers=bob)
            _assert_error(resp, 404, "not_found", "Research job not found")

    assert {job_id: jobs.load(job_id) for job_id in before} == before
    assert enqueued == []


@pytest.mark.parametrize("action", ["cancel", "retry"])
def test_invalid_job_id_is_422(db_client: TestClient, login, action: str) -> None:
    alice = login("alice@example.com")
    resp = db_client.post(f"/v1/research/not-a-uuid/{action}", headers=alice)
    assert resp.status_code == 422
