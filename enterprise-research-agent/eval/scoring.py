"""Second-phase scoring and coverage summaries for saved research results."""

from collections import Counter
from statistics import mean
from typing import Any

from eval.judge import Judge, JudgeError, JudgeQuotaError, plain_text
from eval.prompts import (
    CANONICAL_NO_EVIDENCE_REPORT,
    JUDGE_PROMPT_SHA256,
    JUDGE_PROMPT_VERSION,
)
from eval.schemas import HarnessError, JudgeResult, Result, ScoredAssessment
from eval.storage import RunStore, write_json

SCORED = {"completed", "rule_scored"}


def pin_judge_config(store: RunStore, judge: Judge) -> None:
    config = {
        "judge_mode": judge.mode,
        "judge_model": judge.model,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "judge_prompt_sha256": JUDGE_PROMPT_SHA256,
    }
    previous = store.manifest.get("judge_config")
    if previous is not None and previous != config:
        raise HarnessError("Judge configuration changed. Use the original judge or a new run.")
    if previous is None:
        # Khóa cấu hình Judge riêng để lượt thu report không cần biết model chấm.
        store.manifest["judge_config"] = config
        write_json(store.root / "manifest.json", store.manifest)


def _score_report(judge: Judge, result: Result, report: str) -> JudgeResult:
    assessments = judge.score(result.question, report).assessments
    expected = list(range(1, len(result.question.key_points) + 1))
    if sorted(item.key_point_index for item in assessments) != expected:
        raise JudgeError("Judge output must assess each key point exactly once.")
    normalized = plain_text(report)
    scored = []
    for item in sorted(assessments, key=lambda item: item.key_point_index):
        excerpt = plain_text(item.report_excerpt) if item.covered else ""
        verified = (bool(excerpt) and excerpt in normalized) if item.covered else None
        scored.append(ScoredAssessment(**item.model_dump(), excerpt_verified=verified))
    return JudgeResult(
        score_source=judge.mode,
        coverage=sum(item.covered for item in scored) / len(expected),
        verified_coverage=(
            sum(item.covered and item.excerpt_verified is True for item in scored) / len(expected)
        ),
        assessments=scored,
    )


def score_results(
    store: RunStore, results: list[Result], judge: Judge, max_judges: int | None
) -> str | None:
    attempted, stopped = 0, None
    for result in results:
        if result.research_status != "succeeded" or result.judge_status in SCORED:
            continue
        snapshot = result.snapshot
        report = (snapshot.report_markdown or "").strip() if snapshot else ""
        result.judge_result, result.judge_error = None, None
        if not report or snapshot is None:
            result.judge_status = "skipped_no_report"
        elif not snapshot.citations and (
            report.replace("\r\n", "\n").replace("\r", "\n") == CANONICAL_NO_EVIDENCE_REPORT
        ):
            result.judge_status = "rule_scored"
            result.judge_result = JudgeResult(
                score_source="rule_canonical_abstention", coverage=0, verified_coverage=0
            )
        else:
            if stopped is None and max_judges is not None and attempted >= max_judges:
                stopped = "max_judges_reached"
            if stopped is None:
                attempted += 1
                try:
                    result.judge_result = _score_report(judge, result, report)
                except JudgeQuotaError as exc:
                    stopped = exc.reason
                except JudgeError as exc:
                    result.judge_status, result.judge_error = "failed", str(exc)
                else:
                    result.judge_status = "completed"
            if stopped is not None:
                result.judge_status, result.judge_error = "deferred", stopped
        store.save(result)
    return stopped


def _verified_item_coverage(judge_result: JudgeResult) -> float:
    if judge_result.verified_coverage is not None:
        return judge_result.verified_coverage
    if not judge_result.assessments:
        return judge_result.coverage
    verified_hits = sum(
        assessment.covered and assessment.excerpt_verified is True
        for assessment in judge_result.assessments
    )
    return verified_hits / len(judge_result.assessments)


def coverage_summary(store: RunStore, results: list[Result]) -> dict[str, Any]:
    scored, verified_scored, terminal_zero = [], [], 0
    unverified = 0
    for item in results:
        if item.research_status in {"failed", "cancelled"} or (
            item.research_status == "succeeded" and item.judge_status == "skipped_no_report"
        ):
            terminal_zero += 1
        elif (
            item.research_status == "succeeded"
            and item.judge_status in SCORED
            and item.judge_result is not None
        ):
            scored.append(item.judge_result.coverage)
            verified_scored.append(_verified_item_coverage(item.judge_result))
            unverified += sum(a.excerpt_verified is False for a in item.judge_result.assessments)

    config = store.manifest.get("judge_config") or {}
    unknown = len(results) - len(scored) - terminal_zero
    complete = bool(config) and bool(results) and unknown == 0
    report = mean(scored) if scored else None
    end_to_end = sum(scored) / len(results) if complete else None
    verified_report = mean(verified_scored) if verified_scored else None
    verified_end_to_end = sum(verified_scored) / len(results) if complete else None
    automated_pass = None
    if (
        end_to_end is not None
        and len(results) >= 30
        and unverified == 0
        and store.manifest["identity"]["mode"] == "live"
        and config.get("judge_mode") == "gemini"
    ):
        automated_pass = end_to_end >= 0.70
    return {
        "judge_counts": dict(Counter(item.judge_status for item in results)),
        "judge_implemented": bool(config),
        "evaluation_complete": complete,
        "scored_count": len(scored),
        "unknown_count": unknown,
        "unverified_excerpt_count": unverified,
        "coverage": report,
        "report_coverage": report,
        "end_to_end_coverage": end_to_end,
        "verified_report_coverage": verified_report,
        "verified_end_to_end_coverage": verified_end_to_end,
        "automated_coverage_passed": automated_pass,
        "nfr02_passed": None,  # Nghiệm thu cần kết quả đối chiếu thủ công ở ERA-67.
    }
