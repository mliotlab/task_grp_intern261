"""Reproducible NFR-06 latency benchmark (5 warm-up + 50 sequential turns)."""

from __future__ import annotations

import argparse
import json
import math
import platform
import shutil
import statistics
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

DEFAULT_PROMPTS: tuple[str, ...] = (
    "Chính sách đổi trả hàng của ShopX trong bao lâu và cần điều kiện gì?",
    "Phí giao hàng tiêu chuẩn và giao hàng nhanh của ShopX được tính thế nào?",
    "ShopX hỗ trợ những phương thức thanh toán nào khi đặt hàng?",
    "Chính sách bảo hành sản phẩm điện tử tại ShopX kéo dài bao lâu?",
    "Thời gian hoàn tiền sau khi trả hàng thành công là mấy ngày làm việc?",
    "Tôi muốn hủy đơn hàng đã đặt nhưng chưa giao thì làm thế nào?",
    "Mã giảm giá của ShopX có áp dụng đồng thời với miễn phí vận chuyển không?",
    "ShopX có hỗ trợ xuất hóa đơn VAT cho doanh nghiệp không?",
    "Nếu nhận hàng bị móp méo hoặc thiếu phụ kiện thì tôi cần làm gì?",
    "Tài khoản ShopX bị khóa tạm thời do nhập sai mật khẩu xử lý ra sao?",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run NFR-06 latency benchmark (5+50 protocol).")
    parser.add_argument("--api-url", default="http://localhost:8000", help="Base URL of chat-api.")
    parser.add_argument("--model", default="ollama/qwen2.5:3b", help="Model label for report.")
    parser.add_argument("--warmup", type=int, default=5, help="Sequential warm-up turns to skip.")
    parser.add_argument("--runs", type=int, default=50, help="Sequential measured turns.")
    parser.add_argument("--timeout", type=float, default=120.0, help="HTTP timeout in seconds.")
    parser.add_argument(
        "--docker-service",
        default="chat-api",
        help="Docker Compose service name used to extract JSON traces (empty to skip).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional JSON path to save raw benchmark results.",
    )
    return parser.parse_args()


def _extract_traces_from_docker(service: str, request_ids: set[str]) -> dict[str, dict[str, Any]]:
    """Read structured JSON turn_trace records matching benchmark request IDs."""
    if not service or not request_ids:
        return {}
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return {}
    try:
        proc = subprocess.run(  # noqa: S603
            [docker_bin, "compose", "logs", "--no-color", service],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return {}

    matched: dict[str, dict[str, Any]] = {}
    for raw_line in proc.stdout.splitlines():
        idx = raw_line.find("{")
        if idx == -1:
            continue
        try:
            payload = json.loads(raw_line[idx:])
        except json.JSONDecodeError:
            continue
        trace = payload.get("trace") if isinstance(payload.get("trace"), dict) else payload
        trace_id = trace.get("trace_id")
        if isinstance(trace_id, str) and trace_id in request_ids:
            matched[trace_id] = trace
    return matched


def _summarize_latencies(latencies_s: list[float]) -> dict[str, float]:
    ordered = sorted(latencies_s)
    count = len(ordered)
    # For N=50: ceil(0.95 * 50) - 1 = 47 -> 48th value (sorted_latencies[47]).
    p95_index = max(0, min(count - 1, math.ceil(0.95 * count) - 1))
    return {
        "min_s": ordered[0],
        "p50_s": statistics.median(ordered),
        "p95_s": ordered[p95_index],
        "max_s": ordered[-1],
        "mean_s": sum(ordered) / count,
    }


def _summarize_traces(traces: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if not traces:
        return {"matched": 0}
    tokens_in = [int(t.get("tokens_in") or 0) for t in traces.values()]
    tokens_out = [int(t.get("tokens_out") or 0) for t in traces.values()]
    costs = [
        float(t.get("estimated_cost_usd", t.get("cost_usd", 0.0)) or 0.0) for t in traces.values()
    ]
    n = len(traces)
    return {
        "matched": n,
        "avg_tokens_in": sum(tokens_in) / n,
        "avg_tokens_out": sum(tokens_out) / n,
        "total_tokens_in": sum(tokens_in),
        "total_tokens_out": sum(tokens_out),
        "total_cost_usd": sum(costs),
        "avg_cost_usd": sum(costs) / n,
    }


def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    base_url = args.api_url.rstrip("/")
    run_tag = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    latencies_s: list[float] = []
    request_ids: list[str] = []
    errors = 0

    with httpx.Client(base_url=base_url, timeout=args.timeout) as client:
        health = client.get("/health")
        health.raise_for_status()
        print(f"Health OK: {health.json()} | Model: {args.model}")

        for idx in range(1, args.warmup + 1):
            prompt = DEFAULT_PROMPTS[(idx - 1) % len(DEFAULT_PROMPTS)]
            t0 = time.perf_counter()
            resp = client.post(
                "/v1/chat",
                headers={"X-Request-ID": f"nfr06-{run_tag}-warmup-{idx:02d}"},
                json={"session_id": f"nfr06-{run_tag}-w{idx:02d}", "message": prompt},
            )
            elapsed = time.perf_counter() - t0
            print(f"[Warm-up {idx}/{args.warmup}] {elapsed:.3f}s (HTTP {resp.status_code})")

        for idx in range(1, args.runs + 1):
            prompt = DEFAULT_PROMPTS[(idx - 1) % len(DEFAULT_PROMPTS)]
            req_id = f"nfr06-{run_tag}-run-{idx:02d}"
            request_ids.append(req_id)
            t0 = time.perf_counter()
            resp = client.post(
                "/v1/chat",
                headers={"X-Request-ID": req_id},
                json={"session_id": f"nfr06-{run_tag}-r{idx:02d}", "message": prompt},
            )
            elapsed = time.perf_counter() - t0
            latencies_s.append(elapsed)
            if resp.status_code != 200:
                errors += 1
                print(f"[Run {idx:02d}/{args.runs}] {elapsed:.3f}s (HTTP {resp.status_code})")
            else:
                body = resp.json()
                cites = len(body.get("citations", []))
                print(
                    f"[Run {idx:02d}/{args.runs}] {elapsed:.3f}s "
                    f"(HTTP 200, citations={cites}, handoff={body.get('handoff')})"
                )

    stats = _summarize_latencies(latencies_s)
    traces = _extract_traces_from_docker(args.docker_service, set(request_ids))
    trace_summary = _summarize_traces(traces)

    report = {
        "timestamp_utc": run_tag,
        "api_url": base_url,
        "model": args.model,
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "processor": platform.processor(),
        },
        "protocol": {"warmup": args.warmup, "runs": args.runs, "errors": errors},
        "latency": stats,
        "traces": trace_summary,
        "raw_latencies_s": [round(v, 4) for v in latencies_s],
    }

    print("\n=== NFR-06 Benchmark Summary ===")
    print(f"Model       : {args.model}")
    print(f"Protocol    : {args.warmup} warm-up (skipped) + {args.runs} sequential measured turns")
    print(f"HTTP errors : {errors}/{args.runs}")
    print(f"Min         : {stats['min_s']:.3f}s")
    print(f"p50 (median): {stats['p50_s']:.3f}s")
    print(f"p95 (48/50) : {stats['p95_s']:.3f}s  (Target <= 6.000s)")
    print(f"Max         : {stats['max_s']:.3f}s")
    print(f"Mean        : {stats['mean_s']:.3f}s")
    if trace_summary["matched"]:
        print(
            f"Traces      : {trace_summary['matched']}/{args.runs} matched | "
            f"avg tokens_in={trace_summary['avg_tokens_in']:.1f}, "
            f"avg tokens_out={trace_summary['avg_tokens_out']:.1f}, "
            f"total_cost=${trace_summary['total_cost_usd']:.6f}"
        )
    else:
        print("Traces      : 0 matched (run with --docker-service chat-api where docker runs)")

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved JSON  : {args.output}")
    return report


def main() -> None:
    run_benchmark(parse_args())


if __name__ == "__main__":
    main()
