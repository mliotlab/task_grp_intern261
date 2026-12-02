from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Collection, ResearchJob, User

pytestmark = pytest.mark.integration

BASE = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


@pytest.fixture
def login(db_client: TestClient):
    def _login(email: str) -> dict[str, str]:
        creds = {"email": email, "password": uuid.uuid4().hex}
        assert db_client.post("/v1/auth/register", json=creds).status_code == 201
        token = db_client.post("/v1/auth/login", json=creds).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return _login


@pytest.fixture
def add_jobs(migrated_engine):
    def _add(email: str, jobs: list[tuple[str, int]]) -> list[tuple[int, uuid.UUID]]:
        with Session(migrated_engine) as db:
            owner = db.scalars(select(User).where(User.email == email)).one()
            collection = Collection(owner_id=owner.id, name="History")
            db.add(collection)
            db.flush()
            rows = [
                ResearchJob(
                    owner_id=owner.id,
                    collection_id=collection.id,
                    question=question,
                    created_at=BASE + timedelta(minutes=minute),
                )
                for question, minute in jobs
            ]
            db.add_all(rows)
            db.commit()
            return [(minute, row.id) for (_, minute), row in zip(jobs, rows, strict=True)]

    return _add


def _list(client: TestClient, headers: dict[str, str], **params) -> dict:
    resp = client.get("/v1/research", params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_history_is_paginated_newest_first_with_stable_ties(
    db_client: TestClient, login, add_jobs
) -> None:
    alice = login("alice@example.com")
    minutes = [0, 5, 5, 5, 5, 5, 10]
    created = add_jobs("alice@example.com", [(f"Câu hỏi số {i}", m) for i, m in enumerate(minutes)])
    expected = [str(job_id) for _, job_id in sorted(created, reverse=True)]

    seen: list[str] = []
    for offset in (0, 3, 6):
        page = _list(db_client, alice, limit=3, offset=offset)
        assert (page["total"], page["limit"], page["offset"]) == (7, 3, offset)
        seen += [item["job_id"] for item in page["items"]]
    assert seen == expected
    assert _list(db_client, alice, limit=3)["items"][0]["job_id"] == expected[0]

    first = _list(db_client, alice)["items"][0]
    assert first["question"] == "Câu hỏi số 6"
    assert first["status"] == "queued"
    assert first["created_at"].startswith("2026-12-01T08:10:00")

    empty = _list(db_client, alice, offset=50)
    assert (empty["items"], empty["total"]) == ([], 7)


def test_history_only_returns_the_callers_jobs(db_client: TestClient, login, add_jobs) -> None:
    alice, bob, carol = (login(f"{n}@example.com") for n in ("alice", "bob", "carol"))
    shared = "Quy trình quản lý tài khoản là gì?"
    alice_ids = {str(i) for _, i in add_jobs("alice@example.com", [(shared, 0), ("Khác", 1)])}
    bob_ids = {str(i) for _, i in add_jobs("bob@example.com", [(shared, 2)])}

    alice_page = _list(db_client, alice)
    assert alice_page["total"] == 2
    assert {item["job_id"] for item in alice_page["items"]} == alice_ids

    bob_search = _list(db_client, bob, q="quản lý")
    assert bob_search["total"] == 1
    assert {item["job_id"] for item in bob_search["items"]} == bob_ids

    carol_page = _list(db_client, carol)
    assert (carol_page["items"], carol_page["total"]) == ([], 0)


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("QUẢN LÝ", ["Quản lý tài khoản theo NIST"]),
        ("  truy cập  ", ["Kiểm soát truy cập 100% hệ thống"]),
        ("100%", ["Kiểm soát truy cập 100% hệ thống"]),
        ("%", ["Kiểm soát truy cập 100% hệ thống"]),
        ("_", ["Chính sách a_b"]),
        ("không có", []),
    ],
)
def test_search_matches_question_text(
    db_client: TestClient, login, add_jobs, q: str, expected: list[str]
) -> None:
    alice = login("alice@example.com")
    questions = [
        "Quản lý tài khoản theo NIST",
        "Kiểm soát truy cập 100% hệ thống",
        "Mã hóa dữ liệu khi lưu trữ",
        "Chính sách a_b",
    ]
    add_jobs("alice@example.com", [(question, i) for i, question in enumerate(questions)])

    page = _list(db_client, alice, q=q)
    assert [item["question"] for item in page["items"]] == expected
    assert page["total"] == len(expected)


def test_blank_search_returns_everything(db_client: TestClient, login, add_jobs) -> None:
    alice = login("alice@example.com")
    add_jobs("alice@example.com", [("Câu hỏi một", 0), ("Câu hỏi hai", 1)])
    assert _list(db_client, alice, q="   ")["total"] == 2
    assert _list(db_client, alice, q="x" * 200)["total"] == 0


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"q": "x" * 201}],
)
def test_invalid_query_params_are_422(db_client: TestClient, login, params: dict) -> None:
    alice = login("alice@example.com")
    resp = db_client.get("/v1/research", params=params, headers=alice)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"
