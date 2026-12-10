"""Background tasks for document ingestion: parsing, chunking, embedding, and persistence."""

from __future__ import annotations

import logging
import re
import time
import uuid
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile, LargeZipFile, ZipFile

import pymupdf
from docx import Document as DocxDocument
from docx.opc.exceptions import OpcError
from langchain_core.documents import Document as LCDocument
from langchain_text_splitters import RecursiveCharacterTextSplitter
from lxml.etree import XMLSyntaxError
from markdown_it import MarkdownIt
from rq import get_current_job
from sqlalchemy import delete, select, update

from app.core.config import get_settings
from app.core.limits import MAX_DOCX_UNCOMPRESSED_BYTES
from app.core.logging import job_id_var, request_id_var
from app.db.session import get_sessionmaker
from app.models.document import Chunk, Document, DocumentStatus
from workers.embedding import embed_chunks

logger = logging.getLogger(__name__)


class UnprocessableDocumentError(ValueError):
    pass


@dataclass(frozen=True)
class EmbeddedChunk:
    ordinal: int
    text: str
    page: int | None
    section: str | None
    embedding: list[float]


# ============================================================
# Parse
# ============================================================


def parse_pdf(path: str) -> list[LCDocument]:
    """Extract text from a PDF, one LangChain Document per page."""

    with pymupdf.open(path) as pdf:
        return [
            LCDocument(page_content=text, metadata={"page": n})
            for n, page in enumerate(pdf, start=1)
            if (text := page.get_text("text").strip())
        ]


MAX_SECTION_LENGTH = 500

DOCX_HEADING_PATTERN = re.compile(r"Heading\s*([1-9])", re.IGNORECASE)


def _format_section_path(heading_path: list[tuple[int, str]]) -> str:
    """Keep the deepest heading levels that fit the database section limit."""
    section_parts = [title for _, title in heading_path]

    while len(section_parts) > 1 and len(" > ".join(section_parts)) > MAX_SECTION_LENGTH:
        section_parts.pop(0)

    if len(section_parts[0]) > MAX_SECTION_LENGTH:
        section_parts[0] = section_parts[0][: MAX_SECTION_LENGTH - 1].rstrip() + "…"

    return " > ".join(section_parts)


def parse_markdown(path: str) -> list[LCDocument]:
    """Extract Markdown content into section-level LangChain Documents."""

    source = Path(path).read_text(encoding="utf-8-sig")

    if not source.strip():
        return []

    lines = source.splitlines()
    tokens = MarkdownIt().parse(source)

    # Collect structural headings: (line_start, level, title).
    headings: list[tuple[int, int, str]] = []

    for index, token in enumerate(tokens):
        if token.type != "heading_open" or token.map is None:
            continue

        if index + 1 >= len(tokens):
            continue

        inline_token = tokens[index + 1]
        if inline_token.type != "inline":
            continue

        title = "".join(
            child.content
            for child in inline_token.children or []
            if child.type in {"text", "code_inline", "image"}
        ).strip()

        if not title:
            continue

        level = int(token.tag[1:])
        headings.append((token.map[0], level, title))

    # A Markdown document without headings is one document.
    if not headings:
        return [
            LCDocument(
                page_content=source.strip(),
                metadata={"section": None},
            )
        ]

    documents: list[LCDocument] = []

    # Preserve content before the first heading.
    preamble = "\n".join(lines[: headings[0][0]]).strip()
    if preamble:
        documents.append(
            LCDocument(
                page_content=preamble,
                metadata={"section": None},
            )
        )

    # Track the current heading hierarchy.
    heading_path: list[tuple[int, str]] = []

    for index, (start, level, title) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(lines)

        # Remove headings at the same or deeper level.
        while heading_path and heading_path[-1][0] >= level:
            heading_path.pop()

        heading_path.append((level, title))

        section = _format_section_path(heading_path)

        content = "\n".join(lines[start:end]).strip()

        if content:
            documents.append(
                LCDocument(
                    page_content=content,
                    metadata={"section": section},
                )
            )

    return documents


