"""Collections of documents (FR-02, FR-06, FR-07)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    PageParams,
    get_current_user,
    get_current_user_id,
    not_implemented,
    page_params,
)
from app.api.errors import error_responses
from app.db.session import get_db
from app.models import Collection, Document, User
from app.schemas.common import Page
from app.schemas.document import CollectionCreate, CollectionOut

router = APIRouter(prefix="/collections", tags=["collections"], responses=error_responses(401, 422))


# Logic lấy danh sách Collection của người dùng hiện tại (GET /v1/collections):
# 1. Xác thực JWT và kiểm tra user còn tồn tại trong DB qua get_current_user.
# 2. Đếm tổng số collection thuộc user (Page.total độc lập với limit/offset).
# 3. LEFT OUTER JOIN sang bảng documents để tính chính xác document_count (kể cả = 0).
# 4. Sắp xếp ổn định theo (created_at DESC, id DESC) để phân trang không bị nhảy dòng.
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


# Logic tạo mới Collection (POST /v1/collections):
# 1. Lấy user đang đăng nhập từ DB và tự gán owner_id phía server (không nhận từ client).
# 2. Cắt khoảng trắng thừa của name/description và chặn tên rỗng chỉ toàn dấu cách (422).
# 3. Lưu bản ghi Collection vào PostgreSQL và trả về HTTP 201 kèm document_count = 0.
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
    db.refresh(collection)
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
    collection_id: uuid.UUID, user_id: uuid.UUID = Depends(get_current_user_id)
) -> None:
    """TODO(FR-07): return 404 (not 403) for collections owned by someone else."""
    raise not_implemented("FR-06")
