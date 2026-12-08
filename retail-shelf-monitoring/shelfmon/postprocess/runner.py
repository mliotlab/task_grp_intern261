"""Post-processing v2 orchestrator: Stage 1 (ADR-0005) -> Stage 2A -> Stage 2B (ADR-0006)."""

from __future__ import annotations

import time

import numpy as np

from shelfmon.alert import determine_alert_reason, should_alert
from shelfmon.postprocess.fill_rate import image_fill_rate, row_fill_rate
from shelfmon.postprocess.filtering import (
    clamp_boxes,
    filter_by_confidence,
    filter_geometric_outliers,
)
from shelfmon.postprocess.gaps import (
    anchor_gaps_to_tier_line,
    deduplicate_row_gaps,
    find_gaps,
    mask_gaps_covered_by_products,
)
from shelfmon.postprocess.roi import StoreROI
from shelfmon.postprocess.rows import estimate_shelf_rows
from shelfmon.postprocess.stage2_lowconf import select_low_conf_boxes, suppress_lowconf_gaps
from shelfmon.postprocess.stage2_verifier import (
    GapVerifier,
    gap_position_type,
    get_shared_verifier,
    judge_gaps,
)
from shelfmon.postprocess.types import (
    PostprocessConfig,
    PostprocessOutput,
    ShelfGeometry,
    Stage2BScore,
)
from shelfmon.schemas import BoundingBox, Gap


def _stage1(
    boxes: list[BoundingBox],
    image_width: float,
    image_height: float,
    cfg: PostprocessConfig,
    roi: StoreROI | None,
) -> tuple[ShelfGeometry, list[BoundingBox]]:
    """Stage 1: filter boxes, estimate tiers (or apply Store ROI) and propose gaps per tier."""
    s1 = cfg.stage1_filtering
    g1 = cfg.stage1_gaps

    conf_boxes = filter_by_confidence(boxes, s1.conf_threshold)
    if s1.clamp_to_image and image_width > 0 and image_height > 0:
        conf_boxes = clamp_boxes(conf_boxes, image_width, image_height)
    filtered = (
        filter_geometric_outliers(conf_boxes, s1) if s1.enable_outlier_filter else list(conf_boxes)
    )

    if roi is not None:
        geometry = roi.assign_boxes_to_rows(
            filtered, image_width=image_width, image_height=image_height
        )
        active_boxes = [b for region in geometry.regions for b in region.row.boxes]
        mask_pool = active_boxes
    else:
        geometry = estimate_shelf_rows(
            filtered, image_width=image_width, image_height=image_height, config=cfg
        )
        active_boxes = filtered
        mask_pool = conf_boxes

    shelf_median_width = (
        float(np.median([b.width for b in active_boxes]))
        if active_boxes and g1.single_box_use_shelf_median
        else None
    )
    is_rule = geometry.mode == "rule"
    for r_idx, region in enumerate(geometry.regions):
        row = region.row
        gaps = find_gaps(row, region.x1, region.x2, g1, shelf_median_width=shelf_median_width)
        if is_rule and region.has_baseline_line and row.boxes:
            gaps = anchor_gaps_to_tier_line(gaps, r_idx, geometry.regions, image_height, g1)
        if g1.enable_cross_row_mask and is_rule and row.boxes:
            gaps = mask_gaps_covered_by_products(gaps, mask_pool, g1)
        row.gaps = gaps
        row.fill_rate = row_fill_rate(row, region.x1, region.x2)

    if g1.deduplicate_gaps and is_rule:
        deduplicate_row_gaps(geometry.rows, g1)
    return geometry, active_boxes


def _retain_gaps(geometry: ShelfGeometry, kept: list[Gap]) -> None:
    keep_ids = {id(g) for g in kept}
    for row in geometry.rows:
        row.gaps = [g for g in row.gaps if id(g) in keep_ids]


