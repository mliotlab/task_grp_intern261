"""ERA-33 / S2-02 integration tests: collections, PDF upload, queue handoff & document status."""

# ruff: noqa: S107 - test-only default password

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import app.api.v1.documents as documents_router
from app.api.upload import DOCX_MIME
from app.core.config import get_settings
from app.core.security import create_access_token
from app.models import Collection, Document, DocumentStatus, User

pytestmark = pytest.mark.integration


def _make_pdf(text: str = "NIST SP 800 sample PDF page") -> bytes:
    pdf = pymupdf.open()
    try:
        page = pdf.new_page()
        page.insert_text((72, 72), text)
        return pdf.tobytes()
    finally:
        pdf.close()


def _register_and_login(
    client: TestClient,
    email: str,
    password: str = "S3cure-pass-123",
) -> tuple[str, dict[str, str]]:
    reg = client.post("/v1/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201, reg.text
    user_id = reg.json()["id"]
    login = client.post("/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return user_id, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def upload_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect upload_dir to an isolated tmp_path and capture all enqueue() calls."""
    real = get_settings()
    test_settings = SimpleNamespace(
        upload_dir=tmp_path / "uploads",
        max_upload_mb=real.max_upload_mb,
    )
    monkeypatch.setattr(documents_router, "get_settings", lambda: test_settings)

    enqueued: list[dict[str, Any]] = []

    def fake_enqueue(
        queue: str,
        func: Any,
        *args: Any,
        job_id: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> str:
        enqueued.append(
            {
                "queue": queue,
                "func": func,
                "args": args,
                "job_id": job_id,
                "meta": meta,
            }
        )
        return job_id or "fake-job"

    monkeypatch.setattr(documents_router, "enqueue", fake_enqueue)
    return SimpleNamespace(
        upload_dir=test_settings.upload_dir, enqueued=enqueued, settings=test_settings
    )


def _assert_era8_error(resp: Any, expected_status: int, expected_code: str) -> dict[str, Any]:
    assert resp.status_code == expected_status, resp.text
    body = resp.json()
    assert set(body.keys()) == {"error"}
    err = body["error"]
    assert err["code"] == expected_code
    assert isinstance(err["message"], str) and err["message"]
    assert err["request_id"] == resp.headers["X-Request-ID"]
    return err


# ---------------------------------------------------------------------------
# 1. Authentication & deleted/missing user checks
# ---------------------------------------------------------------------------


def test_all_five_endpoints_reject_invalid_expired_and_deleted_users(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
) -> None:
    user_id, _ = _register_and_login(db_client, "ghost@example.com")
    deleted_user_token = create_access_token(user_id)
    expired_token = create_access_token(user_id, expires_minutes=-5)

    # Remove the user from PostgreSQL while their JWT signature is still valid.
    with Session(migrated_engine) as db:
        db.execute(delete(User).where(User.id == uuid.UUID(user_id)))
        db.commit()

    random_id = uuid.uuid4()
    pdf_bytes = _make_pdf("auth check")

    bad_cases = [
        ("missing", {}),
        ("malformed", {"Authorization": "Bearer not-a-jwt"}),
        ("expired", {"Authorization": f"Bearer {expired_token}"}),
        ("deleted_user", {"Authorization": f"Bearer {deleted_user_token}"}),
    ]
    for _label, headers in bad_cases:
        for resp in (
            db_client.post("/v1/collections", json={"name": "Col"}, headers=headers),
            db_client.get("/v1/collections", headers=headers),
            db_client.post(
                f"/v1/collections/{random_id}/documents",
                files={"file": ("doc.pdf", pdf_bytes, "application/pdf")},
                headers=headers,
            ),
            db_client.get(f"/v1/collections/{random_id}/documents", headers=headers),
            db_client.get(f"/v1/documents/{random_id}", headers=headers),
        ):
            _assert_era8_error(resp, 401, "unauthorized")
    assert upload_env.enqueued == []


# ---------------------------------------------------------------------------
# 2. Collections: create, list, document_count, and deterministic pagination
# ---------------------------------------------------------------------------


def test_collections_create_count_and_stable_pagination(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
) -> None:
    user_id, headers = _register_and_login(db_client, "alice@example.com")

    blank = db_client.post("/v1/collections", json={"name": "   "}, headers=headers)
    _assert_era8_error(blank, 422, "validation_error")

    created = db_client.post(
        "/v1/collections",
        json={"name": "  NIST Corpus  ", "description": "  Security guides  "},
        headers=headers,
    )
    assert created.status_code == 201
    col1 = created.json()
    assert col1["name"] == "NIST Corpus"
    assert col1["description"] == "Security guides"
    assert col1["document_count"] == 0

    # Seed two more collections with identical created_at to verify deterministic tie-breaking.
    fixed_ts = datetime(2026, 11, 20, 10, 0, 0, tzinfo=UTC)
    id_low = uuid.UUID("00000000-0000-0000-0000-000000000001")
    id_high = uuid.UUID("00000000-0000-0000-0000-000000000002")
    with Session(migrated_engine) as db:
        db.add_all(
            [
                Collection(
                    id=id_low, owner_id=uuid.UUID(user_id), name="Tie Low", created_at=fixed_ts
                ),
                Collection(
                    id=id_high, owner_id=uuid.UUID(user_id), name="Tie High", created_at=fixed_ts
                ),
            ]
        )
        db.commit()

    # Upload 2 distinct PDFs to col1 so document_count becomes 2.
    for idx in (1, 2):
        up = db_client.post(
            f"/v1/collections/{col1['id']}/documents",
            files={"file": (f"f{idx}.pdf", _make_pdf(f"doc {idx}"), "application/pdf")},
            headers=headers,
        )
        assert up.status_code == 202

    page1 = db_client.get("/v1/collections?limit=2&offset=0", headers=headers).json()
    page2 = db_client.get("/v1/collections?limit=2&offset=2", headers=headers).json()

    assert page1["total"] == 3
    assert page2["total"] == 3
    assert [item["id"] for item in page1["items"]] == [col1["id"], str(id_high)]
    assert [item["id"] for item in page2["items"]] == [str(id_low)]
    assert page1["items"][0]["document_count"] == 2
    assert page1["items"][1]["document_count"] == 0


# ---------------------------------------------------------------------------
# 3. Cross-user data isolation (FR-07)
# ---------------------------------------------------------------------------


def test_users_cannot_see_or_access_each_others_collections_or_documents(
    db_client: TestClient,
    upload_env: Any,
) -> None:
    _, alice_headers = _register_and_login(db_client, "alice.iso@example.com")
    _, bob_headers = _register_and_login(db_client, "bob.iso@example.com")

    alice_col = db_client.post(
        "/v1/collections", json={"name": "Alice Private"}, headers=alice_headers
    ).json()
    alice_doc = db_client.post(
        f"/v1/collections/{alice_col['id']}/documents",
        files={"file": ("secret.pdf", _make_pdf("classified"), "application/pdf")},
        headers=alice_headers,
    ).json()

    # Bob's collection list is empty.
    bob_list = db_client.get("/v1/collections", headers=bob_headers).json()
    assert bob_list["total"] == 0
    assert bob_list["items"] == []

    # Bob gets 404 (never 403) on upload, list documents, and get document of Alice's resources.
    enqueued_before = len(upload_env.enqueued)
    _assert_era8_error(
        db_client.post(
            f"/v1/collections/{alice_col['id']}/documents",
            files={"file": ("intrude.pdf", _make_pdf("intrude"), "application/pdf")},
            headers=bob_headers,
        ),
        404,
        "not_found",
    )
    _assert_era8_error(
        db_client.get(f"/v1/collections/{alice_col['id']}/documents", headers=bob_headers),
        404,
        "not_found",
    )
    _assert_era8_error(
        db_client.get(f"/v1/documents/{alice_doc['id']}", headers=bob_headers),
        404,
        "not_found",
    )
    # Non-existent UUIDs also return the exact same 404 shape.
    _assert_era8_error(
        db_client.get(f"/v1/documents/{uuid.uuid4()}", headers=bob_headers),
        404,
        "not_found",
    )
    assert len(upload_env.enqueued) == enqueued_before


# ---------------------------------------------------------------------------
# 4. Upload validation, metadata persistence, UUID storage & commit-before-enqueue
# ---------------------------------------------------------------------------


def test_upload_valid_pdf_persists_metadata_uuid_path_and_commits_before_enqueue(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, headers = _register_and_login(db_client, "uploader@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Uploads"}, headers=headers).json()[
        "id"
    ]

    pdf_bytes = _make_pdf("Committed before enqueue check")
    expected_sha = hashlib.sha256(pdf_bytes).hexdigest()

    observed_in_db_at_enqueue: list[DocumentStatus] = []

    def check_commit_then_enqueue(
        queue: str,
        func: Any,
        *args: Any,
        job_id: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> str:
        # Open an independent session to prove the transaction was ALREADY committed!
        with Session(migrated_engine) as check_db:
            row = check_db.get(Document, uuid.UUID(args[0]))
            assert row is not None, "Document row must be committed before enqueue()"
            assert Path(row.storage_path).is_file(), "PDF file must exist on disk before enqueue()"
            observed_in_db_at_enqueue.append(row.status)

        upload_env.enqueued.append(
            {
                "queue": queue,
                "func": func,
                "args": args,
                "job_id": job_id,
                "meta": meta,
            }
        )
        return job_id or ""

    monkeypatch.setattr(documents_router, "enqueue", check_commit_then_enqueue)
    request_id = "era-83a-upload-test"
    resp = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": (r"..\..\evil_folder\My Report.PDF", pdf_bytes, "application/pdf")},
        headers={
            **headers,
            "X-Request-ID": request_id,
        },
    )
    assert resp.status_code == 202, resp.text
    out = resp.json()
    assert out["filename"] == "My Report.pdf"
    assert out["size_bytes"] == len(pdf_bytes)
    assert out["status"] == "queued"
    assert out["error"] is None
    assert "storage_path" not in out
    assert "sha256" not in out

    assert observed_in_db_at_enqueue == [DocumentStatus.QUEUED]
    assert len(upload_env.enqueued) == 1
    job_call = upload_env.enqueued[0]
    assert job_call["queue"] == "ingestion"
    assert job_call["func"] == "workers.ingestion.tasks.process_document"
    assert job_call["args"] == (out["id"],)
    assert job_call["job_id"] == out["id"]

    with Session(migrated_engine) as db:
        stored = db.get(Document, uuid.UUID(out["id"]))
        assert stored is not None
        assert str(stored.owner_id) == user_id
        assert str(stored.collection_id) == col_id
        assert stored.content_type == "application/pdf"
        assert stored.sha256 == expected_sha
        assert Path(stored.storage_path).is_absolute()
        assert stored.storage_path.endswith(f"{out['id']}.pdf")
        assert "My Report" not in stored.storage_path
        assert Path(stored.storage_path).read_bytes() == pdf_bytes
    assert job_call["queue"] == "ingestion"
    assert job_call["func"] == "workers.ingestion.tasks.process_document"
    assert job_call["args"] == (out["id"],)
    assert job_call["job_id"] == out["id"]
    assert job_call["meta"] == {"request_id": request_id}
    assert resp.headers["X-Request-ID"] == request_id


def test_upload_rejects_empty_invalid_and_oversized_files(
    db_client: TestClient,
    upload_env: Any,
) -> None:
    _, headers = _register_and_login(db_client, "validator@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Validation"}, headers=headers).json()[
        "id"
    ]

    # Empty file -> 422
    _assert_era8_error(
        db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("empty.pdf", b"", "application/pdf")},
            headers=headers,
        ),
        422,
        "validation_error",
    )

    # Wrong extension -> 415
    _assert_era8_error(
        db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("notes.docx", _make_pdf("valid bytes wrong ext"), "application/pdf")},
            headers=headers,
        ),
        415,
        "unsupported_media_type",
    )

    # Wrong MIME -> 415
    _assert_era8_error(
        db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("doc.pdf", _make_pdf("valid bytes wrong mime"), "text/plain")},
            headers=headers,
        ),
        415,
        "unsupported_media_type",
    )

    # Fake PDF content -> 415
    _assert_era8_error(
        db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("spoof.pdf", b"%PDF-1.4\nthis is not a real pdf", "application/pdf")},
            headers=headers,
        ),
        415,
        "unsupported_media_type",
    )

    # Oversized file -> 413
    upload_env.settings.max_upload_mb = 1
    big_bytes = b"%PDF-1.4\n" + (b"x" * (1024 * 1024 + 64))
    _assert_era8_error(
        db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("huge.pdf", big_bytes, "application/pdf")},
            headers=headers,
        ),
        413,
        "payload_too_large",
    )

    assert upload_env.enqueued == []
    if upload_env.upload_dir.exists():
        assert list(upload_env.upload_dir.iterdir()) == []


