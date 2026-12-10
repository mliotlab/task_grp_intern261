"""Sequential research execution, checkpoint/resume and timing capture (ERA-66A)."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.api_client import ResearchClient, SubmissionUnknownError
from eval.judge import Judge
from eval.latency import latency_summary
from eval.schemas import HarnessError, Options, Question, Result, Snapshot
from eval.scoring import coverage_summary, pin_judge_config, score_results
from eval.storage import RunStore, read_json, write_json

TERMINAL = {"succeeded", "failed", "cancelled"}
DAILY_QUOTA_ERROR = "Gemini daily quota exhausted."


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def is_daily_quota_error(error: str | None) -> bool:
    return error == DAILY_QUOTA_ERROR


def server_timings(snapshot: Snapshot) -> dict[str, float]:
    timings: dict[str, float] = {}
    if snapshot.processing_ms is not None:
        timings["processing_ms"] = snapshot.processing_ms
    raw = (snapshot.created_at, snapshot.started_at, snapshot.finished_at)
    if not all(raw):
        return timings
    try:
        created, started, finished = (
            datetime.fromisoformat(v.replace("Z", "+00:00")) for v in raw if v
        )
    except ValueError:
        return timings
    if any(ts.tzinfo is None for ts in (created, started, finished)):
        return timings
    if not created <= started <= finished:
        return timings
    timings.update(
        server_e2e_ms=(finished - created).total_seconds() * 1000,
        queue_wait_ms=(started - created).total_seconds() * 1000,
        server_run_ms=(finished - started).total_seconds() * 1000,
    )
    return timings


def _poll_until_terminal(
    result: Result,
    question: Question,
    api: ResearchClient,
    store: RunStore,
    options: Options,
    start: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> str | None:
    assert result.job_id is not None
    deadline = clock() + options.job_timeout
    while clock() < deadline:
        try:
            snapshot = api.poll(result.job_id, max(0.001, deadline - clock()))
        except HarnessError as exc:
            result.error = str(exc)
            store.save(result)
            raise
        if snapshot.job_id != result.job_id or snapshot.question != question.question:
            result.error = "Research response does not match submitted job/question."
            store.save(result)
            raise HarnessError(result.error)
        result.snapshot, result.observed_at = snapshot, utc_now()
        if snapshot.status in TERMINAL:
            result.research_status = snapshot.status
            empty_report = not (snapshot.report_markdown or "").strip()
            if snapshot.status == "succeeded" and empty_report:
                result.error = "Succeeded job returned an empty report."
                result.judge_status = "skipped_no_report"
            else:
                result.error = snapshot.error
                if snapshot.status != "succeeded":
                    result.judge_status = "skipped_no_report"
            result.client_e2e_ms = (
                None if result.resumed_poll else round((clock() - start) * 1000, 3)
            )
            for key, value in server_timings(snapshot).items():
                setattr(result, key, value)
            store.save(result)
            return "generator_daily_quota" if is_daily_quota_error(snapshot.error) else None
        store.save(result)
        sleep(min(options.poll_interval, max(0.0, deadline - clock())))
    result.research_status = "polling_timeout"
    result.error = "Harness polling deadline exceeded; backend outcome is not known."
    store.save(result)
    return "polling_timeout"


def execute(
    questions: list[Question],
    api: ResearchClient,
    collection_id: str,
    store: RunStore,
    options: Options,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    stopped, submitted_now = None, 0
    for question in questions:
        result = store.load(question.id) or Result(question=question)
        if result.question != question:
            raise HarnessError("Question checkpoint does not match dataset.")
        if result.research_status in TERMINAL:
            continue
        if result.research_status in {"submitting", "submission_unknown"}:
            result.research_status = "submission_unknown"
            store.save(result)
            stopped = "submission_unknown"
            break
        resumed = result.job_id is not None
        start = clock()
        if not resumed:
            if options.max_jobs is not None and submitted_now >= options.max_jobs:
                stopped = "max_jobs_reached"
                break
            submitted_now += 1
            result.research_status, result.submitted_at = "submitting", utc_now()
            store.save(result)
            try:
                result.job_id = api.submit(question, collection_id)
            except SubmissionUnknownError as exc:
                result.research_status, result.error = "submission_unknown", str(exc)
                store.save(result)
                stopped = "submission_unknown"
                break
            except HarnessError as exc:
                result.research_status, result.error = "pending", str(exc)
                store.save(result)
                raise
            result.research_status = "submitted"
            store.save(result)
        result.research_status, result.resumed_poll, result.error = "submitted", resumed, None
        stopped = _poll_until_terminal(result, question, api, store, options, start, clock, sleep)
        if stopped:
            break
    return summarize(store, questions, stopped)


def load_saved_results(store: RunStore, questions: list[Question]) -> list[Result]:
    results = [store.load(q.id) or Result(question=q) for q in questions]
    if any(
        result.question != question for result, question in zip(results, questions, strict=True)
    ):
        raise HarnessError("Question checkpoint does not match dataset.")
    return results


def summarize(
    store: RunStore,
    questions: list[Question],
    stopped: str | None,
    judge_stopped: str | None = None,
) -> dict[str, Any]:
    all_results = load_saved_results(store, questions)
    summary = {
        "mode": store.manifest["identity"]["mode"],
        "question_count": len(questions),
        "research_counts": dict(Counter(r.research_status for r in all_results)),
        "stopped_reason": stopped,
        "judge_stopped_reason": judge_stopped,
        "research_complete": all(r.research_status in TERMINAL for r in all_results),
        "latency_ms": latency_summary(all_results),
        **coverage_summary(store, all_results),
        "updated_at": utc_now(),
    }
    write_json(store.root / "summary.json", summary)
    return summary


def open_saved_run(out: Path) -> tuple[RunStore, list[Question]]:
    """Load the original run selection without reconnecting to Research API."""
    identity = read_json(out / "manifest.json").get("identity")
    if not isinstance(identity, dict) or identity.get("mode") not in ("mock", "live"):
        raise HarnessError("Checkpoint has no valid run identity.")
    records = identity.get("questions")
    if not isinstance(records, list) or not records:
        raise HarnessError("Checkpoint has no saved question list.")
    questions = [Question.model_validate(record) for record in records]
    if len({question.id.casefold() for question in questions}) != len(questions):
        raise HarnessError("Checkpoint contains duplicate question IDs.")
    return RunStore(out, identity, {}, resume=True), questions


def judge_saved_run(
    store: RunStore, questions: list[Question], judge: Judge, max_judges: int | None
) -> dict[str, Any]:
    summary_path = store.root / "summary.json"
    stopped = read_json(summary_path).get("stopped_reason") if summary_path.exists() else None
    results = load_saved_results(store, questions)
    pin_judge_config(store, judge)
    judge_stop = score_results(store, results, judge, max_judges)
    return summarize(store, questions, stopped, judge_stop)


def run_research(
    questions: list[Question],
    api: ResearchClient,
    collection_id: str,
    out: Path,
    identity: dict[str, Any],
    metadata: dict[str, Any],
    options: Options,
    resume: bool = False,
    *,
    judge: Judge | None = None,
    max_judges: int | None = None,
    **timing: Any,
) -> dict[str, Any]:
    inventory = api.preflight(collection_id, questions)
    full_identity = {
        **identity,
        "questions": [q.model_dump() for q in questions],
        "collection_id": collection_id,
        "inventory": inventory,
    }
    store = RunStore(out, full_identity, metadata, resume)
    if judge is not None:
        pin_judge_config(store, judge)
    try:
        summary = execute(questions, api, collection_id, store, options, **timing)
    except HarnessError:
        summarize(store, questions, "execution_error")
        raise
    if judge is not None:
        # Có thể chấm các report sẵn có dù pha research dừng vì quota hoặc max_jobs.
        return judge_saved_run(store, questions, judge, max_judges)
    return summary
