"""Post-processing v2 Stage 1 orchestrator (ADR-0005)."""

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
from shelfmon.postprocess.types import (
    PostprocessConfig,
    PostprocessOutput,
    ShelfGeometry,
)
from shelfmon.schemas import BoundingBox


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


def run_postprocess(
    boxes: list[BoundingBox],
    image_width: float,
    image_height: float,
    *,
    config: PostprocessConfig | None = None,
    roi: StoreROI | None = None,
) -> PostprocessOutput:
    """Run Stage 1 post-processing on original-image product boxes (ADR-0005)."""
    cfg = config or PostprocessConfig()
    timings: dict[str, float] = {}

    t0 = time.perf_counter()
    geometry, active_boxes = _stage1(boxes, image_width, image_height, cfg, roi)
    stage1_gaps = [g for row in geometry.rows for g in row.gaps]
    stage1_ms = (time.perf_counter() - t0) * 1000.0
    timings["stage1_ms"] = stage1_ms
    timings["total_ms"] = stage1_ms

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
        gaps=stage1_gaps,
        fill_rate=overall_fill,
        alert=is_alert,
        alert_reason=reason,
        geometry=geometry,
        stage1_gaps=stage1_gaps,
        timings_ms=timings,
    )
