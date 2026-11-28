"""Streaming PDF validation and atomic file storage helpers (FR-02, NFR-05)."""

from __future__ import annotations

import contextlib
import hashlib
import mmap
import re
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pymupdf
from fastapi import HTTPException, UploadFile, status

STREAM_CHUNK_BYTES = 64 * 1024  # 64 KB bounded memory buffer
MAX_FILENAME_LENGTH = 255
PDF_MAGIC = b"%PDF-"
ALLOWED_PDF_MIMES = frozenset({"application/pdf", "application/x-pdf"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True)
class StagedPdf:
    """Validated PDF written to a temporary file inside upload_dir."""

    temp_path: Path
    filename: str
    content_type: str
    size_bytes: int
    sha256: str


def cleanup_file(path: Path | None) -> None:
    """Best-effort removal of a temporary or orphaned file."""
    if path is None:
        return
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


# Loại bỏ đường dẫn thư mục (chống Path Traversal), ký tự điều khiển và ép đúng đuôi .pdf.
def normalize_pdf_filename(raw_filename: str | None) -> str:
    """Sanitize client-supplied filename and enforce the .pdf extension (Sprint 2 scope)."""
    if not raw_filename:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type: filename is missing",
        )

    basename = PurePosixPath(raw_filename.replace("\\", "/")).name
    cleaned = _CONTROL_CHARS_RE.sub("", basename).strip()
    if not cleaned:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type: invalid filename",
        )

    suffix = Path(cleaned).suffix.lower()
    if suffix != ".pdf":
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported file type: {suffix or 'unknown'} (only .pdf is supported)",
        )

    stem = cleaned[: -len(suffix)].strip() or "document"
    max_stem = MAX_FILENAME_LENGTH - len(".pdf")
    return f"{stem[:max_stem]}.pdf"


def validate_pdf_content_type(raw_content_type: str | None) -> str:
    """Require an explicit PDF MIME type from the multipart part header."""
    media_type = (raw_content_type or "").split(";", maxsplit=1)[0].strip().lower()
    if media_type not in ALLOWED_PDF_MIMES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported media type: {media_type or 'unknown'}",
        )
    return "application/pdf"


# Dùng mmap + memoryview khi mở PyMuPDF để giải phóng ngay file handle trên Windows nếu PDF lỗi.
def _verify_pdf_content(path: Path, header: bytes) -> None:
    """Verify PDF magic header and parseable non-encrypted PDF structure."""
    if not header.startswith(PDF_MAGIC):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Invalid PDF file: missing PDF header",
        )
    try:
        with (
            path.open("rb") as file_obj,
            mmap.mmap(file_obj.fileno(), 0, access=mmap.ACCESS_READ) as mapped,
            memoryview(mapped) as view,
        ):
            pdf: pymupdf.Document | None = None
            try:
                pdf = pymupdf.open(stream=view, filetype="pdf")
                if pdf.is_encrypted or pdf.page_count < 1:
                    raise HTTPException(
                        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                        "Invalid or password-protected PDF file",
                    )
            finally:
                if pdf is not None:
                    if not pdf.is_closed:
                        pdf.close()
                    del pdf
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Invalid or corrupted PDF file",
        ) from exc


# Đọc stream 64 KB ra file tạm để chặn sớm vượt MAX_UPLOAD_MB mà không nạp cả file vào RAM.
def stage_pdf_upload(
    upload: UploadFile,
    upload_dir: Path,
    max_upload_mb: int,
) -> StagedPdf:
    """Stream upload in 64 KB chunks to a temp file while checking size, hash, and PDF structure."""
    filename = normalize_pdf_filename(upload.filename)
    content_type = validate_pdf_content_type(upload.content_type)
    max_bytes = max_upload_mb * 1024 * 1024

    try:
        upload_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Failed to initialize upload storage",
        ) from exc

    temp_path = upload_dir / f".tmp-{uuid.uuid4().hex}.pdf"
    hasher = hashlib.sha256()
    size_bytes = 0
    header = bytearray()

    try:
        with temp_path.open("wb") as out_file:
            while True:
                chunk = upload.file.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                size_bytes += len(chunk)
                if size_bytes > max_bytes:
                    raise HTTPException(
                        status.HTTP_413_CONTENT_TOO_LARGE,
                        f"File exceeds {max_upload_mb} MB limit",
                    )
                if len(header) < 16:
                    header.extend(chunk[: 16 - len(header)])
                hasher.update(chunk)
                out_file.write(chunk)

        if size_bytes == 0:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Uploaded file must not be empty",
            )

        _verify_pdf_content(temp_path, bytes(header))
    except HTTPException:
        cleanup_file(temp_path)
        raise
    except OSError as exc:
        cleanup_file(temp_path)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Failed to store uploaded file",
        ) from exc
    except Exception:
        cleanup_file(temp_path)
        raise

    return StagedPdf(
        temp_path=temp_path,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
        sha256=hasher.hexdigest(),
    )


def promote_staged_file(temp_path: Path, upload_dir: Path, document_id: uuid.UUID) -> Path:
    """Atomically move the validated temporary PDF to its final UUID-named path."""
    dest_path = upload_dir / f"{document_id}.pdf"
    temp_path.replace(dest_path)
    return dest_path
