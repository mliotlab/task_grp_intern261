"""Offline NFR-02 evaluation harness for Post-Processing v2 (Stage 1 -> Stage 2A -> Stage 2B).

Uses Row-Aligned 1D Horizontal IoU (``IoU_x >= 0.5``) + Vertical Overlap Gate (``v_ov >= 0.5``)
per ADR-0002 §4, evaluating ``PostprocessConfig`` loaded from YAML (default
``shelfmon/postprocess/config.yaml``). Each unique configuration writes to an isolated directory:
``<out_dir>/<run_name_or_cfg_stem>_<dataset_tag>_<cfg_hash>/``.

The held-out ``test`` split must NEVER be evaluated or tuned against during development.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from shelfmon.postprocess.runner import run_postprocess
from shelfmon.postprocess.stage2_verifier import GapVerifier, Siglip2GapVerifier
from shelfmon.postprocess.types import PostprocessConfig, PostprocessOutput, Stage2BScore
from shelfmon.schemas import BoundingBox, Gap

_SAFE_TAG_RE = re.compile(r"[^A-Za-z0-9_.-]+")


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RectBox:
    """Axis-aligned box in pixel coordinates."""

    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)


@dataclass(frozen=True)
class MatchedPair:
    pred_idx: int
    gt_idx: int
    iou_x: float
    v_overlap: float


@dataclass
class MatchResult:
    tp: int
    fp: int
    fn: int
    matches: list[MatchedPair] = field(default_factory=list)
    unmatched_pred_indices: list[int] = field(default_factory=list)
    unmatched_gt_indices: list[int] = field(default_factory=list)


@dataclass
class GapSample:
    image_id: int
    image_name: str
    roboflow_file_name: str
    width: int
    height: int
    gt_gaps: list[RectBox]


@dataclass
class StageStats:
    """Aggregate metrics at one stage of the v2 cascade."""

    name: str
    pred: int
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float
    mean_iou_x: float
    mean_v_overlap: float
    mean_latency_ms: float
    p95_latency_ms: float
    nfr02_pass: bool
    dropped_total: int = 0
    dropped_tp: int = 0
    dropped_fp: int = 0


@dataclass
class ImageEvalResult:
    image_name: str
    width: int
    height: int
    raw_product_count: int
    kept_product_count: int
    row_count: int
    inferred_empty_rows: int
    tilt_deg: float
    fill_rate: float
    alert: bool
    gt_gap_count: int
    pred_gap_count: int
    match: MatchResult
    latency_ms: float
    pred_gaps: list[Gap] = field(default_factory=list)
    gt_gaps: list[RectBox] = field(default_factory=list)
    output: PostprocessOutput | None = None
    stage1_match: MatchResult | None = None
    stage2a_match: MatchResult | None = None
    stage1_pred_count: int = 0
    stage2a_pred_count: int = 0
    stage2a_dropped_tp: int = 0
    stage2a_dropped_fp: int = 0
    stage2b_dropped_tp: int = 0
    stage2b_dropped_fp: int = 0
    stage2b_ran: bool = False
    n_crops: int = 0
    timings_ms: dict[str, float] = field(default_factory=dict)

    @property
    def precision(self) -> float:
        denom = self.match.tp + self.match.fp
        return self.match.tp / denom if denom > 0 else (1.0 if self.match.fn == 0 else 0.0)

    @property
    def recall(self) -> float:
        denom = self.match.tp + self.match.fn
        return self.match.tp / denom if denom > 0 else (1.0 if self.match.fp == 0 else 0.0)


@dataclass
class EvalSummary:
    config: PostprocessConfig
    per_image: list[ImageEvalResult]
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float
    mean_iou_x: float
    mean_v_overlap: float
    mean_latency_ms: float
    p95_latency_ms: float
    total_gt_gaps: int
    total_pred_gaps: int
    total_inferred_empty_rows: int
    stage_progression: list[StageStats] = field(default_factory=list)
    stage2b_ran: bool = False
    verifier_info: dict[str, Any] = field(default_factory=dict)
    resource_stats: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Guards, hashing & path helpers
# ---------------------------------------------------------------------------


def assert_not_test_split(*paths: Path | None) -> None:
    """Reject any path pointing into a held-out ``test`` split (ADR-0002 §4)."""
    for path in paths:
        if path is None:
            continue
        lower_parts = [part.lower() for part in path.parts]
        posix = path.as_posix().lower()
        if (
            "test" in lower_parts
            or path.stem.lower() == "test"
            or "roboflow_v4/test" in posix
            or "roboflow_v3/test" in posix
        ):
            raise ValueError(f"Refusing to evaluate on held-out test split path: {path}")


def canonical_config_json(config: PostprocessConfig) -> str:
    """Return deterministic compact JSON for ``config``."""
    return json.dumps(
        config.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def compute_config_hash(config: PostprocessConfig, length: int = 8) -> str:
    """Short SHA-256 hash of ``canonical_config_json(config)``."""
    digest = hashlib.sha256(canonical_config_json(config).encode("utf-8")).hexdigest()
    return digest[:length]


def derive_dataset_tag(coco_json: Path) -> str:
    """Build a short filesystem-safe tag identifying the dataset split from ``coco_json``."""
    parent = coco_json.parent
    grandparent = parent.parent
    if coco_json.name == "_annotations.coco.json" and parent.name:
        raw = f"{grandparent.name}_{parent.name}" if grandparent.name else parent.name
    else:
        raw = coco_json.stem
    cleaned = _SAFE_TAG_RE.sub("_", raw).strip("._-")
    return cleaned or "dataset"


def resolve_run_dir(
    out_dir: Path,
    *,
    run_name: str | None,
    config_path: Path,
    coco_json: Path,
    config: PostprocessConfig,
) -> tuple[Path, str]:
    """Return ``(run_dir, cfg_hash)`` isolated by ``<prefix>_<dataset_tag>_<cfg_hash>``."""
    cfg_hash = compute_config_hash(config)
    prefix = _SAFE_TAG_RE.sub("_", (run_name or config_path.stem)).strip("._-") or "eval"
    dataset_tag = derive_dataset_tag(coco_json)
    return out_dir / f"{prefix}_{dataset_tag}_{cfg_hash}", cfg_hash


# ---------------------------------------------------------------------------
# Row-Aligned 1D IoU matching (ADR-0002 §4) & dataset loaders
# ---------------------------------------------------------------------------


def vertical_overlap_ratio(pred: RectBox | Gap, gt: RectBox | Gap) -> float:
    """Compute ADR-0002 §4 vertical tier-alignment gate: ``inter_y / min(h_p, h_gt)``."""
    min_h = min(pred.height, gt.height)
    if min_h <= 0.0:
        return 0.0
    inter_y = max(0.0, min(pred.y2, gt.y2) - max(pred.y1, gt.y1))
    return inter_y / min_h


def horizontal_iou_1d(pred: RectBox | Gap, gt: RectBox | Gap) -> float:
    """Compute ADR-0002 §4 1D horizontal IoU along the x-axis."""
    inter_x = max(0.0, min(pred.x2, gt.x2) - max(pred.x1, gt.x1))
    if inter_x <= 0.0:
        return 0.0
    union_x = pred.width + gt.width - inter_x
    if union_x <= 0.0:
        return 0.0
    return inter_x / union_x


def match_gaps_row_aligned(
    preds: list[Gap | RectBox],
    gts: list[RectBox | Gap],
    *,
    v_overlap_thresh: float = 0.5,
    iou_x_thresh: float = 0.5,
) -> MatchResult:
    """Match predicted gaps to GT gaps 1-to-1 greedily by descending ``IoU_x`` (ADR-0002 §4)."""
    candidates: list[tuple[float, float, int, int]] = []
    for p_idx, pred in enumerate(preds):
        for g_idx, gt in enumerate(gts):
            v_ov = vertical_overlap_ratio(pred, gt)
            if v_ov < v_overlap_thresh:
                continue
            iou_x = horizontal_iou_1d(pred, gt)
            if iou_x < iou_x_thresh:
                continue
            candidates.append((iou_x, v_ov, p_idx, g_idx))

    candidates.sort(key=lambda c: (-c[0], -c[1], c[2], c[3]))

    matched_preds: set[int] = set()
    matched_gts: set[int] = set()
    matches: list[MatchedPair] = []
    for iou_x, v_ov, p_idx, g_idx in candidates:
        if p_idx in matched_preds or g_idx in matched_gts:
            continue
        matched_preds.add(p_idx)
        matched_gts.add(g_idx)
        matches.append(MatchedPair(pred_idx=p_idx, gt_idx=g_idx, iou_x=iou_x, v_overlap=v_ov))

    unmatched_preds = [i for i in range(len(preds)) if i not in matched_preds]
    unmatched_gts = [i for i in range(len(gts)) if i not in matched_gts]
    return MatchResult(
        tp=len(matches),
        fp=len(unmatched_preds),
        fn=len(unmatched_gts),
        matches=matches,
        unmatched_pred_indices=unmatched_preds,
        unmatched_gt_indices=unmatched_gts,
    )


def load_coco_gap_annotations(coco_json: Path) -> list[GapSample]:
    """Load Roboflow COCO JSON gap annotations, resolving original SKU-110K filenames."""
    assert_not_test_split(coco_json)
    raw = json.loads(coco_json.read_text(encoding="utf-8"))
    gap_cat_ids = {
        cat["id"] for cat in raw.get("categories", []) if str(cat.get("name", "")).lower() == "gap"
    }
    if not gap_cat_ids:
        gap_cat_ids = {1}

    anns_by_img: dict[int, list[RectBox]] = {img["id"]: [] for img in raw["images"]}
    for ann in raw.get("annotations", []):
        if ann.get("category_id") not in gap_cat_ids:
            continue
        x, y, w, h = (float(v) for v in ann["bbox"])
        if w > 0.0 and h > 0.0:
            anns_by_img[ann["image_id"]].append(RectBox(x1=x, y1=y, x2=x + w, y2=y + h))

    samples: list[GapSample] = []
    for img in raw["images"]:
        extra = img.get("extra") or {}
        orig_name = str(extra.get("name") or img["file_name"])
        samples.append(
            GapSample(
                image_id=int(img["id"]),
                image_name=orig_name,
                roboflow_file_name=str(img["file_name"]),
                width=int(img["width"]),
                height=int(img["height"]),
                gt_gaps=anns_by_img.get(img["id"], []),
            )
        )
    samples.sort(key=lambda s: s.image_name)
    return samples


def load_yolo_product_boxes(
    label_path: Path,
    image_width: int,
    image_height: int,
) -> list[BoundingBox]:
    """Load YOLO-format ``class cx cy w h [conf]`` boxes into pixel ``BoundingBox`` list.

    Supports both 5-column ground-truth labels (defaults to ``confidence=1.0``) and
    6-column detector prediction files (``class cx cy w h conf``).
    """
    if not label_path.exists():
        raise FileNotFoundError(f"Missing YOLO product label file: {label_path}")

    boxes: list[BoundingBox] = []
    w_f = float(image_width)
    h_f = float(image_height)
    for line in label_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        cx, cy, bw, bh = (float(v) for v in parts[1:5])
        conf = max(0.0, min(1.0, float(parts[5]))) if len(parts) >= 6 else 1.0
        x1 = max(0.0, min(w_f, (cx - 0.5 * bw) * w_f))
        y1 = max(0.0, min(h_f, (cy - 0.5 * bh) * h_f))
        x2 = max(0.0, min(w_f, (cx + 0.5 * bw) * w_f))
        y2 = max(0.0, min(h_f, (cy + 0.5 * bh) * h_f))
        if x2 > x1 and y2 > y1:
            boxes.append(
                BoundingBox(
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    confidence=conf,
                    label="product",
                )
            )
    return boxes


# ---------------------------------------------------------------------------
# Evaluation core
# ---------------------------------------------------------------------------


def _aggregate_stage(
    name: str,
    pred_counts: list[int],
    matches: list[MatchResult],
    latencies_ms: list[float],
    *,
    min_precision: float,
    min_recall: float,
    dropped_tp: int = 0,
    dropped_fp: int = 0,
) -> StageStats:
    tp = sum(m.tp for m in matches)
    fp = sum(m.fp for m in matches)
    fn = sum(m.fn for m in matches)
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    all_iou = [pair.iou_x for m in matches for pair in m.matches]
    all_vov = [pair.v_overlap for m in matches for pair in m.matches]
    return StageStats(
        name=name,
        pred=sum(pred_counts),
        tp=tp,
        fp=fp,
        fn=fn,
        precision=precision,
        recall=recall,
        f1=f1,
        mean_iou_x=float(np.mean(all_iou)) if all_iou else 0.0,
        mean_v_overlap=float(np.mean(all_vov)) if all_vov else 0.0,
        mean_latency_ms=float(np.mean(latencies_ms)) if latencies_ms else 0.0,
        p95_latency_ms=float(np.percentile(latencies_ms, 95)) if latencies_ms else 0.0,
        nfr02_pass=(precision >= min_precision and recall >= min_recall),
        dropped_total=dropped_tp + dropped_fp,
        dropped_tp=dropped_tp,
        dropped_fp=dropped_fp,
    )


def _timing_stats(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return {"mean": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "p95": float(np.percentile(arr, 95)),
        "max": float(np.max(arr)),
    }


def _init_cuda_vram_baseline(verifier: Any) -> tuple[float | None, float | None, bool]:
    if not isinstance(verifier, Siglip2GapVerifier) or verifier.device.type != "cuda":
        return None, None, False
    torch = verifier._torch
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    return (
        torch.cuda.memory_allocated() / (1024.0**2),
        torch.cuda.memory_reserved() / (1024.0**2),
        True,
    )


def _finish_cuda_vram_peak(
    verifier: Any, baseline_alloc: float | None, baseline_res: float | None
) -> dict[str, Any]:
    if not isinstance(verifier, Siglip2GapVerifier) or verifier.device.type != "cuda":
        return {
            "baseline_vram_allocated_mb": None,
            "baseline_vram_reserved_mb": None,
            "peak_vram_allocated_mb": None,
            "peak_vram_reserved_mb": None,
        }
    torch = verifier._torch
    torch.cuda.synchronize()
    return {
        "baseline_vram_allocated_mb": baseline_alloc,
        "baseline_vram_reserved_mb": baseline_res,
        "peak_vram_allocated_mb": torch.cuda.max_memory_allocated() / (1024.0**2),
        "peak_vram_reserved_mb": torch.cuda.max_memory_reserved() / (1024.0**2),
    }


def evaluate_dataset(
    samples: list[GapSample],
    labels_dir: Path,
    config: PostprocessConfig,
    *,
    images_dir: Path | None = None,
    verifier: GapVerifier | None = None,
    v_overlap_thresh: float | None = None,
    iou_x_thresh: float | None = None,
    keep_outputs: bool = False,
) -> EvalSummary:
    """Run Post-Processing v2 over all samples and collect per-stage NFR-02 metrics."""
    assert_not_test_split(labels_dir, images_dir)
    ev = config.evaluation
    v_ov_thr = ev.v_overlap_thresh if v_overlap_thresh is None else v_overlap_thresh
    iou_x_thr = ev.iou_x_thresh if iou_x_thresh is None else iou_x_thresh

    stage2b_active = bool(config.stage2b_verifier.enabled and images_dir is not None)
    active_verifier: GapVerifier | None = None
    baseline_alloc: float | None = None
    baseline_res: float | None = None
    if stage2b_active:
        active_verifier = verifier or Siglip2GapVerifier(config.stage2b_verifier)
        baseline_alloc, baseline_res, _ = _init_cuda_vram_baseline(active_verifier)

    per_image: list[ImageEvalResult] = []
    all_iou_x: list[float] = []
    all_v_ov: list[float] = []
    s1_latencies: list[float] = []
    s2a_cum_latencies: list[float] = []
    total_latencies: list[float] = []
    s1_matches: list[MatchResult] = []
    s2a_matches: list[MatchResult] = []
    final_matches: list[MatchResult] = []
    s1_preds: list[int] = []
    s2a_preds: list[int] = []
    final_preds: list[int] = []
    timing_components: dict[str, list[float]] = {
        "stage1_ms": [],
        "stage2a_ms": [],
        "stage2b_crop_ms": [],
        "stage2b_gpu_ms": [],
        "stage2b_ms": [],
        "total_ms": [],
    }
    crop_counts: list[int] = []

    for sample in samples:
        label_path = labels_dir / f"{Path(sample.image_name).stem}.txt"
        raw_boxes = load_yolo_product_boxes(label_path, sample.width, sample.height)

        bgr: np.ndarray | None = None
        if stage2b_active and images_dir is not None:
            img_path = images_dir / sample.image_name
            bgr = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
            if bgr is None:
                raise FileNotFoundError(f"Cannot decode image for Stage 2B: {img_path}")

        t0 = time.perf_counter()
        out = run_postprocess(
            raw_boxes,
            image_width=float(sample.width),
            image_height=float(sample.height),
            config=config,
            image=bgr,
            verifier=active_verifier,
        )
        wall_ms = (time.perf_counter() - t0) * 1000.0

        # Stage-by-stage matching
        s1_gaps = out.stage1_gaps
        s1_match = match_gaps_row_aligned(
            s1_gaps, sample.gt_gaps, v_overlap_thresh=v_ov_thr, iou_x_thresh=iou_x_thr
        )
        s1_tp_ids = {id(s1_gaps[m.pred_idx]) for m in s1_match.matches}

        dropped_2a_ids = {id(g) for g in out.stage2a_dropped}
        s2a_gaps = [g for g in s1_gaps if id(g) not in dropped_2a_ids]
        s2a_match = match_gaps_row_aligned(
            s2a_gaps, sample.gt_gaps, v_overlap_thresh=v_ov_thr, iou_x_thresh=iou_x_thr
        )
        s2a_tp_ids = {id(s2a_gaps[m.pred_idx]) for m in s2a_match.matches}

        final_match = match_gaps_row_aligned(
            out.gaps, sample.gt_gaps, v_overlap_thresh=v_ov_thr, iou_x_thresh=iou_x_thr
        )

        s2a_drop_tp = sum(1 for g in out.stage2a_dropped if id(g) in s1_tp_ids)
        s2a_drop_fp = len(out.stage2a_dropped) - s2a_drop_tp
        s2b_drop_tp = sum(1 for g in out.stage2b_dropped if id(g) in s2a_tp_ids)
        s2b_drop_fp = len(out.stage2b_dropped) - s2b_drop_tp

        t_s1 = float(out.timings_ms.get("stage1_ms", wall_ms))
        t_s2a = float(out.timings_ms.get("stage2a_ms", 0.0))
        t_s2b = float(out.timings_ms.get("stage2b_ms", 0.0))
        t_tot = float(out.timings_ms.get("total_ms", t_s1 + t_s2a + t_s2b))
        t_crop = float(out.timings_ms.get("stage2b_crop_ms", 0.0))
        t_gpu = float(out.timings_ms.get("stage2b_gpu_ms", 0.0))

        s1_latencies.append(t_s1)
        s2a_cum_latencies.append(t_s1 + t_s2a)
        total_latencies.append(t_tot)
        timing_components["stage1_ms"].append(t_s1)
        timing_components["stage2a_ms"].append(t_s2a)
        timing_components["stage2b_crop_ms"].append(t_crop)
        timing_components["stage2b_gpu_ms"].append(t_gpu)
        timing_components["stage2b_ms"].append(t_s2b)
        timing_components["total_ms"].append(t_tot)
        n_crops = len(s2a_gaps) if stage2b_active else 0
        crop_counts.append(n_crops)

        s1_matches.append(s1_match)
        s2a_matches.append(s2a_match)
        final_matches.append(final_match)
        s1_preds.append(len(s1_gaps))
        s2a_preds.append(len(s2a_gaps))
        final_preds.append(len(out.gaps))
        all_iou_x.extend(m.iou_x for m in final_match.matches)
        all_v_ov.extend(m.v_overlap for m in final_match.matches)
        inferred_empty = sum(1 for r in out.geometry.regions if r.is_inferred_empty)

        per_image.append(
            ImageEvalResult(
                image_name=sample.image_name,
                width=sample.width,
                height=sample.height,
                raw_product_count=len(raw_boxes),
                kept_product_count=len(out.boxes),
                row_count=len(out.rows),
                inferred_empty_rows=inferred_empty,
                tilt_deg=out.geometry.tilt_deg,
                fill_rate=out.fill_rate,
                alert=out.alert,
                gt_gap_count=len(sample.gt_gaps),
                pred_gap_count=len(out.gaps),
                match=final_match,
                latency_ms=round(t_tot, 2),
                pred_gaps=out.gaps,
                gt_gaps=sample.gt_gaps,
                output=out if keep_outputs else None,
                stage1_match=s1_match,
                stage2a_match=s2a_match,
                stage1_pred_count=len(s1_gaps),
                stage2a_pred_count=len(s2a_gaps),
                stage2a_dropped_tp=s2a_drop_tp,
                stage2a_dropped_fp=s2a_drop_fp,
                stage2b_dropped_tp=s2b_drop_tp,
                stage2b_dropped_fp=s2b_drop_fp,
                stage2b_ran=stage2b_active,
                n_crops=n_crops,
                timings_ms=dict(out.timings_ms),
            )
        )

    tp = sum(r.match.tp for r in per_image)
    fp = sum(r.match.fp for r in per_image)
    fn = sum(r.match.fn for r in per_image)
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    progression: list[StageStats] = [
        _aggregate_stage(
            "Stage 1",
            s1_preds,
            s1_matches,
            s1_latencies,
            min_precision=ev.nfr02_min_precision,
            min_recall=ev.nfr02_min_recall,
        )
    ]
    if config.stage2a_lowconf.enabled:
        progression.append(
            _aggregate_stage(
                "+ Stage 2A",
                s2a_preds,
                s2a_matches,
                s2a_cum_latencies,
                min_precision=ev.nfr02_min_precision,
                min_recall=ev.nfr02_min_recall,
                dropped_tp=sum(r.stage2a_dropped_tp for r in per_image),
                dropped_fp=sum(r.stage2a_dropped_fp for r in per_image),
            )
        )
    if stage2b_active:
        progression.append(
            _aggregate_stage(
                "+ Stage 2B",
                final_preds,
                final_matches,
                total_latencies,
                min_precision=ev.nfr02_min_precision,
                min_recall=ev.nfr02_min_recall,
                dropped_tp=sum(r.stage2b_dropped_tp for r in per_image),
                dropped_fp=sum(r.stage2b_dropped_fp for r in per_image),
            )
        )

    verifier_info = dict(getattr(active_verifier, "info", {}) or {}) if active_verifier else {}
    vram_stats = (
        _finish_cuda_vram_peak(active_verifier, baseline_alloc, baseline_res)
        if active_verifier is not None
        else {}
    )
    resource_stats = {
        "timing": {k: _timing_stats(v) for k, v in timing_components.items()},
        "crops_total": int(sum(crop_counts)),
        "crops_per_image_mean": float(np.mean(crop_counts)) if crop_counts else 0.0,
        "crops_per_image_max": int(max(crop_counts)) if crop_counts else 0,
        "vram": vram_stats,
    }

    return EvalSummary(
        config=config,
        per_image=per_image,
        tp=tp,
        fp=fp,
        fn=fn,
        precision=precision,
        recall=recall,
        f1=f1,
        mean_iou_x=float(np.mean(all_iou_x)) if all_iou_x else 0.0,
        mean_v_overlap=float(np.mean(all_v_ov)) if all_v_ov else 0.0,
        mean_latency_ms=float(np.mean(total_latencies)) if total_latencies else 0.0,
        p95_latency_ms=float(np.percentile(total_latencies, 95)) if total_latencies else 0.0,
        total_gt_gaps=sum(r.gt_gap_count for r in per_image),
        total_pred_gaps=sum(r.pred_gap_count for r in per_image),
        total_inferred_empty_rows=sum(r.inferred_empty_rows for r in per_image),
        stage_progression=progression,
        stage2b_ran=stage2b_active,
        verifier_info=verifier_info,
        resource_stats=resource_stats,
    )


def analyze_errors(summary: EvalSummary) -> dict[str, Any]:
    """Categorize FP and FN failure patterns using thresholds from ``summary.config.evaluation``."""
    ev = summary.config.evaluation
    edge_lo = ev.edge_border_margin_ratio
    edge_hi = 1.0 - ev.edge_border_margin_ratio

    fp_reasons: dict[str, int] = {
        "near_miss_localization": 0,
        "edge_gap_fp": 0,
        "inferred_empty_tier_fp": 0,
        "interior_unannotated_space": 0,
    }
    fn_reasons: dict[str, int] = {
        "near_miss_v_overlap": 0,
        "near_miss_iou_x": 0,
        "edge_gap_missed": 0,
        "missed_below_threshold_or_row_split": 0,
    }
    fp_details: list[dict[str, Any]] = []
    fn_details: list[dict[str, Any]] = []

    for img_res in summary.per_image:
        w = float(img_res.width)
        empty_row_indices: set[int] = set()
        score_by_id: dict[int, float] = {}
        if img_res.output is not None:
            empty_row_indices = {
                r.row.index for r in img_res.output.geometry.regions if r.is_inferred_empty
            }
            score_by_id = {id(s.gap): s.score for s in img_res.output.stage2b_scores}

        for p_idx in img_res.match.unmatched_pred_indices:
            pg = img_res.pred_gaps[p_idx]
            best_v = max((vertical_overlap_ratio(pg, g) for g in img_res.gt_gaps), default=0.0)
            best_x = max((horizontal_iou_1d(pg, g) for g in img_res.gt_gaps), default=0.0)
            is_edge = pg.x1 <= edge_lo * w or pg.x2 >= edge_hi * w
            if pg.row_index in empty_row_indices:
                reason = "inferred_empty_tier_fp"
            elif best_v >= ev.near_miss_v_overlap and best_x >= ev.near_miss_iou_x:
                reason = "near_miss_localization"
            elif is_edge:
                reason = "edge_gap_fp"
            else:
                reason = "interior_unannotated_space"
            fp_reasons[reason] += 1
            detail: dict[str, Any] = {
                "image": img_res.image_name,
                "row": pg.row_index,
                "bbox": [round(pg.x1, 1), round(pg.y1, 1), round(pg.x2, 1), round(pg.y2, 1)],
                "width": round(pg.width, 1),
                "best_v_ov": round(best_v, 2),
                "best_iou_x": round(best_x, 2),
                "reason": reason,
            }
            if id(pg) in score_by_id:
                detail["stage2b_score"] = round(score_by_id[id(pg)], 4)
            fp_details.append(detail)

        for g_idx in img_res.match.unmatched_gt_indices:
            gg = img_res.gt_gaps[g_idx]
            best_pair = (0.0, 0.0)
            for pg in img_res.pred_gaps:
                v_ov = vertical_overlap_ratio(pg, gg)
                iou_x = horizontal_iou_1d(pg, gg)
                if iou_x + v_ov > best_pair[0] + best_pair[1]:
                    best_pair = (iou_x, v_ov)
            best_x, best_v = best_pair
            is_edge = gg.x1 <= edge_lo * w or gg.x2 >= edge_hi * w
            if best_x >= ev.iou_x_thresh and best_v < ev.v_overlap_thresh:
                reason = "near_miss_v_overlap"
            elif best_v >= ev.v_overlap_thresh and best_x >= ev.near_miss_iou_x:
                reason = "near_miss_iou_x"
            elif is_edge:
                reason = "edge_gap_missed"
            else:
                reason = "missed_below_threshold_or_row_split"
            fn_reasons[reason] += 1
            fn_details.append(
                {
                    "image": img_res.image_name,
                    "bbox": [round(gg.x1, 1), round(gg.y1, 1), round(gg.x2, 1), round(gg.y2, 1)],
                    "width": round(gg.width, 1),
                    "best_v_ov": round(best_v, 2),
                    "best_iou_x": round(best_x, 2),
                    "reason": reason,
                }
            )

    return {
        "fp_reasons": fp_reasons,
        "fn_reasons": fn_reasons,
        "fp_details": fp_details,
        "fn_details": fn_details,
    }


# ---------------------------------------------------------------------------
# Diagnostic visualization
# ---------------------------------------------------------------------------


def _put_text(
    canvas: np.ndarray,
    text: str,
    origin: tuple[int, int],
    color: tuple[int, int, int],
    scale: float,
    thickness: int,
) -> None:
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(canvas, text, origin, font, scale, (0, 0, 0), thickness + 3, cv2.LINE_AA)
    cv2.putText(canvas, text, origin, font, scale, color, thickness, cv2.LINE_AA)


def _dashed_rect(
    canvas: np.ndarray,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: tuple[int, int, int],
    thickness: int,
    dash: int = 11,
    gap: int = 7,
) -> None:
    h, w = canvas.shape[:2]
    xa = max(0, min(w - 1, round(x1)))
    xb = max(0, min(w - 1, round(x2)))
    ya = max(0, min(h - 1, round(y1)))
    yb = max(0, min(h - 1, round(y2)))
    if xb <= xa or yb <= ya:
        return
    step = dash + gap
    for x in range(xa, xb, step):
        x_end = min(x + dash, xb)
        cv2.line(canvas, (x, ya), (x_end, ya), color, thickness, cv2.LINE_AA)
        cv2.line(canvas, (x, yb), (x_end, yb), color, thickness, cv2.LINE_AA)
    for y in range(ya, yb, step):
        y_end = min(y + dash, yb)
        cv2.line(canvas, (xa, y), (xa, y_end), color, thickness, cv2.LINE_AA)
        cv2.line(canvas, (xb, y), (xb, y_end), color, thickness, cv2.LINE_AA)


def save_diagnostic_visuals(
    summary: EvalSummary,
    images_dir: Path,
    out_dir: Path,
    *,
    show_dropped: bool = True,
) -> int:
    """Save diagnostic overlays comparing GT gaps vs predicted (and optional dropped) gaps."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    ev = summary.config.evaluation
    for res in summary.per_image:
        img_path = images_dir / res.image_name
        if not img_path.exists() or res.output is None:
            continue
        img = cv2.imread(str(img_path))
        if img is None:
            continue
        canvas = img.copy()
        h, w = canvas.shape[:2]
        thick = max(2, round(max(h, w) / 600))
        font = cv2.FONT_HERSHEY_SIMPLEX
        fscale = max(0.6, min(1.5, max(h, w) / 1800.0))

        for b in res.output.boxes:
            cv2.rectangle(
                canvas,
                (round(b.x1), round(b.y1)),
                (round(b.x2), round(b.y2)),
                (0, 180, 0),
                max(1, thick - 1),
            )

        if res.output.geometry.shelf_polygon:
            pts = np.array(
                [[round(x), round(y)] for x, y in res.output.geometry.shelf_polygon],
                dtype=np.int32,
            )
            cv2.polylines(canvas, [pts], True, (255, 255, 0), thick + 1)

        line_thick = max(6, round(max(h, w) / 260))
        for reg in res.output.geometry.regions:
            r_color = (255, 110, 220) if reg.is_inferred_empty else (0, 215, 255)
            dx1 = max(0.0, min(float(w - 1), float(reg.x1)))
            dx2 = max(0.0, min(float(w - 1), float(reg.x2)))
            if reg.has_baseline_line and abs(reg.line_slope) > 1e-9:
                x_top = (0.0 - reg.line_intercept) / reg.line_slope
                x_bot = (float(h - 1) - reg.line_intercept) / reg.line_slope
                vx_lo, vx_hi = (x_top, x_bot) if x_top <= x_bot else (x_bot, x_top)
                dx1 = max(dx1, vx_lo)
                dx2 = min(dx2, vx_hi)
            if dx2 <= dx1:
                continue
            lx1 = max(0, min(w - 1, round(dx1)))
            lx2 = max(0, min(w - 1, round(dx2)))
            ly1 = max(0, min(h - 1, round(reg.baseline_y_at(dx1))))
            ly2 = max(0, min(h - 1, round(reg.baseline_y_at(dx2))))
            cv2.line(canvas, (lx1, ly1), (lx2, ly2), (15, 15, 15), line_thick + 4, cv2.LINE_AA)
            cv2.line(canvas, (lx1, ly1), (lx2, ly2), r_color, line_thick, cv2.LINE_AA)
            ang = reg.angle_deg
            ang_str = f", {ang:+.1f}d" if abs(ang) >= 0.1 else ""
            fill_pct = f"{reg.row.fill_rate * 100:.0f}%"
            r_tag = (
                f"R{reg.row.index} [EMPTY]"
                if reg.is_inferred_empty
                else f"R{reg.row.index} (n={len(reg.row.boxes)}, {fill_pct}{ang_str})"
            )
            (tw, _), _ = cv2.getTextSize(r_tag, font, fscale * 0.72, max(2, thick))
            tag_x = max(8, min(max(8, w - tw - 8), lx1 + 6))
            tag_y = max(round(28 * fscale), min(h - 12, ly1 - round(14 * fscale)))
            _put_text(canvas, r_tag, (tag_x, tag_y), r_color, fscale * 0.72, max(2, thick))

        score_map: dict[int, Stage2BScore] = {id(s.gap): s for s in res.output.stage2b_scores}
        tp_preds = {m.pred_idx for m in res.match.matches}
        tp_gts = {m.gt_idx for m in res.match.matches}

        overlay = canvas.copy()
        for idx, pg in enumerate(res.pred_gaps):
            color = (0, 255, 120) if idx in tp_preds else (0, 0, 255)
            cv2.rectangle(
                overlay, (round(pg.x1), round(pg.y1)), (round(pg.x2), round(pg.y2)), color, -1
            )
        cv2.addWeighted(overlay, 0.32, canvas, 0.68, 0.0, dst=canvas)

        for idx, pg in enumerate(res.pred_gaps):
            is_tp = idx in tp_preds
            color = (0, 220, 80) if is_tp else (0, 0, 255)
            sc = score_map.get(id(pg))
            score_txt = f" {sc.score:+.1f}" if sc is not None else ""
            tag = f"{'TP' if is_tp else 'FP'} R{pg.row_index}{score_txt}"
            cv2.rectangle(
                canvas, (round(pg.x1), round(pg.y1)), (round(pg.x2), round(pg.y2)), color, thick + 1
            )
            _put_text(
                canvas,
                tag,
                (round(pg.x1) + 4, max(30, round(pg.y1) - 8)),
                color,
                fscale,
                max(2, thick),
            )

        if show_dropped and (res.output.stage2a_dropped or res.output.stage2b_dropped):
            s1_tp_ids: set[int] = set()
            if res.stage1_match is not None:
                s1_tp_ids = {
                    id(res.output.stage1_gaps[m.pred_idx]) for m in res.stage1_match.matches
                }
            else:
                m1 = match_gaps_row_aligned(
                    res.output.stage1_gaps,
                    res.gt_gaps,
                    v_overlap_thresh=ev.v_overlap_thresh,
                    iou_x_thresh=ev.iou_x_thresh,
                )
                s1_tp_ids = {id(res.output.stage1_gaps[m.pred_idx]) for m in m1.matches}

            dropped_2a_ids = {id(g) for g in res.output.stage2a_dropped}
            s2a_survivors = [g for g in res.output.stage1_gaps if id(g) not in dropped_2a_ids]
            m2a = res.stage2a_match or match_gaps_row_aligned(
                s2a_survivors,
                res.gt_gaps,
                v_overlap_thresh=ev.v_overlap_thresh,
                iou_x_thresh=ev.iou_x_thresh,
            )
            s2a_tp_ids = {id(s2a_survivors[m.pred_idx]) for m in m2a.matches}

            for g in res.output.stage2a_dropped:
                is_kill = id(g) in s1_tp_ids
                color = (0, 255, 255) if is_kill else (185, 185, 185)
                tag = "KILL-2A" if is_kill else "x2A"
                _dashed_rect(
                    canvas,
                    g.x1,
                    g.y1,
                    g.x2,
                    g.y2,
                    color,
                    thick + 1 if is_kill else max(1, thick - 1),
                )
                _put_text(
                    canvas,
                    tag,
                    (max(2, round(g.x1) + 3), max(20, round(g.y1) - 5)),
                    color,
                    fscale * 0.8,
                    max(1, thick - 1),
                )
            for g in res.output.stage2b_dropped:
                is_kill = id(g) in s2a_tp_ids
                sc = score_map.get(id(g))
                sc_str = f"({sc.score:+.1f})" if sc is not None else ""
                color = (0, 255, 255) if is_kill else (230, 80, 230)
                tag = f"{'KILL-2B' if is_kill else 'x2B'}{sc_str}"
                _dashed_rect(
                    canvas,
                    g.x1,
                    g.y1,
                    g.x2,
                    g.y2,
                    color,
                    thick + 1 if is_kill else max(1, thick - 1),
                )
                _put_text(
                    canvas,
                    tag,
                    (max(2, round(g.x1) + 3), max(20, round(g.y1) - 5)),
                    color,
                    fscale * 0.8,
                    max(1, thick - 1),
                )

        for idx, gg in enumerate(res.gt_gaps):
            is_tp = idx in tp_gts
            color = (255, 120, 0) if is_tp else (0, 165, 255)
            tag = "GT(hit)" if is_tp else "FN(miss)"
            cv2.rectangle(
                canvas, (round(gg.x1), round(gg.y1)), (round(gg.x2), round(gg.y2)), color, thick + 2
            )
            _put_text(
                canvas,
                tag,
                (round(gg.x1) + 4, min(h - 10, round(gg.y2) + 28)),
                color,
                fscale,
                max(2, thick),
            )

        cfg = summary.config
        geom = res.output.geometry
        sb = cfg.stage2b_verifier
        banner_l1 = (
            f"{res.image_name} | TP={res.match.tp} FP={res.match.fp} FN={res.match.fn} | "
            f"Pred: S1={res.stage1_pred_count}->2A={res.stage2a_pred_count}"
            f"->Final={res.pred_gap_count} | Rows={res.row_count} "
            f"Tilt={res.tilt_deg:+.1f}d [{geom.tilt_mode_used}] "
            f"Fill={res.fill_rate * 100:.1f}%"
        )
        banner_l2 = (
            f"conf={cfg.stage1_filtering.conf_threshold} "
            f"k={cfg.stage1_gaps.gap_width_multiplier} "
            f"2A={cfg.stage2a_lowconf.enabled} 2B={res.stage2b_ran} "
            f"thr={sb.threshold_mode}:{sb.threshold_global:.4f} | "
            f"Lat={res.latency_ms:.1f}ms"
        )
        banner_h = round(115 * max(0.85, fscale))
        cv2.rectangle(canvas, (10, 10), (min(w - 10, 2150), 10 + banner_h), (20, 20, 20), -1)
        cv2.putText(
            canvas,
            banner_l1,
            (24, 10 + round(banner_h * 0.42)),
            font,
            fscale * 0.85,
            (255, 255, 255),
            max(2, thick),
            cv2.LINE_AA,
        )
        cv2.putText(
            canvas,
            banner_l2,
            (24, 10 + round(banner_h * 0.82)),
            font,
            fscale * 0.72,
            (180, 240, 255),
            max(1, thick),
            cv2.LINE_AA,
        )

        scale = min(1.0, 1600.0 / max(h, w))
        if scale < 1.0:
            canvas = cv2.resize(
                canvas, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA
            )
        cv2.imwrite(
            str(out_dir / f"{Path(res.image_name).stem}_eval.jpg"),
            canvas,
            [cv2.IMWRITE_JPEG_QUALITY, 85],
        )
        saved += 1
    return saved


