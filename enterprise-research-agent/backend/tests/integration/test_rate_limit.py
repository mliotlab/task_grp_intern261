from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

import app.api.rate_limit as rate_limit
import app.api.v1.research as research_router
from app.core.config import get_settings
from workers.queue import get_redis

pytestmark = pytest.mark.integration


@pytest.fixture
def limits(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 3)
    monkeypatch.setattr(settings, "rate_limit_write_per_minute", 2)
    redis = get_redis()
    keys = list(redis.scan_iter("ratelimit:*"))
    if keys:
        redis.delete(*keys)
    yield settings
    keys = list(redis.scan_iter("ratelimit:*"))
    if keys:
        redis.delete(*keys)


def _assert_limited(resp) -> None:
    assert resp.status_code == 429, resp.text
    assert resp.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(resp.headers["Retry-After"]) <= rate_limit.WINDOW_SECONDS


def _account(client: TestClient, monkeypatch: pytest.MonkeyPatch, settings) -> dict[str, str]:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    creds = {"email": f"{uuid.uuid4().hex}@example.com", "password": uuid.uuid4().hex}
    assert client.post("/v1/auth/register", json=creds).status_code == 201
    token = client.post("/v1/auth/login", json=creds).json()["access_token"]
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    return {"Authorization": f"Bearer {token}"}


def test_login_attempts_are_limited_per_client_ip(db_client: TestClient, limits) -> None:
    wrong = {"email": "victim@example.com", "password": "not-the-password"}
    for _ in range(3):
        assert db_client.post("/v1/auth/login", json=wrong).status_code == 401
    _assert_limited(db_client.post("/v1/auth/login", json=wrong))
    [key] = get_redis().scan_iter("ratelimit:login:testclient:*")
    assert 0 < get_redis().ttl(key) <= rate_limit.WINDOW_SECONDS

    other_ip = TestClient(db_client.app, client=("203.0.113.7", 50000))
    assert other_ip.post("/v1/auth/login", json=wrong).status_code == 401


def test_registration_is_limited_per_client_ip(db_client: TestClient, limits) -> None:
    for _ in range(3):
        creds = {"email": f"{uuid.uuid4().hex}@example.com", "password": uuid.uuid4().hex}
        assert db_client.post("/v1/auth/register", json=creds).status_code == 201
    creds = {"email": "late@example.com", "password": uuid.uuid4().hex}
    _assert_limited(db_client.post("/v1/auth/register", json=creds))


def test_research_creation_is_limited_per_user(
    db_client: TestClient, limits, monkeypatch: pytest.MonkeyPatch
) -> None:
    enqueued: list[str] = []
    monkeypatch.setattr(
        research_router, "enqueue", lambda *args, **kwargs: enqueued.append(args[2])
    )
    alice, bob = (_account(db_client, monkeypatch, limits) for _ in range(2))

    def submit(headers: dict[str, str]):
        collection = db_client.post("/v1/collections", json={"name": "C"}, headers=headers)
        body = {"collection_id": collection.json()["id"], "question": "PEP là gì?"}
        return db_client.post("/v1/research", json=body, headers=headers)

    assert [submit(alice).status_code for _ in range(2)] == [202, 202]
    _assert_limited(submit(alice))
    collection_id = db_client.get("/v1/collections", headers=alice).json()["items"][0]["id"]
    upload = {"file": ("a.md", b"# AC-2", "text/markdown")}
    _assert_limited(
        db_client.post(f"/v1/collections/{collection_id}/documents", files=upload, headers=alice)
    )
    _assert_limited(db_client.post(f"/v1/research/{uuid.uuid4()}/retry", headers=alice))
    assert db_client.get("/v1/research", headers=alice).json()["total"] == 2
    assert len(enqueued) == 2
    assert submit(bob).status_code == 202


def test_unauthenticated_write_is_rejected_before_counting(db_client: TestClient, limits) -> None:
    for _ in range(5):
        assert db_client.post(f"/v1/research/{uuid.uuid4()}/retry").status_code == 401
    assert list(get_redis().scan_iter("ratelimit:write:*")) == []


def test_limiter_fails_open_when_redis_is_down(
    db_client: TestClient, limits, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        def pipeline(self):
            raise RedisConnectionError("redis down")

    monkeypatch.setattr(rate_limit, "get_redis", lambda: Down())
    wrong = {"email": "victim@example.com", "password": "not-the-password"}
    assert [db_client.post("/v1/auth/login", json=wrong).status_code for _ in range(5)] == [401] * 5


def test_disabled_limiter_does_not_touch_redis(db_client: TestClient, limits, monkeypatch) -> None:
    monkeypatch.setattr(limits, "rate_limit_enabled", False)
    wrong = {"email": "victim@example.com", "password": "not-the-password"}
    assert [db_client.post("/v1/auth/login", json=wrong).status_code for _ in range(5)] == [401] * 5
    assert list(get_redis().scan_iter("ratelimit:*")) == []
