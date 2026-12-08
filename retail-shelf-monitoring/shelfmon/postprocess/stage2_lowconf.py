"""Stage 2A: low-confidence 2D suppressor (ADR-0006). Pure bbox geometry, no ML imports.

A Stage 1 gap is suppressed when low-confidence detections (``low_conf_min <= conf <
stage1 conf_threshold``) cover at least ``max_union_area_cov`` of its area. A low-confidence box
only counts when it passes the sloped vertical gate (same-tier overlap), and the *union* area
of the gated intersections is computed exactly, so many thin vertical slivers cannot add up to
a large fake coverage.
"""

from __future__ import annotations

import itertools

from shelfmon.postprocess.types import Stage2ALowConfConfig
from shelfmon.schemas import BoundingBox, Gap


def select_low_conf_boxes(
    boxes: list[BoundingBox],
    *,
    stage1_conf_threshold: float,
    cfg: Stage2ALowConfConfig,
) -> list[BoundingBox]:
    """Boxes with ``low_conf_min <= confidence < stage1_conf_threshold``."""
    return [b for b in boxes if cfg.low_conf_min <= float(b.confidence) < stage1_conf_threshold]


def _merged_length(spans: list[tuple[float, float]]) -> float:
    ordered = sorted((float(a), float(b)) for a, b in spans if b > a)
    if not ordered:
        return 0.0
    total = 0.0
    cur_a, cur_b = ordered[0]
    for a, b in ordered[1:]:
        if a <= cur_b:
            cur_b = max(cur_b, b)
        else:
            total += cur_b - cur_a
            cur_a, cur_b = a, b
    return total + cur_b - cur_a


def rect_union_area(rects: list[tuple[float, float, float, float]]) -> float:
    """Exact union area of axis-aligned ``(x1, y1, x2, y2)`` rectangles via x-strip compression."""
    if not rects:
        return 0.0
    xs = sorted({r[0] for r in rects} | {r[2] for r in rects})
    total = 0.0
    for xa, xb in itertools.pairwise(xs):
        if xb <= xa:
            continue
        mid = 0.5 * (xa + xb)
        ys = [(r[1], r[3]) for r in rects if r[0] <= mid <= r[2]]
        total += (xb - xa) * _merged_length(ys)
    return total


def lowconf_union_coverage(
    gap: Gap,
    low_boxes: list[BoundingBox],
    cfg: Stage2ALowConfConfig,
) -> tuple[float, int]:
    """Return ``(union_area_coverage, n_gated_boxes)`` of ``gap`` by sloped-gate low-conf boxes."""
    rects: list[tuple[float, float, float, float]] = []
    for box in low_boxes:
        inter_x = max(0.0, min(gap.x2, box.x2) - max(gap.x1, box.x1))
        inter_y = max(0.0, min(gap.y2, box.y2) - max(gap.y1, box.y1))
        if inter_x <= 0.0 or inter_y <= 0.0:
            continue
        if (inter_y / max(box.height, 1e-6)) < cfg.gate_box_v_overlap:
            continue
        if (inter_y / max(gap.height, 1e-6)) < cfg.gate_gap_v_overlap:
            continue
        rects.append(
            (
                max(gap.x1, box.x1),
                max(gap.y1, box.y1),
                min(gap.x2, box.x2),
                min(gap.y2, box.y2),
            )
        )
    area = max(gap.width * gap.height, 1e-6)
    return float(rect_union_area(rects) / area), len(rects)


def suppress_lowconf_gaps(
    gaps: list[Gap],
    low_boxes: list[BoundingBox],
    cfg: Stage2ALowConfConfig,
) -> tuple[list[Gap], list[Gap]]:
    """Split ``gaps`` into ``(kept, dropped)`` by 2D low-confidence union-area coverage."""
    kept: list[Gap] = []
    dropped: list[Gap] = []
    for gap in gaps:
        coverage, _ = lowconf_union_coverage(gap, low_boxes, cfg)
        (dropped if coverage >= cfg.max_union_area_cov else kept).append(gap)
    return kept, dropped
