"""Export citation occurrences from saved reports for manual audit."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from bisect import bisect_right
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path
from uuid import UUID

import httpx
from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from pydantic import ValidationError

from eval.api_client import APIError, ChunkSource, ResearchAPI
from eval.runner import load_saved_results, open_saved_run
from eval.schemas import HarnessError, Result

MARKERS = re.compile(r"\[([0-9]{1,6}(?:[ \t]*,[ \t]*[0-9]{1,6})*)\]")
SENTENCE_BREAK = re.compile(r"(?<=[.!?。！？])\s+(?!\s|\[)")
COLUMNS = (
    "question_id",
    "job_id",
    "occurrence_index",
    "marker",
    "claim_context",
    "chunk_id",
    "document_id",
    "filename",
    "page",
    "section",
    "chunk_text",
    "source_fetch_error",
    "occurrence_warning",
    "supported_manual",
    "reviewer_notes",
)


def citation_occurrences(report: str, known: set[str]) -> Iterator[tuple[str, str, str]]:
    md = MarkdownIt("commonmark")
    env: dict = {}
    blocks = md.parse(report, env)
    references = env.get("references", {})
    matches: list[tuple[int, str, str]] = []

    def collect(state: StateInline, silent: bool, *, escaped: bool = False) -> bool:
        if silent or state.linkLevel or state.src != block.content:
            return False
        if escaped and state.src[state.pos] != "\\":
            return False
        match = MARKERS.match(state.src, state.pos + int(escaped))
        if match is None:
            return False
        digits = match[1]
        # Backend escape marker khi trùng định nghĩa link. Giữ dòng để người audit xác nhận.
        if escaped and (digits not in references or f"[{digits}]" not in known):
            return False
        start = state.pos
        warning = "escaped_reference_candidate" if escaped else ""
        matches.extend((start, f"[{int(value)}]", warning) for value in digits.split(","))
        state.push("text", "", 0).content = match[0]
        state.pos = match.end()
        return True

    md.inline.ruler.after("link", "audit_marker", collect)
    md.inline.ruler.before("escape", "audit_escaped_marker", partial(collect, escaped=True))
    for block in blocks:
        if block.type != "inline":
            continue
        matches.clear()
        md.inline.parse(block.content, md, env, [])
        starts = [0, *(match.end() for match in SENTENCE_BREAK.finditer(block.content))]
        for offset, marker, warning in matches:
            if marker in known:
                index = bisect_right(starts, offset)
                end = starts[index] if index < len(starts) else len(block.content)
                yield marker, block.content[starts[index - 1] : end].strip(), warning


def _fetch_source(
    fetch_chunk: Callable[[UUID], ChunkSource], chunk_id: UUID
) -> tuple[ChunkSource | None, str]:
    try:
        return fetch_chunk(chunk_id), ""
    except APIError as exc:
        return None, f"http_{exc.status}" if exc.status else "network_error"
    except HarnessError:
        return None, "invalid_response"


def _csv_text(value: str | None) -> str:
    text = value or ""
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def audit_rows(
    results: Sequence[Result], fetch_chunk: Callable[[UUID], ChunkSource] | None = None
) -> Iterator[tuple]:
    cache: dict[UUID, tuple[ChunkSource | None, str]] = {}
    for result in results:
        snapshot = result.snapshot
        if result.research_status != "succeeded" or not snapshot or not snapshot.citations:
            continue
        by_marker = {citation.marker: citation for citation in snapshot.citations}
        occurrences = citation_occurrences(snapshot.report_markdown or "", set(by_marker))
        for index, (marker, context, warning) in enumerate(occurrences, start=1):
            citation = by_marker[marker]
            chunk_id = citation.chunk_id
            chunk_text, error = "Đoạn nguồn giả lập (mock).", ""
            if fetch_chunk is not None:
                # Cache theo chunk, nhưng mỗi lần marker xuất hiện vẫn có một dòng riêng.
                if chunk_id not in cache:
                    cache[chunk_id] = _fetch_source(fetch_chunk, chunk_id)
                source, error = cache[chunk_id]
                if source is None:
                    chunk_text = ""
                elif source.id != chunk_id or source.document_id != citation.document_id:
                    chunk_text, error = "", "source_mismatch"
                else:
                    chunk_text = source.text
            yield (
                result.question.id,
                result.job_id,
                index,
                marker,
                _csv_text(context),
                chunk_id,
                citation.document_id,
                _csv_text(citation.filename),
                citation.page,
                _csv_text(citation.section),
                _csv_text(chunk_text),
                error,
                warning,
                "",
                "",
            )


def export_csv(
    path: Path, results: Sequence[Result], fetch_chunk: Callable[[UUID], ChunkSource] | None = None
) -> int:
    if path.exists():
        raise HarnessError(
            "Citation CSV already exists. Choose a new --csv-out to keep audit notes."
        )
    rows = list(audit_rows(results, fetch_chunk))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(COLUMNS)
            writer.writerows(rows)
    except FileExistsError:
        raise HarnessError("Citation CSV already exists. Choose a new --csv-out.") from None
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Existing eval run directory.")
    parser.add_argument("--csv-out", type=Path, help="Defaults to <out>/citations.csv.")
    parser.add_argument(
        "--api-url", default="http://localhost:8000", help="Saved Research API URL."
    )
    args = parser.parse_args(argv)
    path = args.csv_out or args.out / "citations.csv"
    try:
        store, questions = open_saved_run(args.out)
        results = load_saved_results(store, questions)
        identity = store.manifest["identity"]
        if identity["mode"] == "mock":
            count = export_csv(path, results)
        else:
            password, account = os.getenv("EVAL_PASSWORD"), identity.get("account")
            if not password or not isinstance(account, str) or not account:
                raise HarnessError("Live export requires EVAL_PASSWORD and the saved eval account.")
            url = httpx.URL(args.api_url)
            saved_url = identity.get("api_url")
            if (
                url.scheme not in {"http", "https"}
                or url.username
                or url.password
                or not isinstance(saved_url, str)
                or url != httpx.URL(saved_url)
            ):
                raise HarnessError("Use --api-url matching the saved run's Research API URL.")
            with httpx.Client(base_url=url, follow_redirects=False) as client:
                count = export_csv(path, results, ResearchAPI(client, account, password).get_chunk)
    except HarnessError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValidationError, httpx.InvalidURL):
        print("Cannot export citations from this checkpoint.", file=sys.stderr)
        return 2
    print(f"Exported {count} citation occurrences: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
