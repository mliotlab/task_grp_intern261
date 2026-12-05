"""Harness -> Auth/Research API -> RQ -> worker -> PostgreSQL/pgvector (mock AI only)."""

from contextlib import suppress
from uuid import UUID, uuid4

import httpx
import pytest
from eval.api_client import ResearchAPI
from eval.runner import run_research
from eval.schemas import Options, Question, Result
from eval.storage import read_json
from redis import Redis
from rq import Queue, SimpleWorker
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq.timeouts import TimerDeathPenalty
from sqlalchemy.orm import sessionmaker

from app.api.v1 import research as research_api
from app.core.config import get_settings
from app.models import Chunk, Document, DocumentStatus
from app.models.document import EMBEDDING_DIM
from workers.llm.mock import MockAdapter
from workers.research import hybrid_retrieval, pipeline, retrieve, tasks

pytestmark = pytest.mark.integration


def test_harness_executes_real_api_queue_worker_and_resumes(
    db_client, migrated_engine, monkeypatch, tmp_path
):
    factory = sessionmaker(bind=migrated_engine, expire_on_commit=False)
    for mod in (tasks, hybrid_retrieval, retrieve):
        monkeypatch.setattr(mod, "get_sessionmaker", lambda: factory)
    vector = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
    monkeypatch.setattr(retrieve, "embed_query", lambda _: vector)
    monkeypatch.setattr(pipeline, "get_llm_adapter", MockAdapter)

    creds = {"email": f"eval-{uuid4().hex}@example.com", "password": uuid4().hex}
    reg = db_client.post("/v1/auth/register", json=creds)
    assert reg.status_code == 201
    token = db_client.post("/v1/auth/login", json=creds).json()["access_token"]
    col = db_client.post(
        "/v1/collections", json={"name": "Harness"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert col.status_code == 201
    col_id = col.json()["id"]
    with factory() as db:
        doc = Document(
            owner_id=UUID(reg.json()["id"]),
            collection_id=UUID(col_id),
            filename="nist.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256="a" * 64,
            storage_path="test-only/nist.pdf",
            status=DocumentStatus.READY,
        )
        chunk = Chunk(
            document=doc, ordinal=0, text="PEP thực thi truy cập.", page=12, embedding=vector
        )
        db.add(chunk)
        db.commit()
        chunk_id = chunk.id

    conn = Redis.from_url(get_settings().redis_url)
    conn.ping()
    queue, jobs = Queue(f"era66a-{uuid4().hex}", connection=conn), []

    def fake_enqueue(_q, path, target_job_id, **kwargs):
        job = queue.enqueue(path, target_job_id, job_id=kwargs["job_id"], meta=kwargs["meta"])
        jobs.append(job.id)
        return job

    monkeypatch.setattr(research_api, "enqueue", fake_enqueue)

    class TestWorker(SimpleWorker):
        death_penalty_class = TimerDeathPenalty

    def forward(req):
        if req.method == "GET" and req.url.path.startswith("/v1/research/"):
            assert jobs
            TestWorker([queue], connection=conn).work(burst=True, logging_level="WARNING")
        resp = db_client.request(
            req.method, str(req.url), headers=dict(req.headers), content=req.content
        )
        return httpx.Response(resp.status_code, headers=resp.headers, content=resp.content)

    selected = [
        Question(
            id="q01",
            question="Vai trò của PEP là gì?",
            key_points=["PEP"],
            source_documents=["nist.pdf"],
        )
    ]
    try:
        with httpx.Client(
            base_url="http://testserver", transport=httpx.MockTransport(forward)
        ) as client:
            api = ResearchAPI(client, creds["email"], creds["password"])
            args = (
                selected,
                api,
                col_id,
                tmp_path,
                {"mode": "live"},
                {},
                Options(job_timeout=10, poll_interval=0.1),
            )
            summary = run_research(*args)
            saved = Result.model_validate(read_json(tmp_path / "results/q01.json"))
            assert summary["research_counts"] == {"succeeded": 1}
            assert (
                saved.snapshot.citations[0].chunk_id == chunk_id and saved.client_e2e_ms is not None
            )
            run_research(*args, resume=True)
            assert len(jobs) == 1
    finally:
        for job_id in jobs:
            with suppress(NoSuchJobError):
                Job.fetch(job_id, connection=conn).delete()
        queue.delete()
        conn.close()
