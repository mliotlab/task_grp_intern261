"""Stage 1 gap proposals: local-width spans, plank anchoring, masking, dedup (ADR-0005)."""

from __future__ import annotations

import numpy as np

from shelfmon.postprocess.types import PostprocessConfig, RowRegion, Stage1GapsConfig
from shelfmon.schemas import BoundingBox, Gap, ShelfRow


def merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Merge overlapping or touching 1D intervals ``(x1, x2)`` into sorted disjoint spans."""
    valid = [(x1, x2) for x1, x2 in intervals if x2 > x1]
    if not valid:
        return []
    valid.sort(key=lambda iv: (iv[0], iv[1]))
    merged: list[tuple[float, float]] = [valid[0]]
    for x1, x2 in valid[1:]:
        prev_x1, prev_x2 = merged[-1]
        if x1 <= prev_x2:
            merged[-1] = (prev_x1, max(prev_x2, x2))
        else:
            merged.append((x1, x2))
    return merged


def _select_neighbor_boxes(
    orig_boxes: list[BoundingBox],
    gx1: float,
    gx2: float,
    kind: str,
    neighbor_count: int,
) -> list[BoundingBox]:
    """Select up to ``neighbor_count`` (4–5) nearest original boxes for a candidate gap.

    Per ADR-0005 Stage 1:
    - Interior gaps select balanced neighbors across left and right sides.
    - Left/right edge gaps select the nearest boxes to that edge.
    """
    k = max(1, neighbor_count)
    if len(orig_boxes) <= k:
        return orig_boxes

    ordered = sorted(orig_boxes, key=lambda b: (b.center[0], b.x1))
    if kind == "left":
        return ordered[:k]
    if kind == "right":
        return ordered[-k:]

    # Interior span: balance left and right neighbors nearest to [gx1, gx2]
    gap_mid = 0.5 * (gx1 + gx2)
    left_side = sorted(
        [b for b in ordered if b.center[0] <= gap_mid],
        key=lambda b: (max(0.0, gx1 - b.x2), abs(gap_mid - b.center[0])),
    )
    right_side = sorted(
        [b for b in ordered if b.center[0] > gap_mid],
        key=lambda b: (max(0.0, b.x1 - gx2), abs(b.center[0] - gap_mid)),
    )

    half = k // 2
    chosen_left = left_side[:half]
    chosen_right = right_side[:half]
    rem_left = left_side[len(chosen_left) :]
    rem_right = right_side[len(chosen_right) :]

    # Fill remaining slots (odd k or one side shorter than half) by closest distance to gap
    remaining = sorted(
        rem_left + rem_right,
        key=lambda b: (
            max(0.0, gx1 - b.x2) if b.center[0] <= gap_mid else max(0.0, b.x1 - gx2),
            abs(b.center[0] - gap_mid),
        ),
    )
    needed = k - (len(chosen_left) + len(chosen_right))
    return chosen_left + chosen_right + remaining[:needed]


def _full_row_gap(row: ShelfRow, shelf_x1: float, shelf_x2: float) -> list[Gap]:
    if row.y2 <= row.y1:
        return []
    return [
        Gap(
            row_index=row.index,
            x1=float(shelf_x1),
            y1=float(row.y1),
            x2=float(shelf_x2),
            y2=float(row.y2),
        )
    ]


def find_gaps(
    row: ShelfRow,
    shelf_x1: float,
    shelf_x2: float,
    cfg: Stage1GapsConfig | None = None,
    *,
    shelf_median_width: float | None = None,
) -> list[Gap]:
    """Find candidate empty horizontal intervals in one shelf row (FR-03, ADR-0005 Stage 1).

    - Completely empty rows (``len(row.boxes) == 0``) emit one full-width ``Gap``.
    - Occupied rows merge overlapping clipped x-intervals and flag every free span strictly
      wider than ``g1.gap_width_multiplier * local_ref_width``, where ``local_ref_width`` is
      the median width of up to ``g1.neighbor_count`` nearest unmerged boxes around the span.
    - Vertical extent is the row's ``(y1, y2)``; ``anchor_gaps_to_tier_line`` refines it.
    """
    g1 = cfg or PostprocessConfig().stage1_gaps
    if shelf_x2 <= shelf_x1:
        return []
    if not row.boxes:
        return _full_row_gap(row, shelf_x1, shelf_x2)

    # Clip product x-intervals to effective row horizontal bounds and merge overlaps
    clipped: list[tuple[float, float]] = []
    in_bounds_boxes: list[BoundingBox] = []
    for box in row.boxes:
        cx1 = max(float(shelf_x1), box.x1)
        cx2 = min(float(shelf_x2), box.x2)
        if cx2 > cx1:
            clipped.append((cx1, cx2))
            in_bounds_boxes.append(box)

    merged = merge_intervals(clipped)
    if not merged:
        return _full_row_gap(row, shelf_x1, shelf_x2)

    # Candidate free spans within [shelf_x1, shelf_x2]
    candidates: list[tuple[float, float, str]] = []
    if merged[0][0] > shelf_x1:
        candidates.append((float(shelf_x1), merged[0][0], "left"))
    for i in range(len(merged) - 1):
        gx1, gx2 = merged[i][1], merged[i + 1][0]
        if gx2 > gx1:
            candidates.append((gx1, gx2, "interior"))
    if shelf_x2 > merged[-1][1]:
        candidates.append((merged[-1][1], float(shelf_x2), "right"))

    gaps: list[Gap] = []
    for gx1, gx2, kind in candidates:
        neighbors = _select_neighbor_boxes(
            in_bounds_boxes,
            gx1=gx1,
            gx2=gx2,
            kind=kind,
            neighbor_count=cfg.neighbor_count,
        )
        if len(in_bounds_boxes) == 1 and shelf_median_width is not None and shelf_median_width > 0:
            local_ref_width = 0.5 * (in_bounds_boxes[0].width + shelf_median_width)
        else:
            local_ref_width = float(np.median([b.width for b in neighbors]))

        if (gx2 - gx1) > g1.gap_width_multiplier * local_ref_width and row.y2 > row.y1:
            gaps.append(
                Gap(row_index=row.index, x1=gx1, y1=float(row.y1), x2=gx2, y2=float(row.y2))
            )

    return gaps


def v_overlap_ratio(a_y1: float, a_y2: float, b_y1: float, b_y2: float) -> float:
    """Vertical overlap divided by the shorter of the two heights."""
    min_h = min(a_y2 - a_y1, b_y2 - b_y1)
    if min_h <= 0.0:
        return 0.0
    return max(0.0, min(a_y2, b_y2) - max(a_y1, b_y1)) / min_h


def h_iou_1d(a: Gap, b: Gap) -> float:
    """1D IoU of the x-extents of two gaps."""
    inter = max(0.0, min(a.x2, b.x2) - max(a.x1, b.x1))
    if inter <= 0.0:
        return 0.0
    union = a.width + b.width - inter
    return inter / union if union > 0.0 else 0.0


def anchor_gaps_to_tier_line(
    raw_gaps: list[Gap],
    region_idx: int,
    regions: list[RowRegion],
    image_height: float,
    cfg: Stage1GapsConfig,
) -> list[Gap]:
    """Anchor candidate gap ``(y1, y2)`` onto the tier's sloped baseline ``L_k(x_mid)``."""
    region = regions[region_idx]
    prev_region = regions[region_idx - 1] if region_idx > 0 else None
    spans = region.stack_unit_spans
    hk = region.row_height if region.row_height > 0.0 else max(region.y2 - region.y1, 1.0)
    h_cap = float(image_height) if image_height > 0 else None

    anchored: list[Gap] = []
    for g in raw_gaps:
        gx_mid = 0.5 * (g.x1 + g.x2)
        gy2 = region.baseline_y_at(gx_mid)
        if h_cap is not None:
            gy2 = max(0.0, min(gy2, h_cap))

        if spans:
            nbrs = sorted(spans, key=lambda sp: min(abs(sp[1] - g.x1), abs(sp[0] - g.x2)))[
                : cfg.neighbor_count
            ]
            loc_h = max(float(np.median([sp[2] for sp in nbrs])), cfg.sloped_min_local_h_ratio * hk)
        else:
            loc_h = hk

        top_lim = 0.0
        if prev_region is not None:
            top_lim = max(0.0, prev_region.baseline_y_at(gx_mid))
        gy1 = max(top_lim, gy2 - loc_h)
        if (gy2 - gy1) < cfg.sloped_fallback_h_ratio * loc_h:
            gy1 = max(0.0, gy2 - loc_h)
        if h_cap is not None:
            gy1 = max(0.0, min(gy1, h_cap))
        if gy2 > gy1:
            anchored.append(Gap(row_index=g.row_index, x1=g.x1, y1=gy1, x2=g.x2, y2=gy2))
    return anchored