# ---------------------------------------------------------------------------
# 5. Idempotency, failed document re-upload safety, and concurrent IntegrityError
# ---------------------------------------------------------------------------


def test_duplicate_upload_is_idempotent_and_does_not_reenqueue_failed_row(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
) -> None:
    _, headers = _register_and_login(db_client, "idem@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Idem"}, headers=headers).json()["id"]
    pdf_bytes = _make_pdf("Idempotent document content")

    first = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": ("first.pdf", pdf_bytes, "application/pdf")},
        headers=headers,
    )
    assert first.status_code == 202
    doc_id = first.json()["id"]

    # Second upload with identical content (even under a different filename) returns same doc.
    second = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": ("renamed_copy.pdf", pdf_bytes, "application/pdf")},
        headers=headers,
    )
    assert second.status_code == 202
    assert second.json()["id"] == doc_id
    assert len(upload_env.enqueued) == 1
    assert len(list(upload_env.upload_dir.iterdir())) == 1

    # Simulate worker marking FAILED before RQ retries; re-uploading must NOT enqueue duplicate job.
    with Session(migrated_engine) as db:
        row = db.get(Document, uuid.UUID(doc_id))
        assert row is not None
        row.status = DocumentStatus.FAILED
        row.error = "Temporary upstream error"
        db.commit()

    third = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": ("retry_attempt.pdf", pdf_bytes, "application/pdf")},
        headers=headers,
    )
    assert third.status_code == 202
    assert third.json()["id"] == doc_id
    assert third.json()["status"] == "failed"
    assert len(upload_env.enqueued) == 1


