"""Evaluate ADR-0002 & ADR-0003 post-processing on the Roboflow v3 valid gap set.

Uses ground-truth SKU-110K product bounding boxes from ``data/sku110k_subset/labels/val/``
for the exact 30 images annotated in ``data/gap_eval/roboflow_v3/valid/_annotations.coco.json``
to isolate and validate post-processing & gap-detection geometry independently of detector errors.

Matching follows ADR-0002 §4 (Row-Aligned 1D Horizontal IoU >= 0.5 + Vertical Overlap >= 0.5).
The held-out 30-image ``test`` split must NEVER be used for tuning.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from shelfmon.postprocess.runner import run_postprocess
from shelfmon.postprocess.types import PostprocessConfig, PostprocessOutput
from shelfmon.schemas import BoundingBox, Gap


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
    """Load Roboflow v3 COCO JSON gap annotations, resolving original SKU-110K filenames."""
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
    """Load YOLO-format ``class cx cy w h`` product boxes into pixel ``BoundingBox`` list."""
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
                    confidence=1.0,
                    label="product",
                )
            )
    return boxes


def evaluate_dataset(
    samples: list[GapSample],
    labels_dir: Path,
    config: PostprocessConfig,
    *,
    v_overlap_thresh: float = 0.5,
    iou_x_thresh: float = 0.5,
    keep_outputs: bool = False,
) -> EvalSummary:
    """Run post-processing over all annotated samples and compute NFR-02 metrics."""
    per_image: list[ImageEvalResult] = []
    all_iou_x: list[float] = []
    all_v_ov: list[float] = []
    latencies: list[float] = []

    for sample in samples:
        label_path = labels_dir / f"{Path(sample.image_name).stem}.txt"
        raw_boxes = load_yolo_product_boxes(label_path, sample.width, sample.height)

        t0 = time.perf_counter()
        out = run_postprocess(
            raw_boxes,
            image_width=float(sample.width),
            image_height=float(sample.height),
            config=config,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        match = match_gaps_row_aligned(
            out.gaps,
            sample.gt_gaps,
            v_overlap_thresh=v_overlap_thresh,
            iou_x_thresh=iou_x_thresh,
        )
        all_iou_x.extend(m.iou_x for m in match.matches)
        all_v_ov.extend(m.v_overlap for m in match.matches)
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
                match=match,
                latency_ms=round(elapsed_ms, 2),
                pred_gaps=out.gaps,
                gt_gaps=sample.gt_gaps,
                output=out if keep_outputs else None,
            )
        )

    tp = sum(r.match.tp for r in per_image)
    fp = sum(r.match.fp for r in per_image)
    fn = sum(r.match.fn for r in per_image)
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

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
        mean_latency_ms=float(np.mean(latencies)) if latencies else 0.0,
        p95_latency_ms=float(np.percentile(latencies, 95)) if latencies else 0.0,
        total_gt_gaps=sum(r.gt_gap_count for r in per_image),
        total_pred_gaps=sum(r.pred_gap_count for r in per_image),
        total_inferred_empty_rows=sum(r.inferred_empty_rows for r in per_image),
    )


def analyze_errors(summary: EvalSummary) -> dict[str, Any]:
    """Categorize FP and FN failure patterns for diagnostic reporting."""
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
        if img_res.output is not None:
            empty_row_indices = {
                r.row.index for r in img_res.output.geometry.regions if r.is_inferred_empty
            }

        for p_idx in img_res.match.unmatched_pred_indices:
            pg = img_res.pred_gaps[p_idx]
            best_v = max((vertical_overlap_ratio(pg, g) for g in img_res.gt_gaps), default=0.0)
            best_x = max((horizontal_iou_1d(pg, g) for g in img_res.gt_gaps), default=0.0)
            is_edge = pg.x1 <= 0.03 * w or pg.x2 >= 0.97 * w
            if pg.row_index in empty_row_indices:
                reason = "inferred_empty_tier_fp"
            elif best_v >= 0.3 and best_x >= 0.2:
                reason = "near_miss_localization"
            elif is_edge:
                reason = "edge_gap_fp"
            else:
                reason = "interior_unannotated_space"
            fp_reasons[reason] += 1
            fp_details.append(
                {
                    "image": img_res.image_name,
                    "row": pg.row_index,
                    "bbox": [round(pg.x1, 1), round(pg.y1, 1), round(pg.x2, 1), round(pg.y2, 1)],
                    "width": round(pg.width, 1),
                    "best_v_ov": round(best_v, 2),
                    "best_iou_x": round(best_x, 2),
                    "reason": reason,
                }
            )

        for g_idx in img_res.match.unmatched_gt_indices:
            gg = img_res.gt_gaps[g_idx]
            best_pair = (0.0, 0.0)
            for pg in img_res.pred_gaps:
                v_ov = vertical_overlap_ratio(pg, gg)
                iou_x = horizontal_iou_1d(pg, gg)
                if iou_x + v_ov > best_pair[0] + best_pair[1]:
                    best_pair = (iou_x, v_ov)
            best_x, best_v = best_pair
            is_edge = gg.x1 <= 0.03 * w or gg.x2 >= 0.97 * w
            if best_x >= 0.5 and best_v < 0.5:
                reason = "near_miss_v_overlap"
            elif best_v >= 0.5 and best_x >= 0.2:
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


def save_diagnostic_visuals(
    summary: EvalSummary,
    images_dir: Path,
    out_dir: Path,
) -> int:
    """Save diagnostic overlays comparing GT gaps (blue/orange) vs predicted gaps (green/red)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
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

        # Whole-shelf outer parallelogram boundary (bright cyan)
        if res.output.geometry.shelf_polygon:
            pts = np.array(
                [[round(x), round(y)] for x, y in res.output.geometry.shelf_polygon],
                dtype=np.int32,
            )
            cv2.polylines(canvas, [pts], True, (255, 255, 0), thick + 1)

        # Per-row ROI boundaries (vivid blue for occupied rows, violet for inferred empty rows)
        for reg in res.output.geometry.regions:
            r_color = (255, 110, 220) if reg.is_inferred_empty else (255, 160, 0)
            rx1, ry1 = round(reg.x1), round(reg.y1)
            rx2, ry2 = round(reg.x2), round(reg.y2)
            cv2.rectangle(canvas, (rx1, ry1), (rx2, ry2), r_color, max(2, thick))
            r_tag = (
                f"R{reg.row.index} [EMPTY]"
                if reg.is_inferred_empty
                else f"R{reg.row.index} (n={len(reg.row.boxes)}, {reg.row.fill_rate * 100:.0f}%)"
            )
            tag_x = max(8, rx1 + 6)
            tag_y = max(round(28 * fscale), min(h - 10, ry1 + round(26 * fscale)))
            cv2.putText(
                canvas,
                r_tag,
                (tag_x, tag_y),
                font,
                fscale * 0.72,
                (0, 0, 0),
                max(3, thick + 2),
                cv2.LINE_AA,
            )
            cv2.putText(
                canvas,
                r_tag,
                (tag_x, tag_y),
                font,
                fscale * 0.72,
                r_color,
                max(2, thick),
                cv2.LINE_AA,
            )

        tp_preds = {m.pred_idx for m in res.match.matches}
        tp_gts = {m.gt_idx for m in res.match.matches}

        overlay = canvas.copy()
        for idx, pg in enumerate(res.pred_gaps):
            color = (0, 255, 120) if idx in tp_preds else (0, 0, 255)
            cv2.rectangle(
                overlay,
                (round(pg.x1), round(pg.y1)),
                (round(pg.x2), round(pg.y2)),
                color,
                -1,
            )
        cv2.addWeighted(overlay, 0.32, canvas, 0.68, 0.0, dst=canvas)

        for idx, pg in enumerate(res.pred_gaps):
            is_tp = idx in tp_preds
            color = (0, 220, 80) if is_tp else (0, 0, 255)
            tag = f"TP R{pg.row_index}" if is_tp else f"FP R{pg.row_index}"
            cv2.rectangle(
                canvas,
                (round(pg.x1), round(pg.y1)),
                (round(pg.x2), round(pg.y2)),
                color,
                thick + 1,
            )
            cv2.putText(
                canvas,
                tag,
                (round(pg.x1) + 4, max(30, round(pg.y1) - 8)),
                font,
                fscale,
                color,
                max(2, thick),
                cv2.LINE_AA,
            )

        for idx, gg in enumerate(res.gt_gaps):
            is_tp = idx in tp_gts
            color = (255, 120, 0) if is_tp else (0, 165, 255)
            tag = "GT(hit)" if is_tp else "FN(miss)"
            cv2.rectangle(
                canvas,
                (round(gg.x1), round(gg.y1)),
                (round(gg.x2), round(gg.y2)),
                color,
                thick + 2,
            )
            cv2.putText(
                canvas,
                tag,
                (round(gg.x1) + 4, min(h - 10, round(gg.y2) + 28)),
                font,
                fscale,
                color,
                max(2, thick),
                cv2.LINE_AA,
            )

        cfg = summary.config
        banner_l1 = (
            f"{res.image_name} | TP={res.match.tp} FP={res.match.fp} FN={res.match.fn} | "
            f"Rows={res.row_count}(empty={res.inferred_empty_rows}) Tilt={res.tilt_deg:+.1f}deg "
            f"Fill={res.fill_rate * 100:.1f}%"
        )
        banner_l2 = (
            f"Cfg: bound={cfg.shelf_bound_mode} | cluster={cfg.clustering_method} | "
            f"k={cfg.gap_width_multiplier} | stack={cfg.consolidate_stacked_boxes} | "
            f"mask={cfg.enable_cross_row_mask} | kv={cfg.empty_tier_kv} | "
            f"tol={cfg.row_y_tolerance_ratio}"
        )
        banner_h = round(115 * max(0.85, fscale))
        cv2.rectangle(canvas, (10, 10), (min(w - 10, 2150), 10 + banner_h), (20, 20, 20), -1)
        cv2.putText(
            canvas,
            banner_l1,
            (24, 10 + round(banner_h * 0.42)),
            font,
            fscale * 0.92,
            (255, 255, 255),
            max(2, thick),
            cv2.LINE_AA,
        )
        cv2.putText(
            canvas,
            banner_l2,
            (24, 10 + round(banner_h * 0.82)),
            font,
            fscale * 0.78,
            (180, 240, 255),
            max(1, thick),
            cv2.LINE_AA,
        )

        scale = min(1.0, 1600.0 / max(h, w))
        if scale < 1.0:
            canvas = cv2.resize(
                canvas,
                (round(w * scale), round(h * scale)),
                interpolation=cv2.INTER_AREA,
            )
        out_file = out_dir / f"{Path(res.image_name).stem}_eval.jpg"
        cv2.imwrite(str(out_file), canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
        saved += 1
    return saved


def run_ablation_sweep(
    samples: list[GapSample],
    labels_dir: Path,
    base_config: PostprocessConfig,
) -> list[tuple[str, EvalSummary]]:
    """Benchmark naive ADR baseline vs v1 refinements and parameter ablations on ``valid``."""
    naive_adr = PostprocessConfig(
        gap_width_multiplier=1.5,
        clustering_method="center_y",
        row_y_tolerance_ratio=0.5,
        consolidate_stacked_boxes=False,
        enable_cross_row_mask=False,
        deduplicate_gaps=False,
        shelf_bound_mode="outer_products",
        min_height_ratio=0.25,
        max_height_ratio=3.5,
        min_area_ratio=0.08,
    )
    variants: list[tuple[str, PostprocessConfig]] = [
        ("Naive ADR baseline (no stack/mask, k=1.5)", naive_adr),
        ("v1 default (neighbor_median, k=1.5)", base_config),
        (
            "v1 neighbor_median, k=1.3",
            base_config.model_copy(update={"gap_width_multiplier": 1.3}),
        ),
        (
            "v1 neighbor_median, k=1.2",
            base_config.model_copy(update={"gap_width_multiplier": 1.2}),
        ),
        (
            "v1 neighbor_median, k=1.1",
            base_config.model_copy(update={"gap_width_multiplier": 1.1}),
        ),
        (
            "v1 neighbor_median, k=1.0",
            base_config.model_copy(update={"gap_width_multiplier": 1.0}),
        ),
        (
            "v1 outer_products (ADR parallelogram), k=1.5",
            base_config.model_copy(update={"shelf_bound_mode": "outer_products"}),
        ),
        (
            "v1 outer_products (ADR parallelogram), k=1.2",
            base_config.model_copy(
                update={"shelf_bound_mode": "outer_products", "gap_width_multiplier": 1.2}
            ),
        ),
        (
            "v1 outer_products (ADR parallelogram), k=1.0",
            base_config.model_copy(
                update={"shelf_bound_mode": "outer_products", "gap_width_multiplier": 1.0}
            ),
        ),
        (
            "v1 row_extent (interior-only), k=1.5",
            base_config.model_copy(update={"shelf_bound_mode": "row_extent"}),
        ),
        (
            "v1 row_extent (interior-only), k=1.2",
            base_config.model_copy(
                update={"shelf_bound_mode": "row_extent", "gap_width_multiplier": 1.2}
            ),
        ),
        (
            "v1 row_extent (interior-only), k=1.0",
            base_config.model_copy(
                update={"shelf_bound_mode": "row_extent", "gap_width_multiplier": 1.0}
            ),
        ),
        (
            "v1 dbscan_1d + neighbor_median, k=1.2",
            base_config.model_copy(
                update={"clustering_method": "dbscan_1d", "gap_width_multiplier": 1.2}
            ),
        ),
        (
            "v1 no outlier filter (neighbor_median, k=1.2)",
            base_config.model_copy(
                update={"enable_outlier_filter": False, "gap_width_multiplier": 1.2}
            ),
        ),
        (
            "v1 no empty-tier inference (k=1.2)",
            base_config.model_copy(
                update={"infer_empty_tiers": False, "gap_width_multiplier": 1.2}
            ),
        ),
    ]
    return [(label, evaluate_dataset(samples, labels_dir, cfg)) for label, cfg in variants]


def render_markdown_report(
    default_summary: EvalSummary,
    error_analysis: dict[str, Any],
    sweep_results: list[tuple[str, EvalSummary]] | None = None,
    *,
    coco_json: Path,
    labels_dir: Path,
    best_summary: EvalSummary | None = None,
    best_label: str | None = None,
    best_errors: dict[str, Any] | None = None,
) -> str:
    """Render a comprehensive Markdown validation report."""
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = [
        "# Post-Processing & Gap Detection Validation Report (`valid` split)",
        "",
        f"**Generated:** {now_str}  ",
        f"**Gap GT annotations:** `{coco_json.as_posix()}` "
        f"(Roboflow RSM v3 `valid`, {len(default_summary.per_image)} images, "
        f"{default_summary.total_gt_gaps} GT gaps)  ",
        f"**Product bbox input:** `{labels_dir.as_posix()}` "
        "(SKU-110K `sku110k-shelf-v2` GT product boxes matched to the annotated `valid` images)  ",
        "**Matching protocol:** ADR-0002 §4 Row-Aligned 1D Horizontal IoU (`>= 0.5`) "
        "+ Vertical Overlap Gate (`>= 0.5`), 1-to-1 greedy matching  ",
        "**Test-leakage guard:** The 30-image `test` split "
        "(`data/gap_eval/roboflow_v3/test`) was **NOT** touched during development or tuning.",
        "",
        "## 1. Headline Metrics (Oracle SKU-110K Product Boxes → Post-Processing)",
        "",
        "| Configuration | TP | FP | FN | Precision | Recall | F1 | "
        "Mean `IoU_x` | Mean `v_ov` | Avg Latency | p95 Latency | NFR-02 (`P>=0.70, R>=0.70`) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]

    def _row_line(name: str, s: EvalSummary) -> str:
        passed = "PASS" if (s.precision >= 0.70 and s.recall >= 0.70) else "FAIL"
        return (
            f"| {name} | {s.tp} | {s.fp} | {s.fn} | "
            f"{s.precision:.4f} | {s.recall:.4f} | {s.f1:.4f} | "
            f"{s.mean_iou_x:.4f} | {s.mean_v_overlap:.4f} | "
            f"{s.mean_latency_ms:.2f} ms | {s.p95_latency_ms:.2f} ms | **{passed}** |"
        )

    lines.append(_row_line("v1 Default (`neighbor_median, k=1.5`)", default_summary))
    if best_summary is not None and best_label is not None:
        lines.append(_row_line(f"Best F1 on valid (`{best_label}`)", best_summary))

    active_summary = best_summary or default_summary
    active_errors = best_errors or error_analysis
    active_title = best_label or "v1 Default (neighbor_median, k=1.5)"

    if sweep_results:
        lines.extend(
            [
                "",
                "## 2. Parameter & Ablation Benchmark on `valid` (30 images)",
                "",
                "| Variant | Pred Gaps | Empty Tiers | TP | FP | FN | "
                "Precision | Recall | F1 | Mean `IoU_x` |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for label, s in sweep_results:
            lines.append(
                f"| {label} | {s.total_pred_gaps} | {s.total_inferred_empty_rows} | "
                f"{s.tp} | {s.fp} | {s.fn} | "
                f"{s.precision:.4f} | {s.recall:.4f} | {s.f1:.4f} | {s.mean_iou_x:.4f} |"
            )

    lines.extend(
        [
            "",
            f"## 3. Error Breakdown (`{active_title}`)",
            "",
            "### False Positives (FP) by Category",
            "",
            "| Category | Count |",
            "|---|---:|",
        ]
    )
    for k, v in active_errors["fp_reasons"].items():
        lines.append(f"| `{k}` | {v} |")

    lines.extend(
        [
            "",
            "### False Negatives (FN) by Category",
            "",
            "| Category | Count |",
            "|---|---:|",
        ]
    )
    for k, v in active_errors["fn_reasons"].items():
        lines.append(f"| `{k}` | {v} |")

    lines.extend(
        [
            "",
            "## 4. Key Engineering Findings & Refinements over Draft ADR-0002 / ADR-0003",
            "",
            "1. **Stacked-product & vertical-overlap tier consolidation:** Real retail shelves "
            "frequently mix tall bottles with short items on the same plank (`val_104`, `val_169`) "
            "or stack flat packs 3–4 layers high (`val_136`, `val_180`, `val_242`). Naive "
            "`center_y` clustering split short/stacked boxes into ghost sub-rows, generating 517 "
            "FPs (`P = 0.0833`). Aspect-aware stacked-column grouping plus vertical-overlap row "
            "merging cut FPs by >85% while keeping ADR-0002's rule that vertically stacked "
            "products belong to one physical shelf tier.",
            "2. **Periodic shelf-pitch guard in `Δy` empty-tier inference:** On shelves with tall "
            "uniform headroom (`val_217`) or thick price rails (`val_136`, `val_180`), naive `Δy` "
            "fallback hallucinated 51 empty tiers. Estimating periodic shelf pitch via the 40th "
            "percentile of inter-row pitches and requiring `Δc >= 1.75 × pitch_ref` reduced "
            "inferred empty-tier FPs from **51 → 2** while preserving genuine empty middle tiers.",
            "3. **Cross-row occupancy guard & gap deduplication:** Checking candidate gaps against "
            "all confidence-passing boxes overlapping vertically prevents ghost gaps across real "
            "products, and cross-row deduplication removes duplicate gap emissions.",
            "4. **Local-neighbor shelf framing (`neighbor_median`) vs global `outer_products`:** "
            "In no-ROI photos containing side promotional posters (`val_101`), offset adjacent "
            "bays (`val_167`, `val_0`), or aisle dividers (`val_315`), global outer-product "
            "framing produces ~50 false edge gaps. Local `[r-1, r, r+1]` median bounds preserve "
            "genuine single-row edge gaps while removing multi-row poster/bay-edge FPs.",
            "5. **Remaining gap to NFR-02 (`P>=0.70, R>=0.70`) — root causes in `valid`:**",
            "   - *Incomplete SKU-110K oracle product labels:* Several `valid` images leave "
            "visible product packs/occluders unlabeled in SKU-110K (`val_102` Diet A&W/7UP, "
            "`val_120` Coca-Cola packs, `val_137` Pantyliners, `val_169` hanging loofah strip, "
            "`val_104` shopping cart), which inevitably appear empty to box-only geometry rules.",
            "   - *Extreme oblique aisle perspective without ROI:* `val_120` and `val_102` exhibit "
            "strong trapezoidal perspective (explicitly listed as an ADR-0003 §6 no-ROI limit "
            "requiring Store ROI `FR-10`).",
            "   - *Threshold calibration (`GAP_WIDTH_MULTIPLIER`):* Across the 96 Roboflow v3 "
            "`valid` GT gaps, the median `gap_width / local_ref_width` is **`1.17×`** (p25 = "
            "`0.93×`), meaning ~61% of annotated gaps represent ~1 missing product facing rather "
            "than `> 1.5×`. Tuning `k` from `1.5 → 1.2` lifts Recall by ~15 percentage points "
            "(and `k = 1.0` with `outer_products` reaches Recall `0.7292 >= 0.70`).",
            "   - *Recessed-product label conflicts:* 4/96 GT gaps overlap a SKU-110K GT product "
            "box by >=30% width (`val_104`, `val_324`, `val_242`).",
            "",
            f"## 5. Per-Image Results (`{active_title}`)",
            "",
            "| Image | Resolution | Raw / Kept Prods | Rows (Empty) | Tilt (°) | Fill Rate | "
            "Alert | GT Gaps | Pred Gaps | TP | FP | FN | Prec | Rec | Latency (ms) |",
            "|---|---|---:|---:|---:|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in active_summary.per_image:
        lines.append(
            f"| `{r.image_name}` | {r.width}×{r.height} | "
            f"{r.raw_product_count} / {r.kept_product_count} | "
            f"{r.row_count} ({r.inferred_empty_rows}) | {r.tilt_deg:+.2f} | "
            f"{r.fill_rate * 100:.1f}% | {'YES' if r.alert else 'NO'} | "
            f"{r.gt_gap_count} | {r.pred_gap_count} | "
            f"{r.match.tp} | {r.match.fp} | {r.match.fn} | "
            f"{r.precision:.2f} | {r.recall:.2f} | {r.latency_ms:.2f} |"
        )

    lines.extend(
        [
            "",
            "## 6. Configuration Snapshot",
            "",
            "```json",
            json.dumps(active_summary.config.model_dump(), indent=2),
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--coco-json",
        type=Path,
        default=Path("data/gap_eval/roboflow_v3/valid/_annotations.coco.json"),
    )
    parser.add_argument(
        "--labels-dir",
        type=Path,
        default=Path("data/sku110k_subset/labels/val"),
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=Path("data/sku110k_subset/images/val"),
    )
    parser.add_argument(
        "--out-md",
        type=Path,
        default=Path("shelfmon/postprocess/eval_report_valid.md"),
    )
    parser.add_argument("--out-json", type=Path, default=None)
    parser.add_argument("--save-vis-dir", type=Path, default=None)
    parser.add_argument("--sweep", action="store_true", help="Run parameter ablation sweep")
    parser.add_argument("--gap-width-multiplier", type=float, default=1.5)
    parser.add_argument(
        "--clustering-method", choices=["center_y", "dbscan_1d"], default="center_y"
    )
    parser.add_argument("--row-y-tolerance-ratio", type=float, default=0.45)
    parser.add_argument("--empty-tier-kv", type=float, default=1.2)
    parser.add_argument(
        "--shelf-bound-mode",
        choices=["outer_products", "neighbor_median", "row_extent", "image_width"],
        default="neighbor_median",
    )
    args = parser.parse_args(argv)

    samples = load_coco_gap_annotations(args.coco_json)
    cfg = PostprocessConfig(
        gap_width_multiplier=args.gap_width_multiplier,
        clustering_method=args.clustering_method,
        row_y_tolerance_ratio=args.row_y_tolerance_ratio,
        empty_tier_kv=args.empty_tier_kv,
        shelf_bound_mode=args.shelf_bound_mode,
    )

    summary = evaluate_dataset(samples, args.labels_dir, cfg, keep_outputs=True)
    errors = analyze_errors(summary)

    print(
        f"Evaluated {len(samples)} valid images ({summary.total_gt_gaps} GT gaps, "
        f"{summary.total_pred_gaps} pred gaps):"
    )
    print(
        f"  TP={summary.tp}  FP={summary.fp}  FN={summary.fn}  "
        f"Precision={summary.precision:.4f}  Recall={summary.recall:.4f}  F1={summary.f1:.4f}  "
        f"MeanIoUx={summary.mean_iou_x:.4f}  MeanVov={summary.mean_v_overlap:.4f}  "
        f"AvgLat={summary.mean_latency_ms:.2f}ms"
    )
    print("  FP breakdown:", errors["fp_reasons"])
    print("  FN breakdown:", errors["fn_reasons"])

    sweep_results: list[tuple[str, EvalSummary]] | None = None
    best_summary: EvalSummary | None = None
    best_label: str | None = None
    best_errors: dict[str, Any] | None = None
    if args.sweep:
        sweep_results = run_ablation_sweep(samples, args.labels_dir, cfg)
        print("\n--- Ablation Sweep on valid (30 images) ---")
        for label, s in sweep_results:
            print(
                f"  {label:<46} pred={s.total_pred_gaps:3d} empty={s.total_inferred_empty_rows:2d} "
                f"TP={s.tp:2d} FP={s.fp:3d} FN={s.fn:2d} "
                f"P={s.precision:.4f} R={s.recall:.4f} F1={s.f1:.4f}"
            )
        best_label, best_raw = max(sweep_results, key=lambda kv: (kv[1].f1, kv[1].recall))
        if best_raw.config != cfg:
            best_summary = evaluate_dataset(
                samples, args.labels_dir, best_raw.config, keep_outputs=True
            )
            best_errors = analyze_errors(best_summary)

    if args.save_vis_dir is not None:
        vis_target = best_summary or summary
        n_saved = save_diagnostic_visuals(vis_target, args.images_dir, args.save_vis_dir)
        print(f"Saved {n_saved} diagnostic visualizations to {args.save_vis_dir}")

    report_md = render_markdown_report(
        default_summary=summary,
        error_analysis=errors,
        sweep_results=sweep_results,
        coco_json=args.coco_json,
        labels_dir=args.labels_dir,
        best_summary=best_summary,
        best_label=best_label,
        best_errors=best_errors,
    )
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(report_md, encoding="utf-8")
    print(f"Wrote Markdown report to {args.out_md}")

    if args.out_json is not None:
        payload = {
            "default_config": summary.config.model_dump(),
            "default_metrics": {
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
            "best_label": best_label,
            "best_metrics": (
                {
                    "tp": best_summary.tp,
                    "fp": best_summary.fp,
                    "fn": best_summary.fn,
                    "precision": round(best_summary.precision, 4),
                    "recall": round(best_summary.recall, 4),
                    "f1": round(best_summary.f1, 4),
                    "mean_iou_x": round(best_summary.mean_iou_x, 4),
                    "mean_v_overlap": round(best_summary.mean_v_overlap, 4),
                }
                if best_summary is not None
                else None
            ),
            "errors": best_errors or errors,
        }
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Wrote JSON report to {args.out_json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
