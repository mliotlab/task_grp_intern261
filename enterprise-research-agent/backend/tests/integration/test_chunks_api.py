from __future__ import annotations

import hashlib
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import Chunk, Document, DocumentStatus
from app.models.document import EMBEDDING_DIM

pytestmark = pytest.mark.integration


def _login(client: TestClient, email: str) -> tuple[uuid.UUID, dict[str, str]]:
    creds = {"email": email, "password": uuid.uuid4().hex}
    assert client.post("/v1/auth/register", json=creds).status_code == 201
    token = client.post("/v1/auth/login", json=creds).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/v1/auth/me", headers=headers).json()
    return uuid.UUID(me["id"]), headers


def _seed_chunk(
    client: TestClient,
    engine: Any,
    owner_id: uuid.UUID,
    headers: dict[str, str],
    *,
    filename: str = "NIST.SP.800-53r5.pdf",
    text: str = "The organization defines and documents the types of accounts allowed.",
    page: int | None = 18,
    section: str | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    collection = client.post("/v1/collections", json={"name": "NIST"}, headers=headers).json()
    with Session(engine) as db:
        document = Document(
            owner_id=owner_id,
            collection_id=uuid.UUID(collection["id"]),
            filename=filename,
            content_type="application/pdf",
            size_bytes=1024,
            sha256=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
            storage_path=f"/app/var/uploads/{uuid.uuid4()}.pdf",
            status=DocumentStatus.READY,
        )
        db.add(document)
        db.flush()
        chunk = Chunk(
            document_id=document.id,
            ordinal=0,
            text=text,
            page=page,
            section=section,
            embedding=[0.01] * EMBEDDING_DIM,
        )
        db.add(chunk)
        db.commit()
        return chunk.id, document.id


def _error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    return body["error"]


def test_owner_reads_chunk_text_and_metadata(db_client: TestClient, migrated_engine: Any) -> None:
    owner_id, alice = _login(db_client, "alice@example.com")
    chunk_id, document_id = _seed_chunk(
        db_client, migrated_engine, owner_id, alice, section="AC-2 Account Management"
    )

    resp = db_client.get(f"/v1/chunks/{chunk_id}", headers=alice)

    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "id": str(chunk_id),
        "document_id": str(document_id),
        "filename": "NIST.SP.800-53r5.pdf",
        "page": 18,
        "section": "AC-2 Account Management",
        "text": "The organization defines and documents the types of accounts allowed.",
    }


def test_chunk_without_page_or_section_returns_nulls(
    db_client: TestClient, migrated_engine: Any
) -> None:
    owner_id, alice = _login(db_client, "alice@example.com")
    chunk_id, _ = _seed_chunk(db_client, migrated_engine, owner_id, alice, page=None)

    body = db_client.get(f"/v1/chunks/{chunk_id}", headers=alice).json()

    assert body["page"] is None
    assert body["section"] is None


def test_other_user_gets_same_404_as_missing_chunk(
    db_client: TestClient, migrated_engine: Any
) -> None:
    owner_id, alice = _login(db_client, "alice@example.com")
    _, bob = _login(db_client, "bob@example.com")
    chunk_id, _ = _seed_chunk(
        db_client, migrated_engine, owner_id, alice, filename="alice-secret.pdf"
    )

    foreign = db_client.get(f"/v1/chunks/{chunk_id}", headers=bob)
    missing = db_client.get(f"/v1/chunks/{uuid.uuid4()}", headers=bob)

    assert _error(foreign, 404, "not_found")["message"] == "Chunk not found"
    assert _error(missing, 404, "not_found")["message"] == "Chunk not found"
    assert "alice-secret.pdf" not in foreign.text
    assert db_client.get(f"/v1/chunks/{chunk_id}", headers=alice).status_code == 200


def test_chunk_of_deleted_document_returns_404(db_client: TestClient, migrated_engine: Any) -> None:
    owner_id, alice = _login(db_client, "alice@example.com")
    chunk_id, document_id = _seed_chunk(db_client, migrated_engine, owner_id, alice)
    with Session(migrated_engine) as db:
        db.execute(delete(Document).where(Document.id == document_id))
        db.commit()

    _error(db_client.get(f"/v1/chunks/{chunk_id}", headers=alice), 404, "not_found")


def test_chunk_requires_valid_token_and_uuid(db_client: TestClient, migrated_engine: Any) -> None:
    owner_id, alice = _login(db_client, "alice@example.com")
    chunk_id, _ = _seed_chunk(db_client, migrated_engine, owner_id, alice)

    _error(db_client.get(f"/v1/chunks/{chunk_id}"), 401, "unauthorized")
    _error(
        db_client.get(f"/v1/chunks/{chunk_id}", headers={"Authorization": "Bearer not-a-jwt"}),
        401,
        "unauthorized",
    )
    _error(db_client.get("/v1/chunks/not-a-uuid", headers=alice), 422, "validation_error")
