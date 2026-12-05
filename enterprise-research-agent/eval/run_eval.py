"""Report-quality evaluation (NFR-01, NFR-02, NFR-03).

    python eval/run_eval.py --dataset eval/datasets/v1 --api-url http://localhost:8000

`<dataset>/questions.jsonl`, one object per line:
    {"id": "q01", "question": "...", "key_points": ["...", "..."], "source_documents": ["file.pdf"]}

For each question the harness submits a research job, polls until it finishes, then scores:
  - coverage  : share of key_points covered by the report (LLM-as-judge)   → target ≥ 70 %
  - latency   : end-to-end job duration                                    → p95 ≤ 3 min
and samples citations into a CSV for the manual citation-accuracy check (NFR-01, ≥ 50 citations).
"""
"""ERA-66A CLI: python -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode mock."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from pydantic import ValidationError

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.api_client import FakeResearchAPI, ResearchAPI
from eval.runner import run_research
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=EVAL_DIR / "datasets/v0/questions.jsonl")
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--email", default="eval@example.com")
    parser.add_argument("--collection-id", type=UUID)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--max-jobs", type=int)
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--job-timeout", type=float, default=600.0)
    parser.add_argument("--request-timeout", type=float, default=15.0)
    parser.add_argument("--model-version", default=None)
    parser.add_argument("--prompt-version", default=None)
    args = parser.parse_args(argv)
    try:
        questions = load_questions(args.dataset)
        dataset_path = resolve_dataset_path(args.dataset)
        if args.limit is not None:
            if args.limit < 1:
                raise HarnessError("--limit must be positive.")
            questions = questions[: args.limit]
        if args.resume and args.out is None:
            raise HarnessError("--resume requires the existing --out directory.")
        out = args.out or EVAL_DIR / "results" / (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
        )
        identity = {
            "mode": args.mode,
            "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "api_url": args.api_url if args.mode == "live" else None,
            "account": args.email if args.mode == "live" else None,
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
        options = Options(
            poll_interval=args.poll_interval,
            job_timeout=args.job_timeout,
            request_timeout=args.request_timeout,
            max_jobs=args.max_jobs,
        )
        if args.mode == "mock":
            print("[MOCK MODE - OFFLINE] Synthetic results; NOT quality evaluation.")
            summary = run_research(
                questions, FakeResearchAPI(), "mock", out, identity, metadata, options, args.resume
            )
        else:
            password = os.getenv("EVAL_PASSWORD")
            if not password or args.collection_id is None:
                raise HarnessError("Live mode requires --collection-id and EVAL_PASSWORD.")
            url = httpx.URL(args.api_url)
            if url.scheme not in {"http", "https"} or url.username or url.password:
                raise HarnessError("API URL must be HTTP(S) without embedded credentials.")
            print("[LIVE MODE] Submits real research jobs; provider quota may be consumed.")
            with httpx.Client(base_url=args.api_url, follow_redirects=False) as client:
                api = ResearchAPI(
                    client, args.email, password, request_timeout=options.request_timeout
                )
                summary = run_research(
                    questions,
                    api,
                    str(args.collection_id),
                    out,
                    identity,
                    metadata,
                    options,
                    args.resume,
                )
        print(json.dumps(summary, ensure_ascii=False))
        print(f"Artifacts: {out}")
        return 0 if summary["research_complete"] and not summary["stopped_reason"] else 2
    except (HarnessError, OSError) as exc:
        msg = str(exc) if isinstance(exc, HarnessError) else "Evaluation filesystem error."
        print(msg, file=sys.stderr)
        return 2
    except ValidationError:
        print("Invalid evaluation options.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
