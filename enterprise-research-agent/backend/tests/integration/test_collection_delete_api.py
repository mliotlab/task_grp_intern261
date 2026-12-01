from __future__ import annotations

import hashlib
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.api.v1.documents as documents_router
import app.api.v1.research as research_router
from app.core.config import get_settings
from app.models import Chunk, Collection, Document, DocumentStatus, ResearchJob
from app.models.document import EMBEDDING_DIM

pytestmark = pytest.mark.integration

QUESTION = "NIST SP 800-53 yêu cầu gì về quản lý tài khoản?"


@pytest.fixture
def uploads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    upload_dir = tmp_path / "uploads"
    settings = SimpleNamespace(upload_dir=upload_dir, max_upload_mb=get_settings().max_upload_mb)
    monkeypatch.setattr(documents_router, "get_settings", lambda: settings)

    def fake_enqueue(queue: str, func: Any, *args: Any, **kwargs: Any) -> str:
        return str(kwargs.get("job_id"))

    monkeypatch.setattr(documents_router, "enqueue", fake_enqueue)
    monkeypatch.setattr(research_router, "enqueue", fake_enqueue)
    return upload_dir


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    try:
        doc.new_page().insert_text((72, 72), text)
        return doc.tobytes()
    finally:
        doc.close()


def _login(client: TestClient, email: str) -> dict[str, str]:
    creds = {"email": email, "password": uuid.uuid4().hex}
    assert client.post("/v1/auth/register", json=creds).status_code == 201
    token = client.post("/v1/auth/login", json=creds).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _collection_with_content(
    client: TestClient, engine: Any, headers: dict[str, str], name: str
) -> dict[str, Any]:
    collection = client.post("/v1/collections", json={"name": name}, headers=headers).json()
    documents = [
        client.post(
            f"/v1/collections/{collection['id']}/documents",
            files={"file": (f"{name}-{i}.pdf", _pdf(f"{name} page {i}"), "application/pdf")},
            headers=headers,
        ).json()
        for i in range(2)
    ]
    job = client.post(
        "/v1/research",
        json={"question": QUESTION, "collection_id": collection["id"]},
        headers=headers,
    ).json()
    with Session(engine) as db:
        db.add(
            Chunk(
                document_id=uuid.UUID(documents[0]["id"]),
                ordinal=0,
                text=f"{name} passage",
                page=1,
                embedding=[0.01] * EMBEDDING_DIM,
            )
        )
        db.commit()
        files = [
            Path(path)
            for path in db.scalars(
                select(Document.storage_path).where(
                    Document.collection_id == uuid.UUID(collection["id"])
                )
            )
        ]
    assert len(files) == 2 and all(f.exists() for f in files)
    return {"id": collection["id"], "documents": documents, "job_id": job["job_id"], "files": files}


def _rows(engine: Any, collection_id: str) -> dict[str, int]:
    cid = uuid.UUID(collection_id)
    with Session(engine) as db:
        return {
            "collections": db.scalar(
                select(func.count()).select_from(Collection).where(Collection.id == cid)
            ),
            "documents": db.scalar(
                select(func.count()).select_from(Document).where(Document.collection_id == cid)
            ),
            "chunks": db.scalar(
                select(func.count())
                .select_from(Chunk)
                .join(Document, Document.id == Chunk.document_id)
                .where(Document.collection_id == cid)
            ),
            "research_jobs": db.scalar(
                select(func.count())
                .select_from(ResearchJob)
                .where(ResearchJob.collection_id == cid)
            ),
        }


def _error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code
    return resp.json()["error"]


def test_owner_deletes_collection_with_rows_and_files(
    db_client: TestClient, migrated_engine: Any, uploads: Path
) -> None:
    alice = _login(db_client, "alice@example.com")
    target = _collection_with_content(db_client, migrated_engine, alice, "target")
    keep = _collection_with_content(db_client, migrated_engine, alice, "keep")

    resp = db_client.delete(f"/v1/collections/{target['id']}", headers=alice)

    assert resp.status_code == 204, resp.text
    assert resp.content == b""
    assert _rows(migrated_engine, target["id"]) == {
        "collections": 0,
        "documents": 0,
        "chunks": 0,
        "research_jobs": 0,
    }
    assert not any(f.exists() for f in target["files"])
    assert _rows(migrated_engine, keep["id"]) == {
        "collections": 1,
        "documents": 2,
        "chunks": 1,
        "research_jobs": 1,
    }
    assert all(f.exists() for f in keep["files"])

    listed = db_client.get("/v1/collections", headers=alice).json()
    assert [c["id"] for c in listed["items"]] == [keep["id"]]
    document_id = target["documents"][0]["id"]
    _error(db_client.get(f"/v1/documents/{document_id}", headers=alice), 404, "not_found")
    _error(db_client.get(f"/v1/research/{target['job_id']}", headers=alice), 404, "not_found")