def run_postprocess(
    boxes: list[BoundingBox],
    image_width: float,
    image_height: float,
    *,
    config: PostprocessConfig | None = None,
    roi: StoreROI | None = None,
    image: np.ndarray | None = None,
    verifier: GapVerifier | None = None,
) -> PostprocessOutput:
    """Run Stage 1 -> Stage 2A -> Stage 2B on original-image boxes.

    Args:
        boxes: Detections in original-image pixels, including low-confidence ones
            (``stage2a_lowconf.low_conf_min <= conf < stage1_filtering.conf_threshold``).
        image: Optional BGR ``uint8`` image. Stage 2B only runs when it is provided.
        verifier: Stage 2B verifier; defaults to a lazily created, cached SigLIP2 verifier.

    Stage 1 (pure bbox) uses boxes ``>= conf_threshold``. Stage 2A (pure bbox) suppresses gaps
    covered by low-confidence boxes. Stage 2B (zero-shot SigLIP2) is skipped silently when
    ``image is None``. Performs no file or network I/O besides the optional model load.
    """
    cfg = config or PostprocessConfig()
    timings: dict[str, float] = {}

    t0 = time.perf_counter()
    geometry, active_boxes = _stage1(boxes, image_width, image_height, cfg, roi)
    stage1_gaps = [g for row in geometry.rows for g in row.gaps]
    timings["stage1_ms"] = (time.perf_counter() - t0) * 1000.0

    # Stage 2A: low-confidence 2D suppressor
    t0 = time.perf_counter()
    stage2a_dropped: list[Gap] = []
    kept = list(stage1_gaps)
    if cfg.stage2a_lowconf.enabled and kept:
        low_boxes = select_low_conf_boxes(
            boxes,
            stage1_conf_threshold=cfg.stage1_filtering.conf_threshold,
            cfg=cfg.stage2a_lowconf,
        )
        kept, stage2a_dropped = suppress_lowconf_gaps(kept, low_boxes, cfg.stage2a_lowconf)
        _retain_gaps(geometry, kept)
    timings["stage2a_ms"] = (time.perf_counter() - t0) * 1000.0

    # Stage 2B: zero-shot SigLIP2 context judge (needs the image)
    t0 = time.perf_counter()
    stage2b_dropped: list[Gap] = []
    stage2b_scores: list[Stage2BScore] = []
    if cfg.stage2b_verifier.enabled and image is not None and kept:
        judge = verifier or get_shared_verifier(cfg.stage2b_verifier)
        region_by_row = {reg.row.index: reg for reg in geometry.regions}
        positions = [
            gap_position_type(g, region_by_row[g.row_index].x1, region_by_row[g.row_index].x2)
            for g in kept
        ]
        verdicts = judge.verify(image, kept, positions)
        last_t = getattr(judge, "last_timing", None)
        if isinstance(last_t, dict):
            timings["stage2b_crop_ms"] = float(last_t.get("crop_ms", 0.0))
            timings["stage2b_gpu_ms"] = float(last_t.get("gpu_ms", 0.0))
        stage2b_scores = judge_gaps(kept, verdicts, positions, cfg.stage2b_verifier)
        survivors = [s.gap for s in stage2b_scores if s.keep]
        stage2b_dropped = [s.gap for s in stage2b_scores if not s.keep]
        _retain_gaps(geometry, survivors)
        kept = survivors
    timings["stage2b_ms"] = (time.perf_counter() - t0) * 1000.0
    timings["total_ms"] = timings["stage1_ms"] + timings["stage2a_ms"] + timings["stage2b_ms"]

    rows = geometry.rows
    overall_fill = image_fill_rate(rows)
    threshold = cfg.fill_rate_and_alert.fill_rate_alert_threshold
    reason = determine_alert_reason(
        fill_rate=overall_fill, row_count=len(rows), threshold=threshold
    )
    is_alert = reason is not None or should_alert(overall_fill, threshold)

    return PostprocessOutput(
        boxes=active_boxes,
        rows=rows,
        gaps=[gap for row in rows for gap in row.gaps],
        fill_rate=overall_fill,
        alert=is_alert,
        alert_reason=reason,
        geometry=geometry,
        stage1_gaps=stage1_gaps,
        stage2a_dropped=stage2a_dropped,
        stage2b_dropped=stage2b_dropped,
        stage2b_scores=stage2b_scores,
        timings_ms=timings,
    )