def parse_docx(path: str) -> list[LCDocument]:
    """Extract DOCX paragraphs into section-level Documents.

    Table-cell content is currently not extracted.
    """
    try:
        with ZipFile(path) as archive:
            uncompressed_size = sum(info.file_size for info in archive.infolist())
    except (BadZipFile, LargeZipFile) as exc:
        raise UnprocessableDocumentError("Unable to parse DOCX file.") from exc

    if uncompressed_size > MAX_DOCX_UNCOMPRESSED_BYTES:
        raise UnprocessableDocumentError("DOCX content expands beyond the allowed size.")

    try:
        source = DocxDocument(path)
        paragraphs = source.paragraphs

        if not any(paragraph.text.strip() for paragraph in paragraphs):
            return []

        headings: list[tuple[int, int, str]] = []

        for index, paragraph in enumerate(paragraphs):
            title = paragraph.text.strip()

            if not title:
                continue

            style = paragraph.style

            # Keep the paragraph content, but do not interpret it as a heading.
            if style is None:
                continue

            match = DOCX_HEADING_PATTERN.fullmatch(style.style_id or "")

            if match is None:
                match = DOCX_HEADING_PATTERN.fullmatch(style.name or "")

            if match is not None:
                level = int(match.group(1))
                headings.append((index, level, title))

        if not headings:
            content = "\n".join(paragraph.text for paragraph in paragraphs).strip()

            return [
                LCDocument(
                    page_content=content,
                    metadata={"section": None},
                )
            ]

        documents: list[LCDocument] = []

        preamble = "\n".join(paragraph.text for paragraph in paragraphs[: headings[0][0]]).strip()

        if preamble:
            documents.append(
                LCDocument(
                    page_content=preamble,
                    metadata={"section": None},
                )
            )

        heading_path: list[tuple[int, str]] = []

        for index, (start, level, title) in enumerate(headings):
            end = headings[index + 1][0] if index + 1 < len(headings) else len(paragraphs)

            while heading_path and heading_path[-1][0] >= level:
                heading_path.pop()

            heading_path.append((level, title))

            section = _format_section_path(heading_path)

            content = "\n".join(paragraph.text for paragraph in paragraphs[start:end]).strip()

            if content:
                documents.append(
                    LCDocument(
                        page_content=content,
                        metadata={"section": section},
                    )
                )

        return documents

    except (
        BadZipFile,
        OpcError,
        KeyError,
        XMLSyntaxError,
        ValueError,
        zlib.error,
    ) as exc:
        raise UnprocessableDocumentError("Unable to parse DOCX file.") from exc


def parse_document(path: str, content_type: str) -> list[LCDocument]:
    """Dispatch document parsing based on its canonical MIME type."""

    normalized = content_type.split(";", maxsplit=1)[0].strip().lower()

    if normalized in {"application/pdf", "pdf"}:
        return parse_pdf(path)

    if normalized == "text/markdown":
        return parse_markdown(path)

    if normalized == ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"):
        return parse_docx(path)

    raise UnprocessableDocumentError("Unsupported document type.")


# ============================================================
# Chunk (baseline vs advanced)
# ============================================================


@lru_cache(maxsize=1)
def _get_splitter() -> RecursiveCharacterTextSplitter:
    settings = get_settings()
    return RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )


def chunk_baseline(docs: list[LCDocument]) -> list[LCDocument]:
    """Fixed-size character windows; ignores paragraph/sentence boundaries.

    Never crosses page boundaries (each page is chunked separately).
    """

    settings = get_settings()
    size = settings.chunk_size
    step = size - settings.chunk_overlap
    chunks: list[LCDocument] = []

    for doc in docs:
        text = doc.page_content

        for start in range(0, len(text), step):
            chunks.append(
                LCDocument(
                    page_content=text[start : start + size],
                    metadata=dict(doc.metadata),
                )
            )

            if start + size >= len(text):
                break

    return chunks


def chunk_advanced(docs: list[LCDocument]) -> list[LCDocument]:
    """Recursive split: paragraph → line → sentence → word."""

    return _get_splitter().split_documents(docs)


CHUNKERS: dict[str, Callable[[list[LCDocument]], list[LCDocument]]] = {
    "baseline": chunk_baseline,
    "advanced": chunk_advanced,
}


# ============================================================
# Parse → Chunk → Embed
# ============================================================


def process_file(
    path: str,
    content_type: str,
    timings: dict[str, float] | None = None,
) -> list[EmbeddedChunk]:
    """Parse, chunk and embed a local document."""

    strategy = get_settings().chunk_strategy

    t0 = time.perf_counter()
    if timings is not None:
        timings["_current_step"] = 1.0

    try:
        docs = parse_document(path, content_type)
    finally:
        t1 = time.perf_counter()
        if timings is not None:
            timings["parse_seconds"] = t1 - t0

    if timings is not None:
        timings["_parse_completed"] = 1.0
        timings["_current_step"] = 2.0

    try:
        chunks = CHUNKERS[strategy](docs)
    finally:
        t2 = time.perf_counter()
        if timings is not None:
            timings["chunk_seconds"] = t2 - t1

    if timings is not None:
        timings["_chunk_completed"] = 1.0

    if not chunks:
        if timings is not None:
            timings["embed_seconds"] = 0.0
        return []

    texts = [c.page_content for c in chunks]

    if timings is not None:
        timings["_current_step"] = 3.0

    try:
        embeddings = embed_chunks(texts) if timings is None else embed_chunks(texts, timings)
    finally:
        t3 = time.perf_counter()
        if timings is not None:
            timings["embed_seconds"] = t3 - t2

    if timings is not None:
        timings["_embed_completed"] = 1.0

    logger.info(
        "timing parse=%.2fs chunk=%.2fs embed=%.2fs chunks=%d (%.1f chunk/s embed)",
        t1 - t0,
        t2 - t1,
        t3 - t2,
        len(chunks),
        len(chunks) / max(t3 - t2, 1e-9),
    )

    return [
        EmbeddedChunk(
            ordinal=i,
            text=c.page_content,
            page=c.metadata.get("page"),
            section=c.metadata.get("section"),
            embedding=emb,
        )
        for i, (c, emb) in enumerate(zip(chunks, embeddings, strict=True))
    ]


