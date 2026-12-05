"""Kiểm thử smoke end-to-end cho Backend (FastAPI, Redis RQ, E5 embeddings, pgvector và LLM)."""

from __future__ import annotations

import argparse
import secrets
import sys
import time
import uuid
from typing import Any

import httpx
import pymupdf
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.models.document import EMBEDDING_DIM, Chunk
from workers.llm.prompts import CANONICAL_NO_EVIDENCE_REPORT, REPORT_HEADINGS


class SmokeError(RuntimeError):
    """Ném ra khi bất kỳ bước kiểm tra hoặc job bất đồng bộ nào thất bại."""


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeError(message)


# Sinh PDF 2 trang tiếng Việt UTF-8 (dùng insert_htmlbox để giữ nguyên dấu tiếng Việt khi parse).
def _build_sample_pdf(run_id: str) -> bytes:
    doc = pymupdf.open()
    rect = pymupdf.Rect(64, 64, 530, 740)
    pages = [
        (
            "<h2>1. Phạm vi kiểm soát truy cập</h2>"
            "<p>Hệ thống quản lý định danh nội bộ bắt buộc mọi tài khoản quản trị kích hoạt "
            f"xác thực đa yếu tố (MFA) trước khi vào môi trường sản xuất. Phiên: {run_id}.</p>"
        ),
        (
            "<h2>2. Chính sách xoay vòng khóa và thu hồi khẩn cấp</h2>"
            "<p>Khóa truy cập dịch vụ phải được xoay vòng định kỳ tối đa mỗi 90 ngày một lần "
            "và phải bị thu hồi ngay lập tức trong vòng 15 phút khi phát hiện rò rỉ.</p>"
        ),
    ]
    for html in pages:
        doc.new_page().insert_htmlbox(rect, html)
    return doc.tobytes()


# Hỏi vòng lặp trạng thái document/research job cho tới khi đạt đích hoặc quá thời gian chờ.
def _poll_until(
    client: httpx.Client,
    path: str,
    headers: dict[str, str],
    target: str,
    timeout_s: float,
    poll_s: float,
    label: str,
) -> dict[str, Any]:
    deadline, payload = time.monotonic() + timeout_s, {}
    while time.monotonic() < deadline:
        res = client.get(path, headers=headers)
        _expect(res.status_code == 200, f"{label} poll HTTP {res.status_code}: {res.text}")
        payload = res.json()
        status = payload.get("status")
        if status == target:
            return payload
        if status in {"failed", "cancelled"}:
            raise SmokeError(
                f"{label} ended in '{status}' (error={payload.get('error')!r}, "
                f"steps={payload.get('steps')!r})"
            )
        time.sleep(poll_s)
    raise SmokeError(f"{label} timed out after {timeout_s:.0f}s (last={payload!r})")


# Đối chiếu trực tiếp bảng chunks trong PostgreSQL để chắc chắn citation trỏ đúng chunk và vector.
def _verify_chunks_in_db(document_id: str, citations: list[dict[str, Any]]) -> None:
    doc_uuid = uuid.UUID(document_id)
    chunk_ids = [uuid.UUID(c["chunk_id"]) for c in citations]
    with get_sessionmaker()() as db:
        by_id = {str(r.id): r for r in db.scalars(select(Chunk).where(Chunk.id.in_(chunk_ids)))}
    for item in citations:
        chunk = by_id.get(item["chunk_id"])
        _expect(chunk is not None, f"Cited chunk {item['chunk_id']} missing in PostgreSQL")
        assert chunk is not None
        _expect(chunk.document_id == doc_uuid, f"Chunk {chunk.id} document_id mismatch")
        _expect(chunk.page == item["page"], f"Chunk {chunk.id} page mismatch")
        _expect(
            chunk.embedding is not None and len(chunk.embedding) == EMBEDDING_DIM,
            f"Chunk {chunk.id} missing {EMBEDDING_DIM}-dim embedding",
        )


