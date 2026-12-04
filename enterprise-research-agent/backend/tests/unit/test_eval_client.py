"""Unit tests for ERA-66A-1: dataset schemas, atomic checkpoint storage and Research API client."""

import json
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from eval import storage
from eval.api_client import APIError, FakeResearchAPI, ResearchAPI, SubmissionUnknownError
from eval.schemas import HarnessError, Question, Result, load_questions
from eval.storage import RunStore, read_json, write_json


def make_question(qid="q0"):
    return Question(
        id=qid,
        question=f"What is policy {qid}?",
        key_points=["P"],
        source_documents=["nist.pdf"],
    )


class Clock:
    value = 0.0

    def __call__(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


def test_dataset_validation_and_loading(tmp_path):
    q0 = make_question()
    path, line = tmp_path / "questions.jsonl", q0.model_dump_json()
    path.write_text(f"\n{line}\n", encoding="utf-8")
    assert load_questions(tmp_path) == [q0]

    for bad, pattern in [
        ("not JSON", "line 1"),
        (f"{line}\n{q0.model_copy(update={'id': 'Q0'}).model_dump_json()}", "Duplicate"),
        (json.dumps({**q0.model_dump(), "source_documents": ["../a.pdf"]}), "line 1"),
        ("\n", "at least one"),
    ]:
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(HarnessError, match=pattern):
            load_questions(path)


def test_run_store_fingerprint_and_atomic_write(tmp_path, monkeypatch):
    q0 = make_question()
    run_dir = tmp_path / "run"
    store = RunStore(
        run_dir, {"mode": "mock", "dataset": "v0"}, {"commit_sha": "abc"}, resume=False
    )
    store.save(Result(question=q0, research_status="submitted", job_id=uuid4()))
    assert store.load("q0") is not None

    with pytest.raises(HarnessError, match="not empty"):
        RunStore(run_dir, {"mode": "mock", "dataset": "v0"}, {}, resume=False)
    with pytest.raises(HarnessError, match="fingerprint"):
        RunStore(run_dir, {"mode": "mock", "dataset": "v1"}, {}, resume=True)

    target = tmp_path / "atomic/result.json"
    write_json(target, {"old": True})
    monkeypatch.setattr(storage.os, "replace", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        write_json(target, {"new": True})
    assert read_json(target) == {"old": True} and list(target.parent.iterdir()) == [target]


def test_api_auth_retry_and_submit_errors():
    clock, calls = Clock(), []
    q0 = make_question()

    def auth_handler(req):
        calls.append(req.url.path)
        if req.url.path.endswith("login"):
            return httpx.Response(200, json={"access_token": "secret", "expires_in": 100})
        if calls.count("/v1/research") == 1:
            return httpx.Response(401)
        return httpx.Response(202, json={"job_id": str(uuid4())})

    with httpx.Client(
        base_url="http://testserver", transport=httpx.MockTransport(auth_handler)
    ) as client:
        api = ResearchAPI(client, "eval@example.com", "secret-pw", clock)
        api.submit(q0, "col")
        clock.sleep(100)
        api.submit(q0, "col")
    assert calls.count("/v1/auth/login") == 3

    for failure, expected in [
        (httpx.ReadTimeout("secret"), SubmissionUnknownError),
        (httpx.Response(500, text="secret"), SubmissionUnknownError),
        (httpx.Response(422, text="secret"), APIError),
    ]:
        posts = 0

        def fail_handler(req, f=failure):
            nonlocal posts
            if req.url.path.endswith("login"):
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 100})
            posts += 1
            if isinstance(f, Exception):
                raise f
            return f

        with (
            httpx.Client(
                base_url="http://testserver", transport=httpx.MockTransport(fail_handler)
            ) as client,
            pytest.raises(expected) as caught,
        ):
            ResearchAPI(client, "eval@example.com", "secret-pw").submit(q0, "col")
        assert "secret" not in str(caught.value) and posts == 1


@pytest.mark.parametrize("variant", ["good", "empty_page", "duplicate_name", "not_ready"])
def test_preflight_pagination_and_sources(variant):
    docs = [
        {"id": str(uuid4()), "filename": f"other-{i}.pdf", "status": "ready"} for i in range(100)
    ]
    req_doc = {"id": str(uuid4()), "filename": "nist.pdf", "status": "ready"}
    docs.append(req_doc)
    if variant == "duplicate_name":
        docs.append({**req_doc, "id": str(uuid4())})
    elif variant == "not_ready":
        req_doc["status"] = "queued"

    def handler(req):
        if req.url.path.endswith("login"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 100})
        offset = int(req.url.params["offset"])
        items = [] if offset and variant == "empty_page" else docs[offset : offset + 100]
        return httpx.Response(200, json={"items": items, "total": len(docs)})

    with httpx.Client(
        base_url="http://testserver", transport=httpx.MockTransport(handler)
    ) as client:
        api = ResearchAPI(client, "eval@example.com", "pw")
        if variant == "good":
            assert len(api.preflight("col", [make_question()])) == 101
        else:
            with pytest.raises(HarnessError):
                api.preflight("col", [make_question()])


def test_fake_research_api_offline():
    q0 = make_question()
    api = FakeResearchAPI()
    assert api.preflight("mock", [q0]) == [{"filename": "nist.pdf", "status": "ready"}]
    job_id = api.submit(q0, "mock")
    snap = api.poll(job_id, 5.0)
    assert snap.status == "succeeded" and snap.job_id == job_id and len(snap.citations) == 1