# ============================================================
# Failure handling
# ============================================================


PERMANENT_ERRORS = (FileNotFoundError, LookupError, ValueError)
_INGESTION_STEP_DEFINITIONS = (
    ("parse", 1.0, "_parse_completed", "parse_seconds"),
    ("chunk", 2.0, "_chunk_completed", "chunk_seconds"),
    ("embed", 3.0, "_embed_completed", "embed_seconds"),
    ("persist", 4.0, "_persist_completed", "persist_seconds"),
)


def _build_step_metrics(
    timings: dict[str, float] | None,
    *,
    completed_steps: set[str] | None = None,
) -> list[dict[str, str | int]]:
    if timings is None:
        return []

    completed_steps = completed_steps if completed_steps is not None else set()
    current_step = timings.get("_current_step")
    steps: list[dict[str, str | int]] = []

    for name, step_id, marker, duration_key in _INGESTION_STEP_DEFINITIONS:
        completed = timings.get(marker) == 1.0 or name in completed_steps
        failed = not completed and current_step == step_id

        if not completed and not failed:
            continue

        duration_seconds = max(0.0, timings.get(duration_key, 0.0))

        steps.append(
            {
                "name": name,
                "status": "completed" if completed else "failed",
                "duration_ms": round(duration_seconds * 1000),
            }
        )

    return steps


def safe_failure_message(error: Exception, retry: bool) -> str:
    if isinstance(error, UnprocessableDocumentError):
        return str(error)
    if isinstance(error, FileNotFoundError):
        return "The uploaded file is no longer available."
    if isinstance(error, PERMANENT_ERRORS):
        return "The document could not be processed."
    if retry:
        return "Processing failed temporarily and will be retried."
    return "Processing failed because of an internal error."


def _record_failure(
    document_id: uuid.UUID,
    attempt: int,
    error: Exception,
    retry: bool,
    *,
    timings: dict[str, float] | None = None,
    elapsed_ms: int = 0,
) -> bool:
    with get_sessionmaker()() as db:
        result = db.execute(
            update(Document)
            .where(
                Document.id == document_id,
                Document.status == DocumentStatus.PROCESSING,
                Document.attempts == attempt,
            )
            .values(
                status=DocumentStatus.QUEUED if retry else DocumentStatus.FAILED,
                error=safe_failure_message(error, retry),
                processing_ms=Document.processing_ms + max(0, elapsed_ms),
                steps=_build_step_metrics(timings),
            )
        )
        db.commit()
        return result.rowcount == 1


# ============================================================
# RQ entrypoint
# ============================================================


def process_document(
    document_id: str,
    timings: dict[str, float] | None = None,
) -> None:
    """Execute the complete ingestion pipeline for one document."""

    rq_job = get_current_job()
    job_meta = rq_job.meta if rq_job is not None else {}

    request_id = job_meta.get("request_id") if isinstance(job_meta, dict) else None

    if not isinstance(request_id, str) or not request_id.strip():
        request_id = None

    request_token = request_id_var.set(request_id)
    job_token = job_id_var.set(document_id)

    try:
        _process_document(document_id, timings)
    finally:
        job_id_var.reset(job_token)
        request_id_var.reset(request_token)