def test_concurrent_duplicate_upload_integrity_error_returns_winner_and_cleans_loser_file(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, headers = _register_and_login(db_client, "race@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Race"}, headers=headers).json()["id"]
    pdf_bytes = _make_pdf("Concurrent upload payload")
    sha = hashlib.sha256(pdf_bytes).hexdigest()

    winner_id = uuid.uuid4()
    real_promote = documents_router.promote_staged_file

    def promote_with_concurrent_winner(
        temp_path: Path, upload_dir: Path, doc_id: uuid.UUID
    ) -> Path:
        dest = real_promote(temp_path, upload_dir, doc_id)
        # Simulate another worker/request committing the exact same (collection_id, sha256)
        # right after our initial SELECT check and right before our db.commit()!
        with Session(migrated_engine) as other_db:
            winner_file = upload_dir / f"{winner_id}.pdf"
            winner_file.write_bytes(pdf_bytes)
            other_db.add(
                Document(
                    id=winner_id,
                    owner_id=uuid.UUID(user_id),
                    collection_id=uuid.UUID(col_id),
                    filename="winner.pdf",
                    content_type="application/pdf",
                    size_bytes=len(pdf_bytes),
                    sha256=sha,
                    storage_path=winner_file.as_posix(),
                    status=DocumentStatus.QUEUED,
                )
            )
            other_db.commit()
        return dest

    monkeypatch.setattr(documents_router, "promote_staged_file", promote_with_concurrent_winner)

    resp = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": ("loser.pdf", pdf_bytes, "application/pdf")},
        headers=headers,
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["id"] == str(winner_id)
    assert resp.json()["filename"] == "winner.pdf"
    # Loser must NOT enqueue a duplicate job and must delete its promoted file!
    assert upload_env.enqueued == []
    stored_files = [p.name for p in upload_env.upload_dir.iterdir()]
    assert stored_files == [f"{winner_id}.pdf"]


