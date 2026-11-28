"""Unit tests for PDF upload validation, streaming limits, and temp-file cleanup."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pymupdf
import pytest
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

from app.api.upload import (
    MAX_FILENAME_LENGTH,
    normalize_pdf_filename,
    promote_staged_file,
    stage_pdf_upload,
    validate_pdf_content_type,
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


def test_normalize_pdf_filename_strips_paths_and_bounds_length() -> None:
    assert normalize_pdf_filename(r"C:\fakepath\..\..\secret\report.PDF") == "report.pdf"
    assert normalize_pdf_filename("my\x00doc\x1f.pdf") == "mydoc.pdf"

    long_name = "a" * 300 + ".pdf"
    normalized = normalize_pdf_filename(long_name)
    assert len(normalized) == MAX_FILENAME_LENGTH
    assert normalized.endswith(".pdf")


@pytest.mark.parametrize(
    "bad_name", [None, "", "   ", "notes.txt", "spec.docx", "readme.md", "noext"]
)
def test_normalize_pdf_filename_rejects_non_pdf(bad_name: str | None) -> None:
    with pytest.raises(HTTPException) as exc_info:
        normalize_pdf_filename(bad_name)
    assert exc_info.value.status_code == 415


@pytest.mark.parametrize(
    "mime", ["application/pdf", "application/x-pdf", "application/pdf; charset=binary"]
)
def test_validate_pdf_content_type_accepts_pdf_mimes(mime: str) -> None:
    assert validate_pdf_content_type(mime) == "application/pdf"


@pytest.mark.parametrize(
    "bad_mime", [None, "", "text/plain", "image/png", "application/octet-stream"]
)
def test_validate_pdf_content_type_rejects_other_mimes(bad_mime: str | None) -> None:
    with pytest.raises(HTTPException) as exc_info:
        validate_pdf_content_type(bad_mime)
    assert exc_info.value.status_code == 415


def test_stage_and_promote_valid_pdf(tmp_path: Path) -> None:
    pdf_bytes = make_pdf_bytes("Unit test content")
    staged = stage_pdf_upload(make_upload(pdf_bytes, "../dir/valid.pdf"), tmp_path, max_upload_mb=5)

    assert staged.filename == "valid.pdf"
    assert staged.content_type == "application/pdf"
    assert staged.size_bytes == len(pdf_bytes)
    assert staged.sha256 == hashlib.sha256(pdf_bytes).hexdigest()
    assert staged.temp_path.is_file()

    import uuid

    doc_id = uuid.uuid4()
    final_path = promote_staged_file(staged.temp_path, tmp_path, doc_id)
    assert final_path == tmp_path / f"{doc_id}.pdf"
    assert final_path.read_bytes() == pdf_bytes
    assert not staged.temp_path.exists()


def test_stage_pdf_rejects_empty_corrupt_encrypted_and_oversized_without_leaking_temp_files(
    tmp_path: Path,
) -> None:
    # 1. Empty 0-byte file -> 422
    with pytest.raises(HTTPException) as empty_exc:
        stage_pdf_upload(make_upload(b""), tmp_path, max_upload_mb=1)
    assert empty_exc.value.status_code == 422

    # 2. Plain text disguised as .pdf + application/pdf -> 415
    with pytest.raises(HTTPException) as fake_exc:
        stage_pdf_upload(make_upload(b"plain text pretending to be pdf"), tmp_path, max_upload_mb=1)
    assert fake_exc.value.status_code == 415

    # 3. Fake %PDF- header with invalid body -> 415
    with pytest.raises(HTTPException) as corrupt_exc:
        stage_pdf_upload(
            make_upload(b"%PDF-1.7\nnot-a-valid-xref-table"), tmp_path, max_upload_mb=1
        )
    assert corrupt_exc.value.status_code == 415

    # 4. Password-encrypted PDF -> 415
    encrypted_bytes = make_pdf_bytes("secret", password="pw")  # noqa: S106
    with pytest.raises(HTTPException) as enc_exc:
        stage_pdf_upload(make_upload(encrypted_bytes), tmp_path, max_upload_mb=1)
    assert enc_exc.value.status_code == 415

    # 5. Oversized stream (> 1 MB) -> 413
    oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 100))
    with pytest.raises(HTTPException) as big_exc:
        stage_pdf_upload(make_upload(oversized), tmp_path, max_upload_mb=1)
    assert big_exc.value.status_code == 413

    # Verify zero temporary files remain on disk after all rejected uploads.
    assert list(tmp_path.iterdir()) == []