# ---------------------------------------------------------------------------
# Result-only Markdown report (no prose commentary)
# ---------------------------------------------------------------------------


def _fmt(val: float | None, digits: int = 2, suffix: str = "") -> str:
    if val is None:
        return "n/a"
    return f"{val:.{digits}f}{suffix}"


def render_markdown_report(
    summary: EvalSummary,
    error_analysis: dict[str, Any],
    *,
    coco_json: Path,
    labels_dir: Path,
    run_name: str | None = None,
    config_path: Path | None = None,
    config_hash: str | None = None,
) -> str:
    """Render a compact, result-only Markdown report (metadata + metric tables only)."""
    cfg = summary.config
    ev = cfg.evaluation
    cfg_hash = config_hash or compute_config_hash(cfg)
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    lines: list[str] = [
        "# Post-Processing v2 Evaluation Report",
        "",
        f"- **Generated (UTC):** `{now_str}`",
        f"- **Run name:** `{run_name or (config_path.stem if config_path else 'default')}`",
        f"- **Config:** `{config_path.as_posix() if config_path else 'default'}` (`{cfg_hash}`)",
        (
            f"- **COCO GT:** `{coco_json.as_posix()}` "
            f"({len(summary.per_image)} images, {summary.total_gt_gaps} GT gaps)"
        ),
        (
            f"- **Labels / Predictions:** `{labels_dir.as_posix()}` "
            f"(`conf >= {cfg.stage1_filtering.conf_threshold}`)"
        ),
        (
            f"- **Matching (ADR-0002 §4):** `v_overlap >= {ev.v_overlap_thresh:.2f}`, "
            f"`IoU_x >= {ev.iou_x_thresh:.2f}`, NFR-02 (`P >= {ev.nfr02_min_precision:.2f}`, "
            f"`R >= {ev.nfr02_min_recall:.2f}`)"
        ),
        "",
        "## 1. Stage Progression",
        "",
        (
            "| Stage | Pred | TP | FP | FN | P | R | F1 | Mean `IoU_x` | Mean `v_ov` | "
            "Mean Lat | p95 Lat | NFR-02 |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]

    stages = summary.stage_progression or [
        StageStats(
            name="Final",
            pred=summary.total_pred_gaps,
            tp=summary.tp,
            fp=summary.fp,
            fn=summary.fn,
            precision=summary.precision,
            recall=summary.recall,
            f1=summary.f1,
            mean_iou_x=summary.mean_iou_x,
            mean_v_overlap=summary.mean_v_overlap,
            mean_latency_ms=summary.mean_latency_ms,
            p95_latency_ms=summary.p95_latency_ms,
            nfr02_pass=(
                summary.precision >= ev.nfr02_min_precision
                and summary.recall >= ev.nfr02_min_recall
            ),
        )
    ]
    for st in stages:
        verdict = "PASS" if st.nfr02_pass else "FAIL"
        lines.append(
            f"| {st.name} | {st.pred} | {st.tp} | {st.fp} | {st.fn} | "
            f"{st.precision:.4f} | {st.recall:.4f} | {st.f1:.4f} | "
            f"{st.mean_iou_x:.4f} | {st.mean_v_overlap:.4f} | "
            f"{st.mean_latency_ms:.2f} ms | {st.p95_latency_ms:.2f} ms | **{verdict}** |"
        )

    lines.extend(
        [
            "",
            "## 2. Error Breakdown",
            "",
            "### False Positives (FP)",
            "",
            "| Category | Count |",
            "|---|---:|",
        ]
    )
    for k, v in error_analysis["fp_reasons"].items():
        lines.append(f"| `{k}` | {v} |")

    lines.extend(
        [
            "",
            "### False Negatives (FN)",
            "",
            "| Category | Count |",
            "|---|---:|",
        ]
    )
    for k, v in error_analysis["fn_reasons"].items():
        lines.append(f"| `{k}` | {v} |")

    filter_stages = [st for st in stages if st.name != "Stage 1"]
    if filter_stages:
        lines.extend(
            [
                "",
                "### Stage Filter Drops",
                "",
                "| Stage | Dropped | FP Dropped | TP Dropped |",
                "|---|---:|---:|---:|",
            ]
        )
        for st in filter_stages:
            lines.append(f"| {st.name} | {st.dropped_total} | {st.dropped_fp} | {st.dropped_tp} |")

    lines.extend(
        [
            "",
            "## 3. Per-Image Results",
            "",
            "| Image | Res | GT | S1 | 2A | Final | TP/FP/FN | P | R | Fill | Lat (ms) |",
            "|---|---|---:|---:|---:|---:|:---:|---:|---:|---:|---:|",
        ]
    )
    for r in summary.per_image:
        s1_c = r.stage1_pred_count if r.stage1_pred_count or r.stage1_match else r.pred_gap_count
        s2a_c = r.stage2a_pred_count if cfg.stage2a_lowconf.enabled else "-"
        lines.append(
            f"| `{r.image_name}` | {r.width}x{r.height} | {r.gt_gap_count} | "
            f"{s1_c} | {s2a_c} | {r.pred_gap_count} | "
            f"{r.match.tp}/{r.match.fp}/{r.match.fn} | "
            f"{r.precision:.3f} | {r.recall:.3f} | {r.fill_rate * 100:.1f}% | {r.latency_ms:.2f} |"
        )

    if summary.stage2b_ran:
        res_stats = summary.resource_stats
        timing = res_stats.get("timing", {})
        vram = res_stats.get("vram", {})
        vinfo = summary.verifier_info
        sb = cfg.stage2b_verifier
        lines.extend(
            [
                "",
                "## 4. Runtime & Resources",
                "",
                "| Component | Mean ms/img | Median ms/img | p95 ms/img | Max ms/img |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for key, label in (
            ("stage1_ms", "Stage 1"),
            ("stage2a_ms", "Stage 2A"),
            ("stage2b_crop_ms", "Stage 2B crop"),
            ("stage2b_gpu_ms", "Stage 2B forward"),
            ("stage2b_ms", "Stage 2B total"),
            ("total_ms", "Total Post-Process"),
        ):
            st_t = timing.get(key, {})
            lines.append(
                f"| {label} | {_fmt(st_t.get('mean'))} | {_fmt(st_t.get('median'))} | "
                f"{_fmt(st_t.get('p95'))} | {_fmt(st_t.get('max'))} |"
            )

        thr_desc = (
            f"global ({sb.threshold_global})"
            if sb.threshold_mode == "global"
            else f"split (int={sb.threshold_interior}, edge={sb.threshold_edge})"
        )
        startup_total = (
            float(vinfo.get("model_load_ms", 0.0))
            + float(vinfo.get("text_precompute_ms", 0.0))
            + float(vinfo.get("warmup_ms", 0.0))
        )
        dev_name = vinfo.get("device", sb.device)
        dtype_name = vinfo.get("dtype", "n/a")
        crops_mean = res_stats.get("crops_per_image_mean", 0.0)
        crops_max = res_stats.get("crops_per_image_max", 0)
        lines.extend(
            [
                "",
                "| Resource | Value |",
                "|---|---:|",
                f"| Model | `{vinfo.get('model_id', sb.model_id)}` |",
                f"| Device / dtype | `{dev_name}` / `{dtype_name}` |",
                f"| Threshold | `{thr_desc}` |",
                f"| Crops / image (mean / max) | {crops_mean:.2f} / {crops_max} |",
                f"| Total crops | {res_stats.get('crops_total', 0)} |",
                f"| Model load | {_fmt(vinfo.get('model_load_ms'), suffix=' ms')} |",
                f"| Text precompute | {_fmt(vinfo.get('text_precompute_ms'), suffix=' ms')} |",
                f"| Warm-up | {_fmt(vinfo.get('warmup_ms'), suffix=' ms')} |",
                f"| Startup total | {startup_total:.2f} ms |",
                f"| Peak VRAM allocated | {_fmt(vram.get('peak_vram_allocated_mb'), 1, ' MB')} |",
                f"| Peak VRAM reserved | {_fmt(vram.get('peak_vram_reserved_mb'), 1, ' MB')} |",
            ]
        )

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_config_from_args(args: argparse.Namespace) -> PostprocessConfig:
    cfg = PostprocessConfig.from_yaml(args.config)
    s2a = cfg.stage2a_lowconf.model_copy()
    s2b = cfg.stage2b_verifier.model_copy()
    if args.stage1_only:
        s2a.enabled = False
        s2b.enabled = False
    if args.no_stage2b:
        s2b.enabled = False
    if args.device is not None:
        s2b.device = args.device
    if args.threshold_mode is not None:
        s2b.threshold_mode = args.threshold_mode
    if args.siglip_threshold is not None:
        s2b.threshold_global = args.siglip_threshold
    return cfg.model_copy(update={"stage2a_lowconf": s2a, "stage2b_verifier": s2b})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("shelfmon/postprocess/config.yaml"),
        help="Path to post-processing YAML config (default: shelfmon/postprocess/config.yaml).",
    )
    parser.add_argument(
        "--coco-json",
        type=Path,
        default=Path("data/gap_eval/roboflow_v4/valid/_annotations.coco.json"),
        help="COCO gap annotations for a non-test split.",
    )
    parser.add_argument(
        "--labels-dir",
        type=Path,
        default=Path("data/gap_eval/preds_yolo26s_ep20_o2m06_val30"),
        help="Directory with 5-col GT or 6-col detector YOLO .txt files.",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=None,
        help=("Directory with original images (required when Stage 2B is enabled or --save-vis)."),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("var/eval_runs"),
        help="Base output directory; isolated subfolder is created per config hash.",
    )
    parser.add_argument("--run-name", type=str, default=None, help="Optional prefix for run dir.")
    parser.add_argument(
        "--stage1-only",
        action="store_true",
        help="Disable Stage 2A and Stage 2B (evaluate Stage 1 pure-bbox only).",
    )
    parser.add_argument(
        "--no-stage2b",
        action="store_true",
        help="Disable Stage 2B SigLIP2 (evaluate pure-CPU Stage 1 -> Stage 2A).",
    )
    parser.add_argument(
        "--save-vis", action="store_true", help="Save overlays under <run_dir>/vis/."
    )
    parser.add_argument(
        "--no-dropped-overlay",
        action="store_true",
        help="Omit Stage 2A / Stage 2B dropped dashed boxes in --save-vis overlays.",
    )
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default=None)
    parser.add_argument("--siglip-threshold", type=float, default=None)
    parser.add_argument("--threshold-mode", choices=["global", "split"], default=None)
    args = parser.parse_args(argv)

    try:
        assert_not_test_split(args.coco_json, args.labels_dir, args.images_dir)
    except ValueError as exc:
        parser.error(str(exc))

    cfg = _build_config_from_args(args)
    images_dir = args.images_dir
    default_coco = Path("data/gap_eval/roboflow_v4/valid/_annotations.coco.json")
    if images_dir is None and (cfg.stage2b_verifier.enabled or args.save_vis):
        default_images = Path("data/sku110k_subset/images/val")
        if args.coco_json == default_coco and default_images.exists():
            images_dir = default_images
        else:
            parser.error(
                "--images-dir is required when Stage 2B is enabled or --save-vis is set "
                "(pass --no-stage2b or --stage1-only for pure-bbox runs)."
            )

    samples = load_coco_gap_annotations(args.coco_json)
    summary = evaluate_dataset(
        samples,
        args.labels_dir,
        cfg,
        images_dir=images_dir,
        keep_outputs=True,
    )
    errors = analyze_errors(summary)

    run_dir, cfg_hash = resolve_run_dir(
        args.out_dir,
        run_name=args.run_name,
        config_path=args.config,
        coco_json=args.coco_json,
        config=cfg,
    )
    run_dir.mkdir(parents=True, exist_ok=True)

    config_used_path = run_dir / "config_used.yaml"
    config_used_path.write_text(
        yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    if args.save_vis and images_dir is not None:
        save_diagnostic_visuals(
            summary,
            images_dir,
            run_dir / "vis",
            show_dropped=not args.no_dropped_overlay,
        )

    report_md = render_markdown_report(
        summary,
        errors,
        coco_json=args.coco_json,
        labels_dir=args.labels_dir,
        run_name=args.run_name,
        config_path=args.config,
        config_hash=cfg_hash,
    )
    report_path = run_dir / "report.md"
    report_path.write_text(report_md, encoding="utf-8")

    payload = {
        "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "run_name": args.run_name or args.config.stem,
        "config_path": args.config.as_posix(),
        "config_hash": cfg_hash,
        "coco_json": args.coco_json.as_posix(),
        "labels_dir": args.labels_dir.as_posix(),
        "images_dir": images_dir.as_posix() if images_dir else None,
        "config": cfg.model_dump(mode="json"),
        "stage_progression": [
            {
                "name": st.name,
                "pred": st.pred,
                "tp": st.tp,
                "fp": st.fp,
                "fn": st.fn,
                "precision": round(st.precision, 4),
                "recall": round(st.recall, 4),
                "f1": round(st.f1, 4),
                "mean_iou_x": round(st.mean_iou_x, 4),
                "mean_v_overlap": round(st.mean_v_overlap, 4),
                "mean_latency_ms": round(st.mean_latency_ms, 2),
                "p95_latency_ms": round(st.p95_latency_ms, 2),
                "nfr02_pass": st.nfr02_pass,
                "dropped_total": st.dropped_total,
                "dropped_fp": st.dropped_fp,
                "dropped_tp": st.dropped_tp,
            }
            for st in summary.stage_progression
        ],
        "final_metrics": {
            "tp": summary.tp,
            "fp": summary.fp,
            "fn": summary.fn,
            "precision": round(summary.precision, 4),
            "recall": round(summary.recall, 4),
            "f1": round(summary.f1, 4),
            "mean_iou_x": round(summary.mean_iou_x, 4),
            "mean_v_overlap": round(summary.mean_v_overlap, 4),
            "mean_latency_ms": round(summary.mean_latency_ms, 2),
            "p95_latency_ms": round(summary.p95_latency_ms, 2),
        },
        "errors": errors,
        "verifier": summary.verifier_info,
        "resources": summary.resource_stats,
        "per_image": [
            {
                "image": r.image_name,
                "width": r.width,
                "height": r.height,
                "gt": r.gt_gap_count,
                "stage1_pred": r.stage1_pred_count,
                "stage2a_pred": r.stage2a_pred_count,
                "final_pred": r.pred_gap_count,
                "tp": r.match.tp,
                "fp": r.match.fp,
                "fn": r.match.fn,
                "precision": round(r.precision, 4),
                "recall": round(r.recall, 4),
                "fill_rate": round(r.fill_rate, 4),
                "latency_ms": r.latency_ms,
                "timings_ms": {k: round(v, 3) for k, v in r.timings_ms.items()},
            }
            for r in summary.per_image
        ],
    }
    results_path = run_dir / "results.json"
    results_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    for st in summary.stage_progression:
        print(
            f"  {st.name:<11} pred={st.pred:3d} TP={st.tp:3d} FP={st.fp:3d} FN={st.fn:3d} "
            f"P={st.precision:.4f} R={st.recall:.4f} F1={st.f1:.4f} "
            f"IoU_x={st.mean_iou_x:.4f} v_ov={st.mean_v_overlap:.4f} "
            f"lat={st.mean_latency_ms:.2f}ms"
        )
    print(f"Run artifacts written to {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