# ---------------------------------------------------------------------------
# 6. Storage, DB, and Queue failure handling
# ---------------------------------------------------------------------------


def test_storage_and_db_failures_clean_up_files_and_queue_failure_keeps_queued(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, headers = _register_and_login(db_client, "failures@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Failures"}, headers=headers).json()[
        "id"
    ]

    # Case A: Storage OSError during promote -> 500, 0 DB rows, 0 files, 0 enqueue
    def fail_promote(temp_path: Path, upload_dir: Path, doc_id: uuid.UUID) -> Path:
        raise OSError("/internal/secret/mount disk full")

    monkeypatch.setattr(documents_router, "promote_staged_file", fail_promote)
    err_storage = _assert_era8_error(
        db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("a.pdf", _make_pdf("case A"), "application/pdf")},
            headers=headers,
        ),
        500,
        "internal_error",
    )
    assert "/internal/secret" not in err_storage["message"]
    assert list(upload_env.upload_dir.iterdir()) == []
    monkeypatch.undo()
    # Re-apply upload_env patches after undo:
    monkeypatch.setattr(documents_router, "get_settings", lambda: upload_env.settings)

    # Case B: Database OperationalError on commit -> 500, promoted file cleaned up!
    real_get_db = db_client.app.dependency_overrides[documents_router.get_db]  # type: ignore[attr-defined]

    def broken_commit_db():  # type: ignore[no-untyped-def]
        for session in real_get_db():
            orig_commit = session.commit

            def fail_commit() -> None:
                raise OperationalError("INSERT", {}, Exception("pg secret host error"))

            session.commit = fail_commit  # type: ignore[method-assign]
            try:
                yield session
            finally:
                session.commit = orig_commit  # type: ignore[method-assign]

    db_client.app.dependency_overrides[documents_router.get_db] = broken_commit_db  # type: ignore[attr-defined]
    try:
        err_db = _assert_era8_error(
            db_client.post(
                f"/v1/collections/{col_id}/documents",
                files={"file": ("b.pdf", _make_pdf("case B"), "application/pdf")},
                headers=headers,
            ),
            500,
            "internal_error",
        )
        assert "pg secret" not in err_db["message"]
        assert list(upload_env.upload_dir.iterdir()) == []
    finally:
        db_client.app.dependency_overrides[documents_router.get_db] = real_get_db  # type: ignore[attr-defined]

    # Case C: Redis enqueue raises exception -> per DESIGN.md §4.1 keep status=queued & return 202
    def fail_enqueue(*args: Any, **kwargs: Any) -> str:
        raise ConnectionError("redis://:super-secret@redis:6379/0 timed out")

    monkeypatch.setattr(documents_router, "enqueue", fail_enqueue)
    resp_q = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": ("c.pdf", _make_pdf("case C"), "application/pdf")},
        headers=headers,
    )
    assert resp_q.status_code == 202, resp_q.text
    assert resp_q.json()["status"] == "queued"
    assert "super-secret" not in resp_q.text

    with Session(migrated_engine) as db:
        doc_c = db.get(Document, uuid.UUID(resp_q.json()["id"]))
        assert doc_c is not None
        assert doc_c.status == DocumentStatus.QUEUED
        assert Path(doc_c.storage_path).is_file()


