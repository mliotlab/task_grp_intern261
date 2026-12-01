"""Collections of documents (FR-02, FR-06, FR-07)."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    PageParams,
    get_current_user,
    page_params,
)
from app.api.errors import error_responses
from app.api.upload import cleanup_file
from app.db.session import get_db
from app.models import Collection, Document, User
from app.schemas.common import Page
from app.schemas.document import CollectionCreate, CollectionOut

COLLECTION_NOT_FOUND = "Collection not found"

router = APIRouter(prefix="/collections", tags=["collections"], responses=error_responses(401, 422))


# Tính Page.total độc lập với limit/offset và outerjoin documents để giữ cả collection rỗng (= 0).
@router.get("", response_model=Page[CollectionOut])
def list_collections(
    page: PageParams = Depends(page_params),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[CollectionOut]:
    """Return paginated collections owned by the caller with accurate document counts (FR-07)."""
    total = (
        db.scalar(
            select(func.count()).select_from(Collection).where(Collection.owner_id == user.id)
        )
        or 0
    )
    stmt = (
        select(Collection, func.count(Document.id).label("document_count"))
        .outerjoin(Document, Document.collection_id == Collection.id)
        .where(Collection.owner_id == user.id)
        .group_by(Collection.id)
        .order_by(Collection.created_at.desc(), Collection.id.desc())
        .offset(page.offset)
        .limit(page.limit)
    )
    rows = db.execute(stmt).all()
    items = [
        CollectionOut(
            id=col.id,
            name=col.name,
            description=col.description,
            document_count=doc_count,
            created_at=col.created_at,
        )
        for col, doc_count in rows
    ]
    return Page[CollectionOut](items=items, total=total, limit=page.limit, offset=page.offset)


# Gán owner_id từ user xác thực phía server; created_at được nạp ngay qua INSERT ... RETURNING.
@router.post("", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
def create_collection(
    body: CollectionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CollectionOut:
    """Create a new document collection owned by the authenticated user."""
    name = body.name.strip()
    if not name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Collection name must not be blank",
        )
    description = body.description.strip() if body.description is not None else None

    collection = Collection(owner_id=user.id, name=name, description=description)
    db.add(collection)
    db.commit()
    return CollectionOut(
        id=collection.id,
        name=collection.name,
        description=collection.description,
        document_count=0,
        created_at=collection.created_at,
    )


@router.delete(
    "/{collection_id}", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(404)
)
def delete_collection(
    collection_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete an owned collection with its documents, chunks, research jobs and uploaded files."""
    owned = db.scalar(
        select(Collection.id)
        .where(Collection.id == collection_id, Collection.owner_id == user.id)
        .with_for_update()
    )
    if owned is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, COLLECTION_NOT_FOUND)
    storage_paths = db.scalars(
        select(Document.storage_path).where(Document.collection_id == collection_id)
    ).all()
    db.execute(delete(Collection).where(Collection.id == collection_id))
    db.commit()
    for storage_path in storage_paths:
        cleanup_file(Path(storage_path))