def test_other_user_gets_same_404_and_nothing_is_deleted(
    db_client: TestClient, migrated_engine: Any, uploads: Path
) -> None:
    alice = _login(db_client, "alice@example.com")
    bob = _login(db_client, "bob@example.com")
    target = _collection_with_content(db_client, migrated_engine, alice, "alice")

    foreign = db_client.delete(f"/v1/collections/{target['id']}", headers=bob)
    missing = db_client.delete(f"/v1/collections/{uuid.uuid4()}", headers=bob)

    assert _error(foreign, 404, "not_found")["message"] == "Collection not found"
    assert _error(missing, 404, "not_found")["message"] == "Collection not found"
    assert _rows(migrated_engine, target["id"]) == {
        "collections": 1,
        "documents": 2,
        "chunks": 1,
        "research_jobs": 1,
    }
    assert all(f.exists() for f in target["files"])


def test_second_delete_returns_404(
    db_client: TestClient, migrated_engine: Any, uploads: Path
) -> None:
    alice = _login(db_client, "alice@example.com")
    collection = db_client.post("/v1/collections", json={"name": "Empty"}, headers=alice).json()

    assert db_client.delete(f"/v1/collections/{collection['id']}", headers=alice).status_code == 204
    _error(db_client.delete(f"/v1/collections/{collection['id']}", headers=alice), 404, "not_found")


def test_missing_file_on_disk_does_not_block_delete(
    db_client: TestClient, migrated_engine: Any, uploads: Path
) -> None:
    alice = _login(db_client, "alice@example.com")
    target = _collection_with_content(db_client, migrated_engine, alice, "gone")
    target["files"][0].unlink()

    resp = db_client.delete(f"/v1/collections/{target['id']}", headers=alice)

    assert resp.status_code == 204, resp.text
    assert _rows(migrated_engine, target["id"])["documents"] == 0
    assert not target["files"][1].exists()


def test_delete_requires_token_and_uuid(db_client: TestClient, uploads: Path) -> None:
    alice = _login(db_client, "alice@example.com")
    collection = db_client.post("/v1/collections", json={"name": "Auth"}, headers=alice).json()

    _error(db_client.delete(f"/v1/collections/{collection['id']}"), 401, "unauthorized")
    _error(db_client.delete("/v1/collections/not-a-uuid", headers=alice), 422, "validation_error")
    assert db_client.get("/v1/collections", headers=alice).json()["total"] == 1


def test_document_inserted_during_delete_is_removed_with_its_file(
    db_client: TestClient, migrated_engine: Any, uploads: Path
) -> None:
    alice = _login(db_client, "alice@example.com")
    owner_id = uuid.UUID(db_client.get("/v1/auth/me", headers=alice).json()["id"])
    collection = db_client.post("/v1/collections", json={"name": "Race"}, headers=alice).json()
    uploads.mkdir(parents=True, exist_ok=True)
    late_file = uploads / f"{uuid.uuid4()}.pdf"
    late_file.write_bytes(_pdf("late upload"))

    with Session(migrated_engine) as upload_tx:
        upload_tx.add(
            Document(
                owner_id=owner_id,
                collection_id=uuid.UUID(collection["id"]),
                filename="late.pdf",
                content_type="application/pdf",
                size_bytes=late_file.stat().st_size,
                sha256=hashlib.sha256(late_file.read_bytes()).hexdigest(),
                storage_path=str(late_file),
                status=DocumentStatus.QUEUED,
            )
        )
        upload_tx.flush()

        result: dict[str, int] = {}

        def call_delete() -> None:
            resp = db_client.delete(f"/v1/collections/{collection['id']}", headers=alice)
            result["status"] = resp.status_code

        worker = threading.Thread(target=call_delete)
        worker.start()
        time.sleep(0.5)
        assert worker.is_alive()
        upload_tx.commit()
        worker.join(timeout=10)

    assert result == {"status": 204}
    assert _rows(migrated_engine, collection["id"])["documents"] == 0
    assert not late_file.exists()