def test_dedupe_db_error_cleans_temp_file_and_ambiguous_commit_preserves_pdf(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
) -> None:
    _, headers = _register_and_login(db_client, "consistency@example.com")
    col_resp = db_client.post("/v1/collections", json={"name": "Consistency"}, headers=headers)
    col_id = col_resp.json()["id"]
    real_get_db = db_client.app.dependency_overrides[documents_router.get_db]  # type: ignore[attr-defined]

    # Case 1 (3.2): Deduplication SELECT raises OperationalError -> 500 & temp file removed!
    def fail_dedupe_scalar_db():  # type: ignore[no-untyped-def]
        gen = real_get_db()
        session = next(gen)
        orig_scalar = session.scalar
        scalar_calls = 0

        def flaky_scalar(*args: Any, **kwargs: Any) -> Any:
            nonlocal scalar_calls
            scalar_calls += 1
            # Call 1 is _require_owned_collection; Call 2 is the dedupe SELECT after staging.
            if scalar_calls == 2:
                raise OperationalError("SELECT", {}, Exception("dedupe connection lost"))
            return orig_scalar(*args, **kwargs)

        session.scalar = flaky_scalar  # type: ignore[method-assign]
        try:
            yield session
        finally:
            session.scalar = orig_scalar  # type: ignore[method-assign]
            gen.close()

    db_client.app.dependency_overrides[documents_router.get_db] = fail_dedupe_scalar_db  # type: ignore[attr-defined]
    try:
        _assert_era8_error(
            db_client.post(
                f"/v1/collections/{col_id}/documents",
                files={"file": ("dedupe_err.pdf", _make_pdf("dedupe fail"), "application/pdf")},
                headers=headers,
            ),
            500,
            "internal_error",
        )
        assert list(upload_env.upload_dir.iterdir()) == []
        assert upload_env.enqueued == []
    finally:
        db_client.app.dependency_overrides[documents_router.get_db] = real_get_db  # type: ignore[attr-defined]

    # Case 2 (3.1a): DB actually commits on server, then raises transport error on reply
    # -> API recovers the committed row, preserves <doc_id>.pdf, enqueues, and returns 202!
    def commit_succeeds_then_drops_reply():  # type: ignore[no-untyped-def]
        gen = real_get_db()
        session = next(gen)
        orig_commit = session.commit

        def commit_then_fail() -> None:
            orig_commit()
            raise OperationalError("COMMIT", {}, Exception("network ACK lost after commit"))

        session.commit = commit_then_fail  # type: ignore[method-assign]
        try:
            yield session
        finally:
            session.commit = orig_commit  # type: ignore[method-assign]
            gen.close()

    db_client.app.dependency_overrides[documents_router.get_db] = commit_succeeds_then_drops_reply  # type: ignore[attr-defined]
    try:
        recovered = db_client.post(
            f"/v1/collections/{col_id}/documents",
            files={"file": ("ack_lost.pdf", _make_pdf("committed before drop"), "application/pdf")},
            headers=headers,
        )
        assert recovered.status_code == 202, recovered.text
        rec_id = recovered.json()["id"]
        assert (upload_env.upload_dir / f"{rec_id}.pdf").is_file()
        assert len(upload_env.enqueued) == 1
        assert upload_env.enqueued[0]["job_id"] == rec_id
    finally:
        db_client.app.dependency_overrides[documents_router.get_db] = real_get_db  # type: ignore[attr-defined]

    # Case 3 (3.1b): Commit fails AND verification db.get ALSO fails (outcome truly unknown)
    # -> returns 500, cleans up any .tmp-* file, and PRESERVES <doc_id>.pdf!
    def commit_and_verify_both_unreachable():  # type: ignore[no-untyped-def]
        gen = real_get_db()
        session = next(gen)
        orig_commit = session.commit
        orig_get = session.get
        commit_failed = False

        def fail_commit() -> None:
            nonlocal commit_failed
            commit_failed = True
            raise OperationalError("COMMIT", {}, Exception("postgres down during commit"))

        def fail_verify_get(entity: Any, ident: Any, **kwargs: Any) -> Any:
            if commit_failed and entity is Document:
                raise OperationalError("SELECT", {}, Exception("postgres still unreachable"))
            return orig_get(entity, ident, **kwargs)

        session.commit = fail_commit  # type: ignore[method-assign]
        session.get = fail_verify_get  # type: ignore[method-assign]
        try:
            yield session
        finally:
            session.commit = orig_commit  # type: ignore[method-assign]
            session.get = orig_get  # type: ignore[method-assign]
            gen.close()

    db_client.app.dependency_overrides[documents_router.get_db] = (  # type: ignore[attr-defined]
        commit_and_verify_both_unreachable
    )
    try:
        _assert_era8_error(
            db_client.post(
                f"/v1/collections/{col_id}/documents",
                files={"file": ("unknown.pdf", _make_pdf("unknown outcome"), "application/pdf")},
                headers=headers,
            ),
            500,
            "internal_error",
        )
        names = [p.name for p in upload_env.upload_dir.iterdir()]
        assert not any(name.startswith(".tmp-") for name in names)
        # Both Case 2's committed file AND Case 3's preserved unknown-outcome file exist:
        assert len(names) == 2
    finally:
        db_client.app.dependency_overrides[documents_router.get_db] = real_get_db  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 7. Document listing pagination and all four statuses via GET /v1/documents/{id}
