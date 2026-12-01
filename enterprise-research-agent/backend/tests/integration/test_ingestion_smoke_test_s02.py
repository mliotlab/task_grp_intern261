"""S2-09 end-to-end ingestion smoke test.

Run from backend/ after starting Docker Compose:
    ERA_SMOKE_EMAIL=... ERA_SMOKE_PASSWORD=... \
    DATABASE_URL=postgresql+psycopg://era:era@localhost:5432/era \
    REDIS_URL=redis://localhost:6379/0 \
    python scripts/s2_09_ingestion_smoke.py

The script generates a small PDF fixture locally, uploads it through the API,
waits for the real RQ ingestion worker, and verifies PostgreSQL persistence.
It does not use or commit the NIST corpus.
"""

from __future__ import annotations

import argparse
import math
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pymupdf
from redis import Redis
from rq.job import Job
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.models import Chunk, Document, DocumentStatus


def create_test_pdf(path: Path, marker: str) -> int:
    """Create a two-page, text-based PDF with unique page markers."""
    pdf = pymupdf.open()
    try:
        for page_number in (1, 2):
            page = pdf.new_page()
            for row in range(18):
                text = (
                    f"{marker} PAGE={page_number} ROW={row:02d}: "
                    "This page verifies PDF text extraction, chunk persistence, "
                    "embedding generation, and source metadata preservation."
                )
                page.insert_text(
                    (54, 60 + row * 28),
                    text,
                    fontsize=9,
                )
        pdf.save(path)
        return pdf.page_count
    finally:
        pdf.close()


def expect_json(
    response: httpx.Response,
    expected_status: int,
    operation: str,
) -> dict[str, Any]:
    if response.status_code != expected_status:
        raise RuntimeError(
            f"{operation}: expected HTTP {expected_status}, "
            f"got {response.status_code}: {response.text[:1000]}"
        )
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"{operation}: expected a JSON object.")
    return payload


def rq_status(job: Job) -> str:
    status = job.get_status(refresh=True)
    return str(getattr(status, "value", status)).lower()


