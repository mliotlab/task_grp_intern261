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
    page_params,
)
from app.api.errors import error_responses
from app.api.rate_limit import limit_by_user
from app.api.upload import cleanup_file, promote_staged_file, stage_upload
from app.core.config import get_settings
from app.core.logging import request_id_var
from app.db.session import get_db
from app.models import Chunk, Collection, Document, DocumentStatus, User
from app.schemas.common import Page
from app.schemas.document import ChunkOut, DocumentOut
from workers.queue import enqueue

logger = logging.getLogger(__name__)

router = APIRouter(tags=["documents"], responses=error_responses(401, 404, 422))

COLLECTION_NOT_FOUND = "Collection not found"
DOCUMENT_NOT_FOUND = "Document not found"
CHUNK_NOT_FOUND = "Chunk not found"
# Dùng dotted path để API không phải import các thư viện nặng của ingestion worker lúc khởi động.
INGEST_TASK_PATH = "workers.ingestion.tasks.process_document"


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


# Kiểm tra collection thuộc đúng user hiện tại; trả 404 đồng nhất để không lộ ID của user khác.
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


# Khi 2 request upload cùng 1 file đồng thời chạm uq_document_content, trả về bản ghi thắng cuộc.
def _resolve_concurrent_upload(db: Session, collection_id: uuid.UUID, sha256: str) -> DocumentOut:
    """Return the winning document when a concurrent upload hits uq_document_content."""
    try:
        winner = db.scalar(
            select(Document).where(
                Document.collection_id == collection_id,
                Document.sha256 == sha256,
            )
        )
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Database error while resolving concurrent duplicate upload")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Failed to save document metadata",
        ) from exc
    if winner is not None:
        return _to_document_out(winner)
    raise HTTPException(status.HTTP_404_NOT_FOUND, COLLECTION_NOT_FOUND)


# Chỉ xóa dest_path nếu xác nhận chắc chắn bản ghi chưa được commit trong PostgreSQL;
# nếu commit thực chất đã xong hoặc kết quả bất định thì giữ nguyên file để tránh mất PDF.
def _verify_committed_document(db: Session, doc_id: uuid.UUID, dest_path: Path) -> Document | None:
    try:
        persisted = db.get(Document, doc_id)
    except SQLAlchemyError:
        db.rollback()
        logger.exception(
            "Commit outcome unknown for uploaded document; preserving PDF file",
            extra={"job_id": str(doc_id)},
        )
        return None
    if persisted is not None:
        logger.warning(
            "Recovered uploaded document after ambiguous commit error",
            extra={"job_id": str(doc_id)},
        )
        return persisted
    cleanup_file(dest_path)
    logger.exception("Database commit failed; cleaned up uncommitted PDF file")
    return None


# Tách rõ các pha Stage -> Dedupe -> Promote -> Flush -> Commit -> Enqueue (DESIGN.md §4.1):
# không gọi db.refresh() sau commit và luôn dọn file tạm trong finally.
@router.post(
    "/collections/{collection_id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(413, 415, 429),
    dependencies=[Depends(limit_by_user("write"))],
)
def upload_document(
    collection_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    """Validate and store a PDF, DOCX or Markdown file, save queued metadata, enqueue ingestion."""
    _require_owned_collection(db, collection_id, user.id)

    settings = get_settings()
    upload_dir = settings.upload_dir.resolve()
    staged = stage_upload(
        upload=file,
        upload_dir=upload_dir,
        max_upload_mb=settings.max_upload_mb,
    )

    try:
        try:
            existing = db.scalar(
                select(Document).where(
                    Document.collection_id == collection_id,
                    Document.sha256 == staged.sha256,
                )
            )
        except SQLAlchemyError as exc:
            db.rollback()
            logger.exception("Database error while checking duplicate document")
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Failed to save document metadata",
            ) from exc
        if existing is not None:
            return _to_document_out(existing)

        doc_id = uuid.uuid4()
        try:
            dest_path = promote_staged_file(staged.temp_path, upload_dir, doc_id)
        except OSError as exc:
            logger.exception("Storage error while moving staged PDF into upload_dir")
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Failed to store uploaded file",
            ) from exc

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
        try:
            db.add(doc)
            # INSERT ... RETURNING nạp sẵn created_at trong flush trước khi gửi COMMIT.
            db.flush()
        except IntegrityError:
            db.rollback()
            cleanup_file(dest_path)
            return _resolve_concurrent_upload(db, collection_id, staged.sha256)
        except SQLAlchemyError as exc:
            db.rollback()
            cleanup_file(dest_path)
            logger.exception("Database error while flushing uploaded document metadata")
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Failed to save document metadata",
            ) from exc

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            cleanup_file(dest_path)
            return _resolve_concurrent_upload(db, collection_id, staged.sha256)
        except SQLAlchemyError as exc:
            db.rollback()
            persisted = _verify_committed_document(db, doc_id, dest_path)
            if persisted is None:
                raise HTTPException(
                    status.HTTP_500_INTERNAL_SERVER_ERROR,
                    "Failed to save document metadata",
                ) from exc
            doc = persisted
    finally:
        cleanup_file(staged.temp_path)

    try:
        enqueue(
            "ingestion",
            INGEST_TASK_PATH,
            str(doc.id),
            job_id=str(doc.id),
            meta={"request_id": request_id_var.get()},
        )
    except Exception:
        # Per DESIGN.md §4.1: keep status=queued, log server-side, and still return 202.
        logger.exception(
            "Failed to enqueue ingestion job; document remains queued",
            extra={"job_id": str(doc.id)},
        )

    return _to_document_out(doc)


# Trả danh sách tài liệu phân trang ổn định (created_at DESC, id DESC) của collection thuộc user.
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


# Trả trạng thái xử lý tài liệu (queued/processing/ready/failed) nếu thuộc user; ẩn storage_path.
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
def get_chunk(
    chunk_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChunkOut:
    """Source passage behind a citation – the UI opens this when a citation is clicked (FR-06)."""
    row = db.execute(
        select(
            Chunk.id,
            Chunk.document_id,
            Document.filename,
            Chunk.page,
            Chunk.section,
            Chunk.text,
        )
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id == chunk_id, Document.owner_id == user.id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CHUNK_NOT_FOUND)
    return ChunkOut.model_validate(row, from_attributes=True)
