"""Validate report structure and source references, not semantic claim correctness."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline

from app.schemas.research import CitationOut
from workers.llm.base import LLMEvidence
from workers.llm.prompts import CANONICAL_NO_EVIDENCE_REPORT, REPORT_HEADINGS

if TYPE_CHECKING:
    from workers.research.pipeline import Evidence

logger = logging.getLogger(__name__)
INVALID_CITATION_TAG = "[trích dẫn không hợp lệ]"
NUMERIC_MARKER = re.compile(r"\[[0-9][0-9,; \t-]*\]")
MARKER_LIST = re.compile(r"[0-9]+(?:\s*,\s*[0-9]+)*")


class ReportContractError(ValueError):
    """Invalid headings, abstention or references; worker must not save as a valid report."""


@dataclass(frozen=True)
class CitationValidationResult:
    report_markdown: str
    citations: list[dict[str, Any]]
    invalid_markers: tuple[str, ...] = ()
    is_abstention: bool = False


def deduplicate_evidence(evidence: Sequence[Evidence]) -> list[Evidence]:
    """Keep the first occurrence of each chunk, preserving LLM source numbering."""
    seen: set[str] = set()
    result: list[Evidence] = []
    for item in evidence:
        if item.chunk_id not in seen:
            seen.add(item.chunk_id)
            result.append(item)
    return result


def to_llm_evidence(evidence: Sequence[Evidence]) -> list[LLMEvidence]:
    return [
        LLMEvidence(
            chunk_id=item.chunk_id,
            document_id=item.document_id,
            filename=item.filename,
            text=item.text,
            page=item.page,
            section=item.section,
        )
        for item in evidence
    ]


def _find_markers(markdown: str) -> tuple[list[tuple[int, int, str]], set[str]]:
    """Use CommonMark's link/code rules, recording offsets for safe text replacement."""
    md = MarkdownIt("commonmark")
    env: dict[str, Any] = {}
    tokens = md.parse(markdown, env)
    headings = [
        tokens[i + 1].content
        for i, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag == "h2" and token.level == 0
    ]
    if headings != list(REPORT_HEADINGS):
        raise ReportContractError("Report must contain the three Vietnamese sections in order.")

    # Mask block code and reference definitions without changing character offsets.
    lines = markdown.splitlines(keepends=True)
    ranges = [
        token.map
        for token in tokens
        if token.type in {"fence", "code_block", "html_block"} and token.map
    ]
    ranges.extend(ref["map"] for ref in env.get("references", {}).values())
    for start, end in ranges:
        for index in range(start, end):
            lines[index] = "".join("\n" if char == "\n" else " " for char in lines[index])
    source = "".join(lines)
    markers: list[tuple[int, int, str]] = []

    def citation_rule(state: StateInline, silent: bool) -> bool:
        # Real links take precedence. Ignore nested labels in links/images.
        if silent or state.linkLevel or state.src != source:
            return False
        match = NUMERIC_MARKER.match(state.src, state.pos)
        if match is None:
            return False
        markers.append((match.start(), match.end(), match.group()))
        state.push("text", "", 0).content = match.group()
        state.pos = match.end()
        return True

    md.inline.ruler.after("link", "research_citation", citation_rule)
    md.inline.parse(source, md, env, [])
    return markers, set(env.get("references", {}))


def normalize_and_validate_citations(
    report_markdown: str,
    unique_evidence: Sequence[Evidence],
) -> CitationValidationResult:
    report = report_markdown.strip()
    if report == CANONICAL_NO_EVIDENCE_REPORT:
        return CitationValidationResult(report, [], is_abstention=True)
    markers, reference_labels = _find_markers(report)
    citations: dict[str, dict[str, Any]] = {}
    invalid: list[str] = []
    edits: list[tuple[int, int, str]] = []
    for start, end, marker in markers:
        raw = marker[1:-1]
        if not MARKER_LIST.fullmatch(raw):
            raise ReportContractError("Unsupported numeric citation syntax; use [n] or [1, 2].")
        replacements = []
        for number in raw.split(","):
            digits = number.strip()
            # Bound integer parsing, but still treat huge numbers as invalid citations.
            index = int(digits) if len(digits) <= 6 else 0
            if not 1 <= index <= len(unique_evidence):
                invalid.append(f"[{digits}]")
                replacements.append(INVALID_CITATION_TAG)
                continue
            item = unique_evidence[index - 1]
            key = f"[{index}]"
            citations.setdefault(
                key,
                CitationOut(
                    marker=key,
                    document_id=item.document_id,
                    chunk_id=item.chunk_id,
                    filename=item.filename,
                    page=item.page,
                    section=item.section,
                ).model_dump(mode="json"),
            )
            replacements.append(key)
        # Commas avoid full reference links ([1][2]); an escaped opening bracket
        # also prevents shortcut links when a matching [n]: definition exists.
        rendered = [
            f"\\{item}" if item[1:-1].upper() in reference_labels else item for item in replacements
        ]
        edits.append((start, end, ", ".join(rendered)))
    if not citations:
        raise ReportContractError("Report has no valid citations and is not canonical abstention.")
    for start, end, replacement in reversed(edits):
        report = report[:start] + replacement + report[end:]
    if invalid:
        logger.warning("Report contains %d invalid citation markers", len(invalid))
    return CitationValidationResult(report, list(citations.values()), tuple(invalid))