# Chạy trọn luồng: /health -> Auth JWT -> Collection -> Upload PDF -> Ingest -> Research -> Verify.
def run_smoke(base_url: str, req_timeout: float, job_timeout: float, poll_s: float) -> None:
    run_id = uuid.uuid4().hex[:10]
    email, password = f"smoke-{run_id}@example.com", secrets.token_urlsafe(18)
    filename = f"chinh-sach-truy-cap-{run_id}.pdf"
    question = (
        "Chính sách bắt buộc xoay vòng khóa truy cập dịch vụ tối đa bao nhiêu ngày "
        "và thu hồi trong bao lâu khi phát hiện rò rỉ?"
    )

    with httpx.Client(base_url=base_url, timeout=req_timeout) as client:
        print(f"[1/6] Checking {base_url}/health & auth guard...")
        health = client.get("/health")
        _expect(health.status_code == 200 and health.json().get("status") == "ok", "/health failed")
        _expect(bool(health.headers.get("X-Request-ID")), "Missing X-Request-ID header")
        _expect(client.get("/v1/collections").status_code == 401, "Expected 401 without JWT")

        print(f"[2/6] Registering & signing in ({email})...")
        reg = client.post("/v1/auth/register", json={"email": email, "password": password})
        _expect(reg.status_code == 201, f"Register failed ({reg.status_code}): {reg.text}")
        login = client.post("/v1/auth/login", json={"email": email, "password": password})
        _expect(login.status_code == 200, f"Login failed ({login.status_code}): {login.text}")
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        print("[3/6] Creating collection & uploading 2-page PDF...")
        col = client.post("/v1/collections", headers=headers, json={"name": f"Smoke {run_id}"})
        _expect(col.status_code == 201, f"Create collection failed: {col.text}")
        collection_id = col.json()["id"]
        up = client.post(
            f"/v1/collections/{collection_id}/documents",
            headers=headers,
            files={"file": (filename, _build_sample_pdf(run_id), "application/pdf")},
        )
        _expect(up.status_code == 202, f"Upload PDF failed ({up.status_code}): {up.text}")
        document_id = up.json()["id"]

        print(f"[4/6] Waiting for document {document_id} -> ready...")
        _poll_until(
            client, f"/v1/documents/{document_id}", headers, "ready", job_timeout, poll_s, "Ingest"
        )

        print("[5/6] Submitting research question & polling -> succeeded...")
        res_req = client.post(
            "/v1/research",
            headers=headers,
            json={"question": question, "collection_id": collection_id, "web_search": False},
        )
        _expect(res_req.status_code == 202, f"Create research failed: {res_req.text}")
        job_id = res_req.json()["job_id"]
        job = _poll_until(
            client, f"/v1/research/{job_id}", headers, "succeeded", job_timeout, poll_s, "Research"
        )

    print("[6/6] Validating report headings, steps, citations, and PostgreSQL chunks...")
    report = (job.get("report_markdown") or "").strip()
    _expect(bool(report) and report != CANONICAL_NO_EVIDENCE_REPORT, "Unexpected empty/abstention")
    positions = [report.find(f"## {h}") for h in REPORT_HEADINGS]
    _expect(all(p >= 0 for p in positions) and positions == sorted(positions), "Bad headings")
    steps = [(s.get("name"), s.get("status")) for s in (job.get("steps") or [])]
    expected_steps = [
        ("plan", "done"),
        ("retrieve", "done"),
        ("extract", "done"),
        ("write", "done"),
        ("verify_citations", "done"),
    ]
    _expect(steps == expected_steps, f"Unexpected steps: {steps!r}")
    citations = job.get("citations") or []
    _expect(len(citations) >= 1, "Expected at least one citation")
    for c in citations:
        _expect(c.get("document_id") == document_id and c.get("filename") == filename, "Bad doc")
        _expect(c.get("page") in (1, 2) and c.get("marker") in report, f"Bad citation: {c!r}")
    _verify_chunks_in_db(document_id, citations)
    print(f"SMOKE PASS: doc={document_id} job={job_id} citations={len(citations)} steps=5")


def main() -> int:
    p = argparse.ArgumentParser(description="Run ERA backend end-to-end smoke test.")
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--request-timeout", type=float, default=30.0)
    p.add_argument("--job-timeout", type=float, default=180.0)
    p.add_argument("--poll-interval", type=float, default=2.0)
    a = p.parse_args()
    try:
        run_smoke(a.base_url.rstrip("/"), a.request_timeout, a.job_timeout, a.poll_interval)
    except Exception as exc:
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