# ---------------------------------------------------------------------------


def test_list_documents_pagination_and_get_all_four_statuses(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
) -> None:
    user_id, headers = _register_and_login(db_client, "status@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Statuses"}, headers=headers).json()[
        "id"
    ]

    fixed_ts = datetime(2026, 11, 21, 12, 0, 0, tzinfo=UTC)
    statuses = [
        (uuid.UUID("00000000-0000-0000-0000-000000000011"), DocumentStatus.QUEUED, None),
        (uuid.UUID("00000000-0000-0000-0000-000000000012"), DocumentStatus.PROCESSING, None),
        (uuid.UUID("00000000-0000-0000-0000-000000000013"), DocumentStatus.READY, None),
        (uuid.UUID("00000000-0000-0000-0000-000000000014"), DocumentStatus.FAILED, "Corrupt page"),
    ]
    with Session(migrated_engine) as db:
        for idx, (doc_id, st, err) in enumerate(statuses):
            db.add(
                Document(
                    id=doc_id,
                    owner_id=uuid.UUID(user_id),
                    collection_id=uuid.UUID(col_id),
                    filename=f"doc-{idx}.pdf",
                    content_type="application/pdf",
                    size_bytes=128,
                    sha256=hashlib.sha256(f"sha-{idx}".encode()).hexdigest(),
                    storage_path=f"/internal/var/uploads/{doc_id}.pdf",
                    status=st,
                    error=err,
                    created_at=fixed_ts,
                )
            )
        db.commit()

    page_a = db_client.get(
        f"/v1/collections/{col_id}/documents?limit=2&offset=0", headers=headers
    ).json()
    page_b = db_client.get(
        f"/v1/collections/{col_id}/documents?limit=2&offset=2", headers=headers
    ).json()
    assert page_a["total"] == 4
    assert page_b["total"] == 4
    # Deterministic tie-breaking: created_at DESC, id DESC -> 14, 13, 12, 11
    assert [d["id"] for d in page_a["items"] + page_b["items"]] == [
        str(statuses[3][0]),
        str(statuses[2][0]),
        str(statuses[1][0]),
        str(statuses[0][0]),
    ]

    for doc_id, st, err in statuses:
        resp = db_client.get(f"/v1/documents/{doc_id}", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == st.value
        assert data["error"] == err
        assert "storage_path" not in data


def _make_docx(text: str = "Account management policy") -> bytes:
    buffer = io.BytesIO()
    document = docx.Document()
    document.add_heading("Policy", level=1)
    document.add_paragraph(text)
    document.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("filename", "mime", "stored_name", "content_type"),
    [
        ("Policy.DOCX", DOCX_MIME, "Policy.docx", DOCX_MIME),
        ("policy.docx", "application/octet-stream", "policy.docx", DOCX_MIME),
        ("runbook.md", "text/plain", "runbook.md", "text/markdown"),
    ],
)
def test_upload_docx_and_markdown_store_canonical_type_and_extension(
    db_client: TestClient,
    migrated_engine: Any,
    upload_env: Any,
    filename: str,
    mime: str,
    stored_name: str,
    content_type: str,
) -> None:
    _, headers = _register_and_login(db_client, "formats@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Formats"}, headers=headers).json()[
        "id"
    ]
    is_docx = filename.lower().endswith(".docx")
    content = _make_docx() if is_docx else b"# Runbook\nRestart the worker.\n"

    resp = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": (filename, content, mime)},
        headers=headers,
    )

    assert resp.status_code == 202, resp.text
    out = resp.json()
    assert (out["filename"], out["status"]) == (stored_name, "queued")
    assert [call["args"] for call in upload_env.enqueued] == [(out["id"],)]
    with Session(migrated_engine) as db:
        stored = db.get(Document, uuid.UUID(out["id"]))
        assert stored.content_type == content_type
        assert stored.storage_path.endswith(f"{out['id']}.{'docx' if is_docx else 'md'}")
        assert Path(stored.storage_path).read_bytes() == content

    again = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": (f"copy-{filename}", content, mime)},
        headers=headers,
    )
    assert (again.status_code, again.json()["id"]) == (202, out["id"])
    assert len(upload_env.enqueued) == 1


@pytest.mark.parametrize(
    ("filename", "content", "mime", "status_code", "code"),
    [
        ("spoof.docx", _make_pdf(), "application/octet-stream", 415, "unsupported_media_type"),
        ("blank.md", b"\n \n", "text/markdown", 422, "validation_error"),
        ("huge.md", b"#" * (1024 * 1024 + 1), "text/markdown", 413, "payload_too_large"),
    ],
)
def test_upload_rejects_invalid_docx_and_markdown(
    db_client: TestClient,
    upload_env: Any,
    filename: str,
    content: bytes,
    mime: str,
    status_code: int,
    code: str,
) -> None:
    _, headers = _register_and_login(db_client, "badformats@example.com")
    col_id = db_client.post("/v1/collections", json={"name": "Bad"}, headers=headers).json()["id"]
    upload_env.settings.max_upload_mb = 1

    resp = db_client.post(
        f"/v1/collections/{col_id}/documents",
        files={"file": (filename, content, mime)},
        headers=headers,
    )

    _assert_era8_error(resp, status_code, code)
    assert upload_env.enqueued == []
    if upload_env.upload_dir.exists():
        assert list(upload_env.upload_dir.iterdir()) == []