def _process_document(
    document_id: str,
    timings: dict[str, float] | None = None,
) -> None:
    rq_job = get_current_job()
    rq_has_retries = rq_job is not None and rq_job.should_retry

    if timings is None:
        timings = {}

    attempt: int | None = None
    attempt_started_at: float | None = None

    settings = get_settings()
    max_attempts = 1 + settings.job_max_retries
    strategy = settings.chunk_strategy

    try:
        document_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise ValueError(f"Invalid document ID: {document_id}") from exc

    try:
        # Step 1: Load and claim Document
        with get_sessionmaker()() as db:
            document = db.execute(
                select(Document).where(Document.id == document_uuid).with_for_update()
            ).scalar_one_or_none()

            if document is None:
                raise LookupError(f"Document not found: {document_id}")

            if document.status != DocumentStatus.QUEUED:
                logger.info(
                    "Document is not queued, skipping",
                    extra={"step": "skip", "status": document.status.value},
                )
                return

            if document.attempts >= max_attempts:
                document.status = DocumentStatus.FAILED
                document.error = (
                    document.error
                    or f"Ingestion did not finish after {document.attempts} attempts."
                )
                db.commit()
                logger.warning("Document attempt budget exhausted", extra={"step": "skip"})
                return

            document.attempts += 1
            document.status = DocumentStatus.PROCESSING
            document.error = None

            storage_path = document.storage_path
            content_type = document.content_type

            db.commit()
            attempt = document.attempts
            attempt_started_at = time.perf_counter()

        logger.info(
            "Document processing started",
            extra={"step": "start", "strategy": strategy},
        )

        # Step 2: Locate file on Docker volume
        file_path = Path(storage_path)

        if not file_path.is_file():
            raise FileNotFoundError(f"Document file not found: {storage_path}")

        # Step 3: Parse → Chunk → Embed
        embedded_chunks = process_file(
            str(file_path),
            content_type,
            timings=timings,
        )

        if not embedded_chunks:
            raise UnprocessableDocumentError("No extractable text found in the document.")

        logger.info(
            "Document processing completed",
            extra={
                "step": "process_file",
                "strategy": strategy,
                "chunk_count": len(embedded_chunks),
            },
        )
        timings["_current_step"] = 4.0
        persist_started = time.perf_counter()

        assert attempt_started_at is not None

        with get_sessionmaker()() as db:
            document = db.execute(
                select(Document).where(Document.id == document_uuid).with_for_update()
            ).scalar_one_or_none()

            if document is None:
                raise LookupError(f"Document was deleted during processing: {document_id}")

            if document.status != DocumentStatus.PROCESSING or document.attempts != attempt:
                logger.warning(
                    "Document claim was superseded, discarding result",
                    extra={"step": "superseded"},
                )
                return

            db.execute(delete(Chunk).where(Chunk.document_id == document_uuid))

            db.add_all(
                [
                    Chunk(
                        document_id=document_uuid,
                        ordinal=item.ordinal,
                        text=item.text,
                        page=item.page,
                        section=item.section,
                        embedding=item.embedding,
                    )
                    for item in embedded_chunks
                ]
            )

            document.status = DocumentStatus.READY
            document.error = None

            db.flush()

            timings["persist_seconds"] = time.perf_counter() - persist_started

            elapsed_seconds = time.perf_counter() - attempt_started_at
            elapsed_ms = round(elapsed_seconds * 1000)

            document.processing_ms = (document.processing_ms or 0) + elapsed_ms

            document.steps = _build_step_metrics(
                timings,
                completed_steps={"persist"},
            )

            db.commit()

        timings["total_seconds"] = elapsed_seconds

        logger.info(
            "Document ingestion succeeded",
            extra={
                "rate_limit_wait_seconds": (
                    timings.get("rate_limit_wait_seconds") if timings else None
                ),
                "retry_wait_seconds": timings.get("retry_wait_seconds") if timings else None,
                "step": "done",
                "strategy": strategy,
                "chunk_count": len(embedded_chunks),
                "duration_ms": elapsed_ms,
                "total_seconds": elapsed_seconds,
                "parse_seconds": timings.get("parse_seconds") if timings else None,
                "chunk_seconds": timings.get("chunk_seconds") if timings else None,
                "embed_seconds": timings.get("embed_seconds") if timings else None,
                "persist_seconds": timings.get("persist_seconds") if timings else None,
            },
        )

    except Exception as exc:
        if attempt is None or attempt_started_at is None:
            logger.exception("Document ingestion failed", extra={"step": "failed"})
            raise

        retry = rq_has_retries and attempt < max_attempts and not isinstance(exc, PERMANENT_ERRORS)
        try:
            elapsed_ms = round((time.perf_counter() - attempt_started_at) * 1000)

            recorded = _record_failure(
                document_uuid,
                attempt,
                exc,
                retry,
                timings=timings,
                elapsed_ms=elapsed_ms,
            )
        except Exception:
            logger.exception(
                "Failed to update document failure status",
                extra={"step": "mark_failed"},
            )
            raise exc from None

        logger.exception(
            "Document ingestion failed",
            extra={"step": "failed", "status": "queued" if retry else "failed"},
        )

        if retry and recorded:
            raise
