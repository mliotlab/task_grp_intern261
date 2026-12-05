"""Report-quality evaluation (NFR-01, NFR-02, NFR-03).

    python eval/run_eval.py --dataset eval/datasets/v1 --api-url http://localhost:8000

`<dataset>/questions.jsonl`, one object per line:
    {"id": "q01", "question": "...", "key_points": ["...", "..."], "source_documents": ["file.pdf"]}

For each question the harness submits a research job, polls until it finishes, then scores:
  - coverage  : share of key_points covered by the report (LLM-as-judge)   → target ≥ 70 %
  - latency   : end-to-end job duration                                    → p95 ≤ 3 min
and samples citations into a CSV for the manual citation-accuracy check (NFR-01, ≥ 50 citations).

ERA-66A CLI: python -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode mock.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
from google import genai
from google.genai import types
from pydantic import ValidationError

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.api_client import FakeResearchAPI, ResearchAPI
from eval.judge import DEFAULT_JUDGE_MODEL, MAX_JUDGE_RPM, GeminiJudge, Judge, MockJudge
from eval.runner import judge_saved_run, open_saved_run, run_research
from eval.schemas import HarnessError, Options, load_questions, resolve_dataset_path

EVAL_DIR = Path(__file__).resolve().parent


def git_commit_sha() -> str | None:
    git = shutil.which("git")
    if not git:
        return None
    try:
        # Fixed argv with resolved executable; no shell or user input.
        return subprocess.check_output(  # noqa: S603
            [git, "rev-parse", "HEAD"], cwd=EVAL_DIR.parent, text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _make_judge(mode: str, args: argparse.Namespace, resources: ExitStack) -> Judge:
    if mode == "mock":
        return MockJudge()
    key = (os.getenv("EVAL_JUDGE_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        raise HarnessError("Live Judge requires EVAL_JUDGE_API_KEY or GEMINI_API_KEY.")
    client = genai.Client(
        api_key=key,
        vertexai=False,
        http_options=types.HttpOptions(
            timeout=max(1, round(args.judge_timeout * 1000)),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    resources.callback(client.close)
    return GeminiJudge(client, args.judge_model, args.judge_rpm)


def _print_summary(summary: dict[str, Any], out: Path, *, skip_judge: bool) -> int:
    print(json.dumps(summary, ensure_ascii=False))
    print(f"Artifacts: {out}")
    research_done = summary["research_complete"] and not summary["stopped_reason"]
    judge_done = summary["evaluation_complete"] and not summary["judge_stopped_reason"]
    return 0 if research_done and (skip_judge or judge_done) else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=EVAL_DIR / "datasets/v1/questions.jsonl")
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--email", default="eval@example.com")
    parser.add_argument("--collection-id", type=UUID)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--max-jobs", type=int)
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument("--skip-judge", action="store_true", help="Only collect reports.")
    phase.add_argument("--judge-only", action="store_true", help="Only score saved reports.")
    parser.add_argument("--max-judges", type=int, help="Default: 15 in live mode.")
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument("--judge-rpm", type=float, default=MAX_JUDGE_RPM)
    parser.add_argument("--judge-timeout", type=float, default=45.0, help="Seconds per request.")
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--job-timeout", type=float, default=600.0)
    parser.add_argument("--request-timeout", type=float, default=15.0)
    parser.add_argument("--model-version", default=None)
    parser.add_argument("--prompt-version", default=None)
    args = parser.parse_args(argv)
    try:
        if args.resume and args.out is None:
            raise HarnessError("--resume requires the existing --out directory.")
        if args.max_judges is not None and args.max_judges < 0:
            raise HarnessError("--max-judges must be non-negative.")
        if not 0 < args.judge_rpm <= MAX_JUDGE_RPM:
            raise HarnessError("Judge RPM must be greater than 0 and at most 4.")
        if not 0 < args.judge_timeout <= 120:
            raise HarnessError("Judge timeout must be greater than 0 and at most 120 seconds.")
        if not args.judge_model.strip():
            raise HarnessError("Judge model must not be blank.")
        options = Options(
            poll_interval=args.poll_interval,
            job_timeout=args.job_timeout,
            request_timeout=args.request_timeout,
            max_jobs=args.max_jobs,
        )
        if args.judge_only:
            if not args.resume or args.out is None:
                raise HarnessError("--judge-only requires --resume and the existing --out.")
            if args.limit is not None or args.max_jobs is not None:
                raise HarnessError("--judge-only uses the saved question selection.")
            store, saved_questions = open_saved_run(args.out)
            mode = store.manifest["identity"]["mode"]
            if args.mode is not None and args.mode != mode:
                raise HarnessError("Requested mode does not match the saved run.")
            max_judges = 15 if mode == "live" and args.max_judges is None else args.max_judges
            with ExitStack() as resources:
                judge = _make_judge(mode, args, resources)
                summary = judge_saved_run(store, saved_questions, judge, max_judges)
            return _print_summary(summary, args.out, skip_judge=False)

        questions = load_questions(args.dataset)
        dataset_path = resolve_dataset_path(args.dataset)
        if args.limit is not None:
            if args.limit < 1:
                raise HarnessError("--limit must be positive.")
            questions = questions[: args.limit]
        mode = args.mode or "mock"
        max_judges = 15 if mode == "live" and args.max_judges is None else args.max_judges
        out = args.out or EVAL_DIR / "results" / (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
        )
        identity = {
            "mode": mode,
            "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "api_url": args.api_url if mode == "live" else None,
            "account": args.email if mode == "live" else None,
            "model_version": args.model_version,
            "prompt_version": args.prompt_version,
        }
        metadata = {
            "created_at": datetime.now(UTC).isoformat(),
            "commit_sha": git_commit_sha(),
            "dataset_version": dataset_path.parent.name,
            "model_version": args.model_version,
            "prompt_version": args.prompt_version,
        }
        with ExitStack() as resources:
            if mode == "mock":
                print("[MOCK MODE - OFFLINE] Synthetic results; NOT quality evaluation.")
                api = FakeResearchAPI()
                collection_id = "mock"
            else:
                password = os.getenv("EVAL_PASSWORD")
                if not password or args.collection_id is None:
                    raise HarnessError("Live mode requires --collection-id and EVAL_PASSWORD.")
                url = httpx.URL(args.api_url)
                if url.scheme not in {"http", "https"} or url.username or url.password:
                    raise HarnessError("API URL must be HTTP(S) without embedded credentials.")
                print("[LIVE MODE] Submits real research jobs; provider quota may be consumed.")
                client = resources.enter_context(
                    httpx.Client(base_url=args.api_url, follow_redirects=False)
                )
                api = ResearchAPI(
                    client, args.email, password, request_timeout=options.request_timeout
                )
                collection_id = str(args.collection_id)
            judge = None if args.skip_judge else _make_judge(mode, args, resources)
            summary = run_research(
                questions,
                api,
                collection_id,
                out,
                identity,
                metadata,
                options,
                args.resume,
                judge=judge,
                max_judges=max_judges,
            )
        return _print_summary(summary, out, skip_judge=args.skip_judge)
    except (HarnessError, OSError) as exc:
        msg = str(exc) if isinstance(exc, HarnessError) else "Evaluation filesystem error."
        print(msg, file=sys.stderr)
        return 2
    except ValidationError:
        print("Invalid evaluation options.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