def wait_for_document(
    client: httpx.Client,
    headers: dict[str, str],
    document_id: str,
    timeout_seconds: int,
    poll_seconds: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        response = client.get(
            f"/v1/documents/{document_id}",
            headers=headers,
        )
        document = expect_json(response, 200, "Get document")
        status = str(document.get("status", "")).lower()

        if status == "ready":
            return document
        if status == "failed":
            raise RuntimeError(
                f"Ingestion failed: {document.get('error') or 'no error detail'}"
            )

        print(f"[WAIT] document status={status or 'unknown'}")
        time.sleep(poll_seconds)

    raise TimeoutError(
        f"Document {document_id} did not reach READY within "
        f"{timeout_seconds}s. Check worker-ingestion logs."
    )


def wait_for_rq_job(
    job: Job,
    timeout_seconds: int = 20,
) -> str:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        status = rq_status(job)
        if status == "finished":
            return status
        if status == "failed":
            raise RuntimeError(f"RQ ingestion job failed: {job.exc_info or 'no details'}")
        time.sleep(0.5)
    raise TimeoutError(f"Document is READY but RQ job status is {rq_status(job)}.")


def verify_postgres(
    document_id: str,
    expected_pages: int,
    marker: str,
    embedding_dim: int,
) -> tuple[int, list[int]]:
    """Verify READY state, persisted chunks, vectors, and page metadata."""
    document_uuid = uuid.UUID(document_id)

    with get_sessionmaker()() as db:
        document = db.get(Document, document_uuid)
        if document is None:
            raise RuntimeError("Document record was not found in PostgreSQL.")
        if document.status != DocumentStatus.READY:
            raise RuntimeError(
                f"Expected DocumentStatus.READY, got {document.status!r}."
            )
        if document.error:
            raise RuntimeError(f"READY document contains an error: {document.error}")

        chunks = db.scalars(
            select(Chunk)
            .where(Chunk.document_id == document_uuid)
            .order_by(Chunk.ordinal)
        ).all()

        if not chunks:
            raise RuntimeError("No chunks were persisted in PostgreSQL.")

        ordinals = [chunk.ordinal for chunk in chunks]
        if len(ordinals) != len(set(ordinals)):
            raise RuntimeError("Duplicate chunk ordinals were found.")

        pages: set[int] = set()
        all_text: list[str] = []
        for chunk in chunks:
            if not chunk.text or not chunk.text.strip():
                raise RuntimeError(f"Chunk {chunk.id} has empty text.")
            if chunk.page is None:
                raise RuntimeError(f"Chunk {chunk.id} is missing page metadata.")
            pages.add(int(chunk.page))
            all_text.append(chunk.text)

            if chunk.embedding is None:
                raise RuntimeError(f"Chunk {chunk.id} has no embedding.")
            vector = [float(value) for value in chunk.embedding]
            if len(vector) != embedding_dim:
                raise RuntimeError(
                    f"Chunk {chunk.id}: expected {embedding_dim} dimensions, "
                    f"got {len(vector)}."
                )
            if not all(math.isfinite(value) for value in vector):
                raise RuntimeError(f"Chunk {chunk.id} has non-finite embedding values.")

        expected_page_set = set(range(1, expected_pages + 1))
        if pages != expected_page_set:
            raise RuntimeError(
                f"Page metadata mismatch: expected {sorted(expected_page_set)}, "
                f"got {sorted(pages)}."
            )

        combined_text = "\n".join(all_text)
        if marker not in combined_text:
            raise RuntimeError("The generated PDF marker was not found in saved chunks.")
        for page_number in expected_page_set:
            if not any(
                chunk.page == page_number and f"PAGE={page_number}" in chunk.text
                for chunk in chunks
            ):
                raise RuntimeError(
                    f"Page {page_number} marker was not preserved in its chunks."
                )

        return len(chunks), sorted(pages)


def run_smoke_test(args: argparse.Namespace) -> None:
    email = os.getenv("ERA_SMOKE_EMAIL")
    password = os.getenv("ERA_SMOKE_PASSWORD")
    if not email or not password:
        raise RuntimeError(
            "Set ERA_SMOKE_EMAIL and ERA_SMOKE_PASSWORD to an existing test account."
        )

    settings = get_settings()
    run_id = uuid.uuid4().hex[:12]
    marker = f"S2-09-{run_id}"
    filename = f"s2-09-{run_id}.pdf"
    redis_client = Redis.from_url(settings.redis_url)

    try:
        with httpx.Client(
            base_url=args.api_url.rstrip("/"),
            timeout=20.0,
        ) as client:
            health = expect_json(client.get("/health"), 200, "API health")
            print(f"[API] health={health.get('status', 'ok')}")

            login = expect_json(
                client.post(
                    "/v1/auth/login",
                    json={"email": email, "password": password},
                ),
                200,
                "Login",
            )
            token = login.get("access_token")
            if not token:
                raise RuntimeError("Login response does not contain access_token.")
            headers = {"Authorization": f"Bearer {token}"}
            print("[API] authentication=OK")

            collection = expect_json(
                client.post(
                    "/v1/collections",
                    headers=headers,
                    json={
                        "name": f"S2-09 Smoke {run_id}",
                        "description": "Temporary collection created by the ingestion smoke test.",
                    },
                ),
                201,
                "Create smoke-test collection",
            )
            collection_id = str(collection["id"])
            print(f"[API] collection_id={collection_id}")

            with tempfile.TemporaryDirectory(prefix="era-s2-09-") as temp_dir:
                pdf_path = Path(temp_dir) / filename
                page_count = create_test_pdf(pdf_path, marker)

                with pdf_path.open("rb") as pdf_file:
                    uploaded = expect_json(
                        client.post(
                            f"/v1/collections/{collection_id}/documents",
                            headers=headers,
                            files={"file": (filename, pdf_file, "application/pdf")},
                        ),
                        202,
                        "Upload PDF",
                    )

                document_id = str(uploaded["id"])
                if str(uploaded.get("collection_id")) != collection_id:
                    raise RuntimeError("Uploaded document belongs to an unexpected collection.")
                print(f"[UPLOAD] document_id={document_id}")
                print(f"[UPLOAD] initial_status={uploaded.get('status')}")

                # API upload uses document.id as the RQ job ID and enqueues
                # workers.ingestion.tasks.process_document on queue "ingestion".
                job = Job.fetch(document_id, connection=redis_client)
                if job.origin != "ingestion":
                    raise RuntimeError(f"Expected RQ queue 'ingestion', got {job.origin!r}.")
                if not str(job.func_name).endswith("process_document"):
                    raise RuntimeError(f"Unexpected RQ function: {job.func_name!r}.")
                print(f"[RQ] job_id={job.id}; queue={job.origin}; function={job.func_name}")

                wait_for_document(
                    client,
                    headers,
                    document_id,
                    args.timeout_seconds,
                    args.poll_seconds,
                )
                final_job_status = wait_for_rq_job(job)
                print(f"[RQ] final_status={final_job_status}")

            chunk_count, pages = verify_postgres(
                document_id=document_id,
                expected_pages=page_count,
                marker=marker,
                embedding_dim=settings.embedding_dim,
            )

        print("\n========== S2-09 INGESTION SMOKE: PASS ==========")
        print(f"Document ID       : {document_id}")
        print(f"Collection ID     : {collection_id}")
        print(f"RQ queue          : ingestion")
        print(f"Document status   : ready")
        print(f"Chunks persisted  : {chunk_count}")
        print(f"Embeddings saved  : {chunk_count}")
        print(f"Embedding dimension: {settings.embedding_dim}")
        print(f"Pages preserved   : {pages}")
        print("PDF fixture       : generated temporarily; not added to repository")
        print("=================================================")
        print("[INFO] The uploaded document and collection remain in the dev database as evidence.")
    finally:
        redis_client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="S2-09 end-to-end ingestion smoke test.")
    parser.add_argument(
        "--api-url",
        default=os.getenv("ERA_API_URL", "http://localhost:8000"),
    )
    parser.add_argument("--timeout-seconds", type=int, default=600)
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()

    try:
        run_smoke_test(args)
    except Exception as exc:
        print(f"\n========== S2-09 INGESTION SMOKE: FAIL ==========")
        print(f"{type(exc).__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
