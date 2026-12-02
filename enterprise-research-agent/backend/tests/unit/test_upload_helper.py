"""Unit tests for PDF, DOCX and Markdown upload validation, limits, and temp-file cleanup."""

from __future__ import annotations

import hashlib
import io
import uuid
import zipfile
from pathlib import Path

import docx
import pymupdf
import pytest
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

from app.api import upload as upload_module
from app.api.upload import (
    DOCX_MIME,
    MAX_FILENAME_LENGTH,
    STREAM_CHUNK_BYTES,
    normalize_filename,
    promote_staged_file,
    stage_upload,
    validate_content_type,
)


def make_pdf_bytes(text: str = "Hello ERA-33", *, password: str | None = None) -> bytes:
    """Build a genuine in-memory PDF document using PyMuPDF."""
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text)
        if password:
            return doc.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw=password,
                user_pw=password,
            )
        return doc.tobytes()
    finally:
        doc.close()


def make_docx_bytes(text: str = "Hello DOCX") -> bytes:
    buffer = io.BytesIO()
    document = docx.Document()
    document.add_paragraph(text)
    document.save(buffer)
    return buffer.getvalue()


def make_zip(entries: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def make_upload(
    content: bytes,
    filename: str = "sample.pdf",
    content_type: str = "application/pdf",
) -> UploadFile:
    return UploadFile(
        file=io.BytesIO(content),
        filename=filename,
        headers=Headers({"content-type": content_type}),
    )


def test_normalize_filename_strips_paths_and_bounds_length() -> None:
    assert normalize_filename(r"C:\fakepath\..\..\secret\report.PDF") == "report.pdf"
    assert normalize_filename("my\x00doc\x1f.pdf") == "mydoc.pdf"
    assert normalize_filename("../Spec.DOCX") == "Spec.docx"

    for suffix in (".pdf", ".docx", ".md"):
        normalized = normalize_filename("a" * 300 + suffix)
        assert len(normalized) == MAX_FILENAME_LENGTH
        assert normalized.endswith(suffix)


@pytest.mark.parametrize(
    "bad_name", [None, "", "   ", "notes.txt", "old.doc", "macro.docm", "page.markdown", "noext"]
)
def test_normalize_filename_rejects_unsupported_types(bad_name: str | None) -> None:
    with pytest.raises(HTTPException) as exc_info:
        normalize_filename(bad_name)
    assert exc_info.value.status_code == 415


@pytest.mark.parametrize(
    ("suffix", "mime", "expected"),
    [
        (".pdf", "application/pdf", "application/pdf"),
        (".pdf", "application/x-pdf", "application/pdf"),
        (".pdf", "application/pdf; charset=binary", "application/pdf"),
        (".pdf", None, None),
        (".pdf", "text/plain", None),
        (".pdf", "application/octet-stream", None),
        (".docx", DOCX_MIME, DOCX_MIME),
        (".docx", "application/octet-stream", DOCX_MIME),
        (".docx", "application/pdf", None),
        (".md", "text/markdown; charset=utf-8", "text/markdown"),
        (".md", "text/plain", "text/markdown"),
        (".md", "application/octet-stream", "text/markdown"),
        (".md", "text/html", None),
    ],
)
def test_validate_content_type_per_extension(suffix: str, mime: str | None, expected) -> None:
    if expected is not None:
        assert validate_content_type(mime, suffix) == expected
        return
    with pytest.raises(HTTPException) as exc_info:
        validate_content_type(mime, suffix)
    assert exc_info.value.status_code == 415


def test_stage_and_promote_valid_pdf(tmp_path: Path) -> None:
    pdf_bytes = make_pdf_bytes("Unit test content")
    staged = stage_upload(make_upload(pdf_bytes, "../dir/valid.pdf"), tmp_path, max_upload_mb=5)

    assert staged.filename == "valid.pdf"
    assert staged.content_type == "application/pdf"
    assert staged.size_bytes == len(pdf_bytes)
    assert staged.sha256 == hashlib.sha256(pdf_bytes).hexdigest()
    assert staged.temp_path.is_file()

    doc_id = uuid.uuid4()
    final_path = promote_staged_file(staged.temp_path, tmp_path, doc_id)
    assert final_path == tmp_path / f"{doc_id}.pdf"
    assert final_path.read_bytes() == pdf_bytes
    assert not staged.temp_path.exists()


@pytest.mark.parametrize(
    ("filename", "content", "mime", "content_type"),
    [
        ("spec.docx", make_docx_bytes(), DOCX_MIME, DOCX_MIME),
        ("notes.md", "# Tiêu đề\nNội dung.\n".encode(), "text/plain", "text/markdown"),
        ("bom.md", "\ufeff# BOM\r\n".encode(), "text/markdown", "text/markdown"),
    ],
)
def test_stage_and_promote_valid_docx_and_markdown(
    tmp_path: Path, filename, content, mime, content_type
) -> None:
    staged = stage_upload(make_upload(content, filename, mime), tmp_path, max_upload_mb=5)

    assert (staged.filename, staged.content_type) == (filename, content_type)
    assert staged.sha256 == hashlib.sha256(content).hexdigest()
    final_path = promote_staged_file(staged.temp_path, tmp_path, uuid.uuid4())
    assert final_path.suffix == Path(filename).suffix
    assert final_path.read_bytes() == content


MACRO_TYPES = '<Types ContentType="application/vnd.ms-word.document.macroEnabled.main+xml"/>'
MACRO_DOCX = make_zip({"[Content_Types].xml": MACRO_TYPES, "word/document.xml": "<x/>"})
CT = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{}</Types>'
OVERRIDE = '<Override PartName="/word/{}.xml" ContentType="application/vnd.{}.main+xml"/>'
WORD_TYPES = CT.format(
    OVERRIDE.format("document", "openxmlformats-officedocument.wordprocessingml.document")
)
MISLABELED = CT.format(
    OVERRIDE.format("document", "ms-word.document.macroEnabled")
    + OVERRIDE.format("other", "openxmlformats-officedocument.wordprocessingml.document")
)


def docx_with(entries: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(make_docx_bytes())) as src, zipfile.ZipFile(buffer, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, entries.pop(item.filename, None) or src.read(item))
        for name, data in entries.items():
            dst.writestr(name, data)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("filename", "content", "status_code"),
    [
        ("pdf-bytes.docx", make_pdf_bytes(), 415),
        ("legacy.docx", b"\xd0\xcf\x11\xe0" + b"\x00" * 64, 415),
        ("no-word.docx", make_zip({"[Content_Types].xml": DOCX_MIME + ".main+xml"}), 415),
        ("macro.docx", MACRO_DOCX, 415),
        ("mislabeled.docx", docx_with({"[Content_Types].xml": MISLABELED}), 415),
        ("vba.docx", docx_with({"word/vbaProject.bin": "VBA"}), 415),
        ("doctype.docx", docx_with({"[Content_Types].xml": "<!DOCTYPE x>" + WORD_TYPES}), 415),
        ("truncated.docx", make_docx_bytes()[:200], 415),
        ("latin.md", "Café\n".encode("latin-1"), 415),
        ("late-invalid.md", b"# T\n" + b"a" * STREAM_CHUNK_BYTES + b"\xff\xfe", 415),
        ("binary.md", b"# Title\x00\x01", 415),
        ("blank.md", b" \n\t\n", 422),
        ("bom-only.md", b"\xef\xbb\xbf", 422),
    ],
)
def test_stage_rejects_invalid_docx_and_markdown_without_leaking_temp_files(
    tmp_path: Path, filename, content, status_code
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        stage_upload(make_upload(content, filename, "application/octet-stream"), tmp_path, 1)

    assert exc_info.value.status_code == status_code
    assert list(tmp_path.iterdir()) == []


def test_stage_rejects_docx_zip_bomb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(upload_module, "MAX_DOCX_UNCOMPRESSED_BYTES", 1024)
    with pytest.raises(HTTPException) as bomb:
        stage_upload(make_upload(make_docx_bytes(), "bomb.docx", DOCX_MIME), tmp_path, 1)
    assert bomb.value.detail == "DOCX file expands beyond the allowed size"
    assert list(tmp_path.iterdir()) == []


def test_stage_pdf_rejects_empty_corrupt_encrypted_and_oversized_without_leaking_temp_files(
    tmp_path: Path,
) -> None:
    # 1. Empty 0-byte file -> 422
    with pytest.raises(HTTPException) as empty_exc:
        stage_upload(make_upload(b""), tmp_path, max_upload_mb=1)
    assert empty_exc.value.status_code == 422

    # 2. Plain text disguised as .pdf + application/pdf -> 415
    with pytest.raises(HTTPException) as fake_exc:
        stage_upload(make_upload(b"plain text pretending to be pdf"), tmp_path, max_upload_mb=1)
    assert fake_exc.value.status_code == 415

    # 3. Fake %PDF- header with invalid body -> 415
    with pytest.raises(HTTPException) as corrupt_exc:
        stage_upload(make_upload(b"%PDF-1.7\nnot-a-valid-xref-table"), tmp_path, max_upload_mb=1)
    assert corrupt_exc.value.status_code == 415

    # 4. Password-encrypted PDF -> 415
    encrypted_bytes = make_pdf_bytes("secret", password="pw")  # noqa: S106
    with pytest.raises(HTTPException) as enc_exc:
        stage_upload(make_upload(encrypted_bytes), tmp_path, max_upload_mb=1)
    assert enc_exc.value.status_code == 415

    # 5. Oversized stream (> 1 MB) -> 413
    oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 100))
    with pytest.raises(HTTPException) as big_exc:
        stage_upload(make_upload(oversized), tmp_path, max_upload_mb=1)
    assert big_exc.value.status_code == 413

    # Verify zero temporary files remain on disk after all rejected uploads.
    assert list(tmp_path.iterdir()) == []
