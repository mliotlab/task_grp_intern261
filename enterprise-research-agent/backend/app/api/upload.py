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


# Luồng chuẩn hóa tên file do client gửi lên:
# 1. Tách bỏ mọi đường dẫn thư mục kiểu Windows/Linux để chống Path Traversal.
# 2. Xóa ký tự điều khiển ẩn và khoảng trắng thừa ở hai đầu.
# 3. Bắt buộc đúng phần mở rộng .pdf (phạm vi Sprint 2) và cắt tối đa 255 ký tự.
def normalize_pdf_filename(raw_filename: str | None) -> str:
    """Sanitize client-supplied filename and enforce the .pdf extension (Sprint 2 scope)."""
    if not raw_filename:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type: filename is missing",
        )

    # Normalize both Windows and POSIX path separators to strip directory components.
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


# Kiểm tra MIME type từ multipart header (tách bỏ tham số phụ như charset)
# và chuẩn hóa về "application/pdf" để khớp với bộ parser của ingestion worker.
def validate_pdf_content_type(raw_content_type: str | None) -> str:
    """Require an explicit PDF MIME type from the multipart part header."""
    media_type = (raw_content_type or "").split(";", maxsplit=1)[0].strip().lower()
    if media_type not in ALLOWED_PDF_MIMES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported media type: {media_type or 'unknown'}",
        )
    return "application/pdf"


# Xác thực nội dung file thực sự là PDF hợp lệ (không chỉ tin đuôi file hay MIME):
# 1. Kiểm tra chữ ký đầu file phải bắt đầu bằng "%PDF-".
# 2. Ánh xạ bộ nhớ (mmap + memoryview) và mở thử bằng PyMuPDF để chặn file hỏng,
#    file không có trang hoặc PDF khóa mật khẩu mở file, đồng thời tránh giữ khóa
#    file trên Windows khi cần xóa ngay file tạm bị lỗi.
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


# Luồng đọc và kiểm tra upload PDF theo từng phần (streaming):
# 1. Kiểm tra sớm tên file (.pdf) và MIME type trước khi chạm vào ổ đĩa.
# 2. Đọc luồng từng khối 64 KB ghi vào file tạm (.tmp-*.pdf) để giới hạn RAM,
#    ngắt ngay nếu vượt quá MAX_UPLOAD_MB (413) và vừa đọc vừa tính mã băm SHA-256.
# 3. Từ chối file rỗng 0 byte (422) và xác thực cấu trúc PDF thật (415).
# 4. Nếu bất kỳ bước nào lỗi, tự động xóa sạch file tạm trước khi ném ngoại lệ.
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


# Đổi tên nguyên tử (atomic replace) từ file tạm đã kiểm duyệt sang đường dẫn lưu trữ
# chính thức dạng "<document_uuid>.pdf" để tuyệt đối không dùng tên file của client.
def promote_staged_file(temp_path: Path, upload_dir: Path, document_id: uuid.UUID) -> Path:
    """Atomically move the validated temporary PDF to its final UUID-named path."""
    dest_path = upload_dir / f"{document_id}.pdf"
    temp_path.replace(dest_path)
    return dest_path