def mask_gaps_covered_by_products(
    gaps: list[Gap],
    boxes: list[BoundingBox],
    cfg: Stage1GapsConfig,
) -> list[Gap]:
    """Drop candidate gaps whose x-extent is mostly covered by detected products."""
    if not gaps or not boxes:
        return gaps

    clean: list[Gap] = []
    for gap in gaps:
        gh = max(gap.height, 1e-6)
        occ_spans: list[tuple[float, float]] = []
        for b in boxes:
            if b.x2 <= gap.x1 or b.x1 >= gap.x2:
                continue
            inter_y = min(b.y2, gap.y2) - max(b.y1, gap.y1)
            if inter_y <= 0.0:
                continue
            if (inter_y / max(b.height, 1e-6)) >= cfg.sloped_mask_box_v_overlap and (
                inter_y / gh
            ) >= cfg.sloped_mask_gap_v_overlap:
                occ_spans.append((max(gap.x1, b.x1), min(gap.x2, b.x2)))
        covered = sum(x2 - x1 for x1, x2 in merge_intervals(occ_spans))
        if (covered / gap.width) < cfg.max_gap_product_coverage:
            clean.append(gap)
    return clean


def deduplicate_row_gaps(rows: list[ShelfRow], cfg: Stage1GapsConfig) -> None:
    """Remove duplicate gaps emitted across vertically overlapping tiers (keeps the larger)."""
    indexed: list[tuple[int, Gap]] = [
        (row_idx, gap) for row_idx, row in enumerate(rows) for gap in row.gaps
    ]
    if len(indexed) < 2:
        return

    indexed.sort(key=lambda item: -(item[1].width * item[1].height))
    kept_by_row: dict[int, list[Gap]] = {i: [] for i in range(len(rows))}
    kept_all: list[Gap] = []

    for row_idx, gap in indexed:
        is_dup = any(
            v_overlap_ratio(gap.y1, gap.y2, other.y1, other.y2) >= cfg.dedup_v_overlap
            and h_iou_1d(gap, other) >= cfg.dedup_iou_x
            for other in kept_all
        )
        if not is_dup:
            kept_all.append(gap)
            kept_by_row[row_idx].append(gap)

    for row_idx, row in enumerate(rows):
        row.gaps = sorted(kept_by_row[row_idx], key=lambda g: (g.x1, g.x2))
