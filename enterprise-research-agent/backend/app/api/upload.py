"""Streaming PDF, DOCX and Markdown validation and atomic file storage helpers (FR-02, NFR-05)."""

from __future__ import annotations

import codecs
import contextlib
import hashlib
import mmap
import re
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pymupdf
from fastapi import HTTPException, UploadFile, status
from lxml import etree

from app.core.limits import MAX_DOCX_UNCOMPRESSED_BYTES

STREAM_CHUNK_BYTES = 64 * 1024  # 64 KB bounded memory buffer
MAX_FILENAME_LENGTH = 255
PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCX_MAIN_PART = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CONTENT_TYPES_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"
XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
MARKDOWN_MIME = "text/markdown"
OCTET_STREAM = "application/octet-stream"
UPLOAD_TYPES: dict[str, tuple[str, frozenset[str]]] = {
    ".pdf": (PDF_MIME, frozenset({PDF_MIME, "application/x-pdf"})),
    ".docx": (DOCX_MIME, frozenset({DOCX_MIME, OCTET_STREAM})),
    ".md": (
        MARKDOWN_MIME,
        frozenset({MARKDOWN_MIME, "text/x-markdown", "text/plain", OCTET_STREAM}),
    ),
}
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True)
class StagedUpload:
    """Validated PDF, DOCX or Markdown file written to a temporary file inside upload_dir."""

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


def normalize_filename(raw_filename: str | None) -> str:
    """Sanitize client-supplied filename and require a .pdf, .docx or .md extension."""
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
    if suffix not in UPLOAD_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported file type: {suffix or 'unknown'} (only .pdf, .docx or .md is supported)",
        )

    stem = cleaned[: -len(suffix)].strip() or "document"
    max_stem = MAX_FILENAME_LENGTH - len(suffix)
    return f"{stem[:max_stem]}{suffix}"


def validate_content_type(raw_content_type: str | None, suffix: str) -> str:
    """Require a MIME type allowed for the file extension and return the canonical one."""
    canonical, allowed = UPLOAD_TYPES[suffix]
    media_type = (raw_content_type or "").split(";", maxsplit=1)[0].strip().lower()
    if media_type not in allowed:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"Unsupported media type: {media_type or 'unknown'}",
        )
    return canonical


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


def _unsupported(message: str) -> HTTPException:
    return HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, message)


def _docx_main_content_type(declared: bytes) -> str | None:
    """Content type declared for /word/document.xml in [Content_Types].xml."""
    if b"<!DOCTYPE" in declared:
        return None
    for override in etree.fromstring(declared, XML_PARSER).iter(f"{CONTENT_TYPES_NS}Override"):
        if override.get("PartName", "").lower() == "/word/document.xml":
            return override.get("ContentType")
    return None


def _verify_docx_content(path: Path, header: bytes) -> None:
    """Verify a ZIP-based Word document (not legacy, encrypted or macro-enabled), no zip bomb."""
    if not header.startswith(ZIP_MAGIC):
        raise _unsupported("Invalid DOCX file: not a ZIP package")
    try:
        with zipfile.ZipFile(path) as archive:
            infos = {info.filename: info for info in archive.infolist()}
            types = infos.get("[Content_Types].xml")
            if types is None or "word/document.xml" not in infos:
                raise _unsupported("Invalid DOCX file: missing Word document part")
            if sum(info.file_size for info in infos.values()) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise _unsupported("DOCX file expands beyond the allowed size")
            if "word/vbaProject.bin" in infos:
                raise _unsupported("Macro-enabled DOCX file is not supported")
            with archive.open(types) as types_file:
                declared = types_file.read(1024 * 1024)
            if _docx_main_content_type(declared) != DOCX_MAIN_PART:
                raise _unsupported("Invalid DOCX file: not a Word document")
    except HTTPException:
        raise
    except Exception as exc:
        raise _unsupported("Invalid or corrupted DOCX file") from exc


def _verify_markdown_content(path: Path) -> None:
    """Require UTF-8 text without NUL bytes and with at least one visible character."""
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    has_text = False
    try:
        with path.open("rb") as file_obj:
            while chunk := file_obj.read(STREAM_CHUNK_BYTES):
                if b"\x00" in chunk:
                    raise _unsupported("Invalid Markdown file: binary content")
                decoded = decoder.decode(chunk)
                has_text = has_text or bool(decoded.strip())
            decoder.decode(b"", final=True)
    except UnicodeDecodeError as exc:
        raise _unsupported("Invalid Markdown file: not UTF-8 text") from exc
    if not has_text:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Uploaded file must not be empty"
        )


def stage_upload(
    upload: UploadFile,
    upload_dir: Path,
    max_upload_mb: int,
) -> StagedUpload:
    """Stream upload in 64 KB chunks to a temp file while checking size, hash, and structure."""
    filename = normalize_filename(upload.filename)
    suffix = Path(filename).suffix
    content_type = validate_content_type(upload.content_type, suffix)
    max_bytes = max_upload_mb * 1024 * 1024

    try:
        upload_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Failed to initialize upload storage",
        ) from exc

    temp_path = upload_dir / f".tmp-{uuid.uuid4().hex}{suffix}"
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

        if suffix == ".pdf":
            _verify_pdf_content(temp_path, bytes(header))
        elif suffix == ".docx":
            _verify_docx_content(temp_path, bytes(header))
        else:
            _verify_markdown_content(temp_path)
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

    return StagedUpload(
        temp_path=temp_path,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
        sha256=hasher.hexdigest(),
    )


def promote_staged_file(temp_path: Path, upload_dir: Path, document_id: uuid.UUID) -> Path:
    """Atomically move the validated temporary file to its final UUID-named path."""
    dest_path = upload_dir / f"{document_id}{temp_path.suffix}"
    temp_path.replace(dest_path)
    return dest_path
