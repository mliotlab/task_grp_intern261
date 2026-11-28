"""Document upload and status (FR-02, FR-07, NFR-04, NFR-05)."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import (
    PageParams,
    get_current_user,
    get_current_user_id,
    not_implemented,
    page_params,
)
from app.api.errors import error_responses
from app.api.upload import cleanup_file, promote_staged_file, stage_pdf_upload
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Collection, Document, DocumentStatus, User
from app.schemas.common import Page
from app.schemas.document import ChunkOut, DocumentOut
from workers.ingestion.tasks import process_document
from workers.queue import enqueue

logger = logging.getLogger(__name__)

router = APIRouter(tags=["documents"], responses=error_responses(401, 404, 422))

COLLECTION_NOT_FOUND = "Collection not found"
DOCUMENT_NOT_FOUND = "Document not found"


def _to_document_out(doc: Document) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        collection_id=doc.collection_id,
        filename=doc.filename,
        size_bytes=doc.size_bytes,
        status=doc.status,
        error=doc.error,
        created_at=doc.created_at,
    )


# Kiểm tra collection có tồn tại VÀ thuộc quyền sở hữu của user hiện tại hay không.
# Trả chung lỗi 404 (thay vì 403) để không làm lộ sự tồn tại collection của user khác.
def _require_owned_collection(
    db: Session, collection_id: uuid.UUID, owner_id: uuid.UUID
) -> Collection:
    collection = db.scalar(
        select(Collection).where(
            Collection.id == collection_id,
            Collection.owner_id == owner_id,
        )
    )
    if collection is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, COLLECTION_NOT_FOUND)
    return collection


# Luồng xử lý Upload PDF và đẩy hàng đợi bất đồng bộ (POST /v1/collections/{id}/documents):
# 1. Kiểm tra quyền sở hữu collection trước khi đọc/lưu file hoặc gọi queue (404 nếu sai).
# 2. Stream file theo khối 64 KB ra file tạm, kiểm tra dung lượng/rỗng/PDF thật và tính SHA-256.
# 3. Idempotency: nếu (collection_id, sha256) đã có sẵn thì xóa file tạm và trả lại bản ghi cũ,
#    không tạo file trùng và không enqueue lại job (kể cả khi worker đang retry bản ghi failed).
# 4. Chuyển file tạm sang "<doc_uuid>.pdf", lưu metadata trạng thái "queued" và db.commit()
#    TRƯỚC khi gọi enqueue() để worker luôn đọc thấy bản ghi ngay khi nhận job.
#    Nếu đụng độ upload song song (IntegrityError), dọn file thua cuộc và trả bản ghi thắng cuộc.
# 5. Đẩy job vào hàng đợi Redis "ingestion"; nếu Redis lỗi mạng lúc enqueue thì giữ nguyên
#    trạng thái "queued", ghi log nội bộ và vẫn trả 202 để Reconciler phục hồi (DESIGN.md §4.1).
@router.post(
    "/collections/{collection_id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(413, 415),
)
def upload_document(
    collection_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    """Validate and store a PDF, persist queued metadata, and enqueue async ingestion."""
    _require_owned_collection(db, collection_id, user.id)

    settings = get_settings()
    staged = stage_pdf_upload(
        upload=file,
        upload_dir=settings.upload_dir,
        max_upload_mb=settings.max_upload_mb,
    )

    # Idempotency check: same content in the same collection returns existing record
    # without creating duplicate files or duplicate RQ jobs (NFR-04).
    existing = db.scalar(
        select(Document).where(
            Document.collection_id == collection_id,
            Document.sha256 == staged.sha256,
        )
    )
    if existing is not None:
        cleanup_file(staged.temp_path)
        return _to_document_out(existing)

    doc_id = uuid.uuid4()
    dest_path: Path | None = None
    try:
        dest_path = promote_staged_file(staged.temp_path, settings.upload_dir, doc_id)
        doc = Document(
            id=doc_id,
            owner_id=user.id,
            collection_id=collection_id,
            filename=staged.filename,
            content_type=staged.content_type,
            size_bytes=staged.size_bytes,
            sha256=staged.sha256,
            storage_path=dest_path.as_posix(),
            status=DocumentStatus.QUEUED,
        )
        db.add(doc)
        # Commit metadata before enqueue so the worker immediately sees the row.
        db.commit()
        db.refresh(doc)
    except IntegrityError:
        # Concurrent upload of the same PDF hit uq_document_content: clean up our file
        # and return the winning transaction's document record.
        db.rollback()
        cleanup_file(staged.temp_path)
        cleanup_file(dest_path)
        winner = db.scalar(
            select(Document).where(
                Document.collection_id == collection_id,
                Document.sha256 == staged.sha256,
            )
        )
        if winner is not None:
            return _to_document_out(winner)
        raise HTTPException(status.HTTP_404_NOT_FOUND, COLLECTION_NOT_FOUND) from None
    except SQLAlchemyError as exc:
        db.rollback()
        cleanup_file(staged.temp_path)
        cleanup_file(dest_path)
        logger.exception("Database error while saving uploaded document metadata")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Failed to save document metadata",
        ) from exc
    except OSError as exc:
        db.rollback()
        cleanup_file(staged.temp_path)
        cleanup_file(dest_path)
        logger.exception("Storage error while moving staged PDF into upload_dir")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Failed to store uploaded file",
        ) from exc

    try:
        enqueue("ingestion", process_document, str(doc.id), job_id=str(doc.id))
    except Exception:
        # Per DESIGN.md §4.1: do not overwrite status to failed (Redis may have accepted
        # the job or a reconciler will pick up the queued row); log and still return 202.
        logger.exception(
            "Failed to enqueue ingestion job; document remains queued",
            extra={"job_id": str(doc.id)},
        )

    return _to_document_out(doc)


# Logic liệt kê danh sách tài liệu trong một Collection (GET /v1/collections/{id}/documents):
# 1. Xác minh collection tồn tại và thuộc về user hiện tại (trả 404 nếu sai).
# 2. Tính tổng số tài liệu (Page.total) không phụ thuộc limit/offset.
# 3. Truy vấn phân trang với thứ tự cố định (created_at DESC, id DESC) và ẩn storage_path.
@router.get("/collections/{collection_id}/documents", response_model=Page[DocumentOut])
def list_documents(
    collection_id: uuid.UUID,
    page: PageParams = Depends(page_params),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[DocumentOut]:
    """List paginated documents in a collection owned by the caller."""
    _require_owned_collection(db, collection_id, user.id)

    total = (
        db.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.collection_id == collection_id, Document.owner_id == user.id)
        )
        or 0
    )
    docs = db.scalars(
        select(Document)
        .where(Document.collection_id == collection_id, Document.owner_id == user.id)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .offset(page.offset)
        .limit(page.limit)
    ).all()
    return Page[DocumentOut](
        items=[_to_document_out(doc) for doc in docs],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


# Logic đọc chi tiết & trạng thái xử lý của một tài liệu (GET /v1/documents/{id}):
# Chỉ trả kết quả (queued / processing / ready / failed) nếu tài liệu thuộc đúng user hiện tại;
# trả 404 đồng nhất nếu không tìm thấy hoặc thuộc về người dùng khác, không lộ storage_path.
@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    """Return status and metadata of a document owned by the caller."""
    doc = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.owner_id == user.id,
        )
    )
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, DOCUMENT_NOT_FOUND)
    return _to_document_out(doc)


@router.get("/chunks/{chunk_id}", response_model=ChunkOut)
def get_chunk(chunk_id: uuid.UUID, user_id: uuid.UUID = Depends(get_current_user_id)) -> ChunkOut:
    """Source passage behind a citation – the UI opens this when a citation is clicked (FR-06)."""
    raise not_implemented("FR-06")
