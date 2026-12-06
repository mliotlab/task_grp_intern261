"""Unit tests for Post-Processing v2 (ADR-0005 Stage 1, ADR-0006 Stage 2, ROI, eval)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml
from pydantic import ValidationError

from shelfmon.alert import determine_alert_reason, should_alert
from shelfmon.config import Settings
from shelfmon.inference.detector import FakeDetector
from shelfmon.pipeline import analyze_image
from shelfmon.postprocess import (
    GapVerdict,
    PostprocessConfig,
    StoreROI,
    clamp_boxes,
    draw_annotations,
    estimate_shelf_rows,
    filter_by_confidence,
    filter_geometric_outliers,
    find_gaps,
    group_into_rows,
    image_fill_rate,
    merge_intervals,
    rescale_boxes,
    row_fill_rate,
    run_postprocess,
    suppress_lowconf_gaps,
)
from shelfmon.postprocess.evaluate_gaps import (
    RectBox,
    analyze_errors,
    assert_not_test_split,
    compute_config_hash,
    evaluate_dataset,
    horizontal_iou_1d,
    load_coco_gap_annotations,
    load_yolo_product_boxes,
    match_gaps_row_aligned,
    render_markdown_report,
    save_diagnostic_visuals,
    vertical_overlap_ratio,
)
from shelfmon.postprocess.evaluate_gaps import (
    main as eval_main,
)
from shelfmon.postprocess.stage2_lowconf import lowconf_union_coverage, select_low_conf_boxes
from shelfmon.postprocess.stage2_verifier import (
    gap_position_type,
    judge_gaps,
    make_gap_crop,
    margin_scores,
    visual_context_box,
)
from shelfmon.schemas import AnalysisResult, BoundingBox, Gap, ShelfRow


def _make_row_boxes(
    y1: float,
    y2: float,
    xs: list[tuple[float, float]],
    conf: float = 0.9,
) -> list[BoundingBox]:
    return [BoundingBox(x1=a, y1=y1, x2=b, y2=y2, confidence=conf) for a, b in xs]


# ---------------------------------------------------------------------------
# Baseline FR-03 / FR-04 tests (originally scaffolded in test_postprocess.py)
# ---------------------------------------------------------------------------


def test_groups_boxes_into_two_rows(two_row_shelf: list[BoundingBox]) -> None:
    rows = group_into_rows(two_row_shelf)
    assert [len(r.boxes) for r in rows] == [7, 10]
    assert rows[0].y1 < rows[1].y1
    assert [r.index for r in rows] == [0, 1]
    for row in rows:
        xs = [b.x1 for b in row.boxes]
        assert xs == sorted(xs)


def test_empty_input_gives_no_rows() -> None:
    assert group_into_rows([]) == []


def test_finds_the_single_gap(two_row_shelf: list[BoundingBox]) -> None:
    rows = group_into_rows(two_row_shelf)
    g_cfg = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 1.5}).stage1_gaps
    gaps = find_gaps(rows[0], shelf_x1=0, shelf_x2=1000, cfg=g_cfg)
    assert len(gaps) == 1
    assert (gaps[0].x1, gaps[0].x2) == (400, 700)
    assert gaps[0].row_index == 0
    assert find_gaps(rows[1], 0, 1000, g_cfg) == []


def test_fill_rates(two_row_shelf: list[BoundingBox]) -> None:
    rows = group_into_rows(two_row_shelf)
    assert row_fill_rate(rows[0], 0, 1000) == pytest.approx(0.7)
    assert row_fill_rate(rows[1], 0, 1000) == pytest.approx(1.0)
    assert 0.7 <= image_fill_rate(rows) <= 1.0


def test_overlapping_boxes_are_not_double_counted() -> None:
    boxes = [
        BoundingBox(x1=0, y1=0, x2=60, y2=10),
        BoundingBox(x1=40, y1=0, x2=100, y2=10),
    ]
    (row,) = group_into_rows(boxes)
    assert row_fill_rate(row, 0, 200) == pytest.approx(0.5)


def test_no_rows_means_zero_fill_rate() -> None:
    assert image_fill_rate([]) == 0.0


# ---------------------------------------------------------------------------
# Pre-clustering filtering & coordinate contract (ADR-0003 §1, DESIGN.md §3)
# ---------------------------------------------------------------------------


def test_rescale_boxes_restores_original_coordinates() -> None:
    boxes = [BoundingBox(x1=50, y1=100, x2=150, y2=200, confidence=0.85)]
    scaled = rescale_boxes(boxes, from_size=(500, 1000), to_size=(1000, 2000))
    assert len(scaled) == 1
    assert (scaled[0].x1, scaled[0].y1, scaled[0].x2, scaled[0].y2) == (100.0, 200.0, 300.0, 400.0)
    assert scaled[0].confidence == pytest.approx(0.85)


def test_rescale_boxes_rejects_non_positive_dims() -> None:
    with pytest.raises(ValueError, match="positive"):
        rescale_boxes([], from_size=(0, 100), to_size=(100, 100))


def test_clamp_boxes_drops_off_canvas_boxes() -> None:
    boxes = [
        BoundingBox(x1=-20, y1=-10, x2=50, y2=80),
        BoundingBox(x1=120, y1=10, x2=150, y2=80),
    ]
    clamped = clamp_boxes(boxes, image_width=100, image_height=100)
    assert len(clamped) == 1
    assert (clamped[0].x1, clamped[0].y1, clamped[0].x2, clamped[0].y2) == (0.0, 0.0, 50.0, 80.0)
    assert clamp_boxes(boxes, image_width=0, image_height=100) == []


def test_filter_geometric_outliers_removes_price_tags_and_giant_boxes() -> None:
    normal = _make_row_boxes(
        100,
        200,
        [(i * 100, (i + 1) * 100) for i in range(8)],
    )
    price_tag = BoundingBox(x1=50, y1=205, x2=65, y2=215)  # h=10 (0.1x), area=150 (0.015x)
    giant_box = BoundingBox(x1=0, y1=0, x2=200, y2=950)  # h=950 (9.5x)
    f_cfg = PostprocessConfig(
        stage1_filtering={"min_height_ratio": 0.12, "max_height_ratio": 8.0, "min_area_ratio": 0.02}
    ).stage1_filtering
    kept = filter_geometric_outliers([*normal, price_tag, giant_box], f_cfg)
    assert len(kept) == 8
    assert price_tag not in kept
    assert giant_box not in kept


def test_sparse_rows_with_one_or_two_boxes_are_preserved() -> None:
    """ADR-0003 §1: never drop sparse rows (1-2 products) via a min_boxes_per_row cutoff."""
    row0 = _make_row_boxes(100, 200, [(100, 200)])
    row1 = _make_row_boxes(260, 360, [(100, 200), (800, 900)])
    row2 = _make_row_boxes(420, 520, [(i * 100, (i + 1) * 100) for i in range(10)])
    rows = group_into_rows(row0 + row1 + row2)
    assert [len(r.boxes) for r in rows] == [1, 2, 10]


# ---------------------------------------------------------------------------
# Tilt estimation, deskewing, stacked tiers & empty tiers (ADR-0003 §2-§4)
# ---------------------------------------------------------------------------


def test_tilted_shelf_deskewing_recovers_rows_and_angle() -> None:
    """A 6-degree tilted 2-row shelf should be deskewed cleanly without fragmenting rows."""
    angle_deg = 6.0
    slope = math.tan(math.radians(angle_deg))
    boxes: list[BoundingBox] = []
    for base_y in (200.0, 320.0):
        for i in range(10):
            cx = 100.0 + i * 100.0
            cy = base_y + slope * (cx - 550.0)
            boxes.append(BoundingBox(x1=cx - 45, y1=cy - 45, x2=cx + 45, y2=cy + 45))

    geom = estimate_shelf_rows(boxes, image_width=1200, image_height=800)
    assert abs(geom.tilt_deg - angle_deg) < 0.5
    assert len(geom.regions) == 2
    assert [len(r.row.boxes) for r in geom.regions] == [10, 10]
    assert geom.shelf_polygon is not None
    assert len(geom.shelf_polygon) == 4


def test_small_tilt_within_deadband_is_treated_as_zero() -> None:
    angle_deg = 0.8
    slope = math.tan(math.radians(angle_deg))
    boxes = [
        BoundingBox(
            x1=100 + i * 100,
            y1=200 + slope * (i * 100) - 40,
            x2=190 + i * 100,
            y2=200 + slope * (i * 100) + 40,
        )
        for i in range(8)
    ]
    geom = estimate_shelf_rows(boxes, image_width=1000, image_height=500)
    assert geom.tilt_deg == 0.0


def test_clipped_shelf_bounds_are_strictly_clamped_to_canvas() -> None:
    """ADR-0003 §3: never extrapolate shelf/row bounds outside [0, W] x [0, H]."""
    angle_deg = 8.0
    slope = math.tan(math.radians(angle_deg))
    boxes = []
    for base_y in (80.0, 720.0):
        for i in range(10):
            cx = 50.0 + i * 100.0
            cy = max(40.0, min(760.0, base_y + slope * (cx - 500.0)))
            boxes.append(
                BoundingBox(
                    x1=max(0.0, cx - 48),
                    y1=cy - 35,
                    x2=min(1000.0, cx + 48),
                    y2=cy + 35,
                )
            )

    geom = estimate_shelf_rows(boxes, image_width=1000, image_height=800)
    for reg in geom.regions:
        assert 0.0 <= reg.x1 <= reg.x2 <= 1000.0
        assert 0.0 <= reg.y1 <= reg.y2 <= 800.0


def test_short_box_on_same_shelf_does_not_create_ghost_row() -> None:
    """A shorter item sitting on the same shelf plank as tall bottles stays in the same row."""
    tall = _make_row_boxes(100, 300, [(i * 100, (i + 1) * 100) for i in range(8) if i != 3])
    short = [BoundingBox(x1=300, y1=220, x2=400, y2=300, confidence=0.9)]
    out = run_postprocess(tall + short, image_width=800, image_height=400)
    assert len(out.rows) == 1
    assert out.gaps == []
    assert out.fill_rate == pytest.approx(1.0)


def test_double_stacked_flat_packs_consolidate_into_one_tier() -> None:
    """Flat toothpaste-style packs stacked 3-high on one shelf tier produce 1 row, not 3."""
    boxes: list[BoundingBox] = []
    # Tier 0: 3 stacked layers of flat boxes (w=180, h=50) touching vertically at y=100..250
    for layer in range(3):
        y1 = 100.0 + layer * 50.0
        for col in range(5):
            if col == 2:
                continue  # 180px interior gap across whole stack
            boxes.append(BoundingBox(x1=col * 180, y1=y1, x2=(col + 1) * 180, y2=y1 + 50))
    # Tier 1: separated by 90px shelf bar at y=340..490 (completely full)
    for layer in range(3):
        y1 = 340.0 + layer * 50.0
        for col in range(5):
            boxes.append(BoundingBox(x1=col * 180, y1=y1, x2=(col + 1) * 180, y2=y1 + 50))

    cfg = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 0.9})
    out = run_postprocess(boxes, image_width=900, image_height=600, config=cfg)
    assert len(out.rows) == 2
    assert len(out.gaps) == 1
    assert (out.gaps[0].x1, out.gaps[0].x2) == pytest.approx((360.0, 540.0))


def test_uniform_tall_headroom_does_not_hallucinate_empty_tiers() -> None:
    """Shelves with tall headroom above every short-item row must not trigger empty tiers."""
    boxes: list[BoundingBox] = []
    for tier in range(5):
        y1 = 50.0 + tier * 240.0  # h=60, headroom=180 -> identical pitch=240 on every tier
        boxes.extend(_make_row_boxes(y1, y1 + 60.0, [(i * 100, (i + 1) * 100) for i in range(8)]))

    cfg = PostprocessConfig(stage1_rows={"empty_tiers": {"infer_empty_tiers": True}})
    out = run_postprocess(boxes, image_width=800, image_height=1300, config=cfg)
    assert len(out.rows) == 5
    assert out.gaps == []
    assert out.fill_rate == pytest.approx(1.0)


def test_empty_middle_tier_inference_and_sequential_indexing() -> None:
    """ADR-0003 §4 & ADR-0002 §2: sandwiched empty middle tier gets full-row gap & fill_rate=0."""
    # 4-tier shelf: tier 0 occupied (100..200), tier 1 EMPTY, tier 2 (380..480), tier 3 (520..620)
    row0 = _make_row_boxes(100, 200, [(100 + i * 80, 180 + i * 80) for i in range(8)])
    row2 = _make_row_boxes(380, 480, [(100 + i * 80, 180 + i * 80) for i in range(8)])
    row3 = _make_row_boxes(520, 620, [(100 + i * 80, 180 + i * 80) for i in range(8)])

    cfg = PostprocessConfig(stage1_rows={"empty_tiers": {"infer_empty_tiers": True}})
    out = run_postprocess(row0 + row2 + row3, image_width=900, image_height=700, config=cfg)
    assert len(out.rows) == 4
    assert [r.index for r in out.rows] == [0, 1, 2, 3]
    empty_row = out.rows[1]
    assert empty_row.boxes == []
    assert empty_row.fill_rate == 0.0
    assert len(empty_row.gaps) == 1
    assert empty_row.gaps[0].row_index == 1
    assert (empty_row.gaps[0].x1, empty_row.gaps[0].x2) == (100.0, 740.0)
    assert out.fill_rate == pytest.approx(0.75)
    assert out.alert is True
    assert out.alert_reason == "low_fill"


def test_neighbor_median_resists_multi_row_poster_while_catching_single_row_edge_gap() -> None:
    """Neighbor-median shelf framing avoids poster edge FPs while keeping real edge gaps."""
    # Row 0: [0, 1000] (top full)
    # Row 1: [0, 700]  (rows 1-4 all end at 700 due to a right-side poster panel!)
    # Row 2: [0, 400]  (genuine missing right edge [400, 700] compared to neighbors 1 & 3!)
    # Row 3: [0, 700]
    row0 = _make_row_boxes(50, 150, [(i * 100, (i + 1) * 100) for i in range(10)])
    row1 = _make_row_boxes(200, 300, [(i * 100, (i + 1) * 100) for i in range(7)])
    row2 = _make_row_boxes(350, 450, [(i * 100, (i + 1) * 100) for i in range(4)])
    row3 = _make_row_boxes(500, 600, [(i * 100, (i + 1) * 100) for i in range(7)])

    cfg = PostprocessConfig(
        stage1_rows={"framing": {"shelf_bound_mode": "neighbor_median"}},
        stage1_gaps={"gap_width_multiplier": 1.5},
    )
    out = run_postprocess(row0 + row1 + row2 + row3, image_width=1000, image_height=650, config=cfg)
    assert len(out.rows) == 4
    # Row 3 (surrounded by [0,700] rows) has NO false poster gap [700,1000]
    assert out.rows[3].gaps == []
    # Row 2 (missing [400,700] vs neighbor rows ending at 700) DOES flag [400, 700]!
    assert len(out.rows[2].gaps) == 1
    assert (out.rows[2].gaps[0].x1, out.rows[2].gaps[0].x2) == pytest.approx((400.0, 700.0))


# ---------------------------------------------------------------------------
# Gap detection rules: local neighbor median, boundaries, edges, overlaps (ADR-0002)
# ---------------------------------------------------------------------------


def test_merge_intervals_handles_overlaps_touching_and_unsorted() -> None:
    merged = merge_intervals([(50, 100), (10, 30), (30, 55), (120, 150), (130, 140)])
    assert merged == [(10, 100), (120, 150)]


def test_gap_threshold_boundary_is_strictly_greater() -> None:
    """gap_width == k * local_ref_width must NOT trigger; +0.1px MUST trigger."""
    exact_row = ShelfRow(
        index=0,
        y1=0,
        y2=100,
        boxes=_make_row_boxes(0, 100, [(0, 100), (250, 350)]),
    )
    g_cfg = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 1.5}).stage1_gaps
    assert find_gaps(exact_row, 0, 350, g_cfg) == []

    over_row = ShelfRow(
        index=0,
        y1=0,
        y2=100,
        boxes=_make_row_boxes(0, 100, [(0, 100), (250.1, 350.1)]),
    )
    gaps = find_gaps(over_row, 0, 350.1, g_cfg)
    assert len(gaps) == 1
    assert (gaps[0].x1, gaps[0].x2) == pytest.approx((100.0, 250.1))


def test_local_neighbor_median_adapts_to_mixed_product_widths() -> None:
    """ADR-0002 §1.3: narrow products on left vs wide products on right use local median widths."""
    boxes = _make_row_boxes(
        0,
        100,
        [
            (0, 40),
            (40, 80),
            (155, 195),  # 75px gap (> 1.5 * 40 = 60 -> GAP!)
            (195, 235),
            (235, 355),  # w=120
            (355, 475),  # w=120
            (625, 745),  # 150px gap (<= 1.5 * 120 = 180 -> NOT a gap!)
            (745, 865),  # w=120
        ],
    )
    row = ShelfRow(index=0, y1=0, y2=100, boxes=boxes)
    g_cfg = PostprocessConfig(
        stage1_gaps={"gap_width_multiplier": 1.5, "neighbor_count": 4}
    ).stage1_gaps
    gaps = find_gaps(row, 0, 865, g_cfg)
    assert len(gaps) == 1
    assert (gaps[0].x1, gaps[0].x2) == (80.0, 155.0)


def test_edge_gaps_detected_on_left_and_right_margins() -> None:
    boxes = _make_row_boxes(50, 150, [(200, 260), (260, 320), (320, 380)])
    row = ShelfRow(index=0, y1=50, y2=150, boxes=boxes)
    g_cfg = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 1.5}).stage1_gaps
    gaps = find_gaps(row, shelf_x1=0.0, shelf_x2=600.0, cfg=g_cfg)
    assert [(g.x1, g.x2) for g in gaps] == [(0.0, 200.0), (380.0, 600.0)]


def test_single_box_row_uses_shelf_median_fallback() -> None:
    row = ShelfRow(index=0, y1=0, y2=100, boxes=[BoundingBox(x1=0, y1=0, x2=40, y2=100)])
    g_cfg = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 1.5}).stage1_gaps
    assert len(find_gaps(row, 0, 120, g_cfg)) == 1
    assert find_gaps(row, 0, 120, g_cfg, shelf_median_width=100.0) == []


def test_overlapping_boxes_do_not_inflate_local_ref_width() -> None:
    """ADR-0002 §1.3: ref width uses ORIGINAL unmerged boxes, not merged intervals."""
    boxes = _make_row_boxes(
        0,
        100,
        [(0, 60), (40, 100), (80, 140), (300, 360), (340, 400)],
    )
    row = ShelfRow(index=0, y1=0, y2=100, boxes=boxes)
    # Free span [140, 300] = 160px; original box width = 60 -> thresh = 90
    g_cfg = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 1.5}).stage1_gaps
    gaps = find_gaps(row, 0, 400, g_cfg)
    assert len(gaps) == 1
    assert (gaps[0].x1, gaps[0].x2) == (140.0, 300.0)


def test_no_detection_policy_sets_alert_and_reason() -> None:
    out = run_postprocess([], image_width=1000, image_height=800)
    assert out.rows == []
    assert out.gaps == []
    assert out.fill_rate == 0.0
    assert out.alert is True
    assert out.alert_reason == "no_detection"
    assert determine_alert_reason(0.0, row_count=0, threshold=0.8) == "no_detection"
    assert determine_alert_reason(0.8, row_count=2, threshold=0.8) is None
    assert should_alert(0.79, 0.80) is True


# ---------------------------------------------------------------------------
# Store ROI mode (ADR-0003 §5, FR-10 readiness)
# ---------------------------------------------------------------------------


def test_store_roi_axis_aligned_assigns_tiers_and_empty_rows() -> None:
    roi = StoreROI(shelf_bbox=(100, 100, 900, 700), row_lines=[300.0, 500.0])
    # Tier 0 empty, tier 1 half-full (+ clutter outside ROI), tier 2 full
    clutter = BoundingBox(x1=10, y1=350, x2=50, y2=450)
    tier1 = _make_row_boxes(320, 480, [(100 + i * 100, 200 + i * 100) for i in range(4)])
    tier2 = _make_row_boxes(520, 680, [(100 + i * 100, 200 + i * 100) for i in range(8)])

    out = run_postprocess([clutter, *tier1, *tier2], image_width=1000, image_height=800, roi=roi)
    assert out.geometry.mode == "roi"
    assert len(out.rows) == 3
    assert [r.index for r in out.rows] == [0, 1, 2]
    assert clutter not in out.boxes
    assert out.rows[0].fill_rate == 0.0
    assert len(out.rows[0].gaps) == 1
    assert (out.rows[0].gaps[0].x1, out.rows[0].gaps[0].x2) == (100.0, 900.0)
    assert out.rows[1].fill_rate == pytest.approx(0.5)
    assert len(out.rows[1].gaps) == 1
    assert (out.rows[1].gaps[0].x1, out.rows[1].gaps[0].x2) == (500.0, 900.0)
    assert out.rows[2].fill_rate == pytest.approx(1.0)
    assert out.rows[2].gaps == []
    assert out.fill_rate == pytest.approx(0.5)
    assert out.alert is True
    assert out.alert_reason == "low_fill"


def test_store_roi_polygon_and_slanted_row_line() -> None:
    roi = StoreROI(
        shelf_bbox=((100, 100), (900, 120), (880, 520), (80, 500)),
        row_lines=[((90, 300), (890, 320))],
    )
    boxes = _make_row_boxes(150, 260, [(200, 300), (300, 400)])
    out = run_postprocess(boxes, image_width=1000, image_height=600, roi=roi)
    assert len(out.rows) == 2
    assert len(out.rows[0].boxes) == 2
    assert len(out.rows[1].boxes) == 0


def test_store_roi_rejects_unordered_row_lines() -> None:
    with pytest.raises(ValidationError):
        StoreROI(shelf_bbox=(0, 0, 500, 500), row_lines=[300.0, 200.0])


# ---------------------------------------------------------------------------
# Visualization & Pipeline API contract (FR-01, FR-02, DESIGN.md §5)
# ---------------------------------------------------------------------------


def test_draw_annotations_returns_modified_copy_without_mutating_input() -> None:
    img = np.full((300, 600, 3), 128, dtype=np.uint8)
    original_snapshot = img.copy()
    boxes = _make_row_boxes(100, 200, [(50, 150), (400, 500)])
    gaps = [Gap(row_index=0, x1=150, y1=100, x2=400, y2=200)]
    rows = [ShelfRow(index=0, y1=100, y2=200, boxes=boxes, gaps=gaps, fill_rate=0.45)]

    annotated = draw_annotations(
        img,
        boxes,
        gaps,
        fill_rate=0.45,
        rows=rows,
        shelf_polygon=[(50, 100), (500, 100), (500, 200), (50, 200)],
        alert=True,
    )
    assert annotated.shape == img.shape
    assert np.array_equal(img, original_snapshot)
    assert not np.array_equal(annotated, img)


def test_pipeline_analyze_image_rescales_boxes_and_matches_api_schema() -> None:
    """DESIGN.md §3 & §5: resized inference boxes map back to original pixels & API JSON."""
    orig_img = np.zeros((1000, 2000, 3), dtype=np.uint8)
    resized_boxes = [
        BoundingBox(x1=0, y1=100, x2=100, y2=200, confidence=0.91),
        BoundingBox(x1=100, y1=100, x2=200, y2=200, confidence=0.89),
        BoundingBox(x1=400, y1=100, x2=500, y2=200, confidence=0.88),
        BoundingBox(x1=500, y1=100, x2=600, y2=200, confidence=0.92),
    ]
    detector = FakeDetector(boxes=resized_boxes, version="test-v1")
    settings = Settings(
        _env_file=None,
        max_image_side=1000,
        gap_width_multiplier=1.5,
        fill_rate_alert_threshold=0.8,
    )

    result = analyze_image(orig_img, store_id="S001", detector=detector, settings=settings)
    assert isinstance(result, AnalysisResult)
    payload = result.model_dump()
    assert set(payload.keys()) == {
        "analysis_id",
        "store_id",
        "created_at",
        "model_version",
        "product_count",
        "boxes",
        "rows",
        "gaps",
        "fill_rate",
        "alert",
        "timings_ms",
    }
    assert result.product_count == 4
    assert result.boxes[0].x2 == pytest.approx(200.0)
    assert result.boxes[-1].x2 == pytest.approx(1200.0)
    assert len(result.gaps) == 1
    assert (result.gaps[0].x1, result.gaps[0].x2) == pytest.approx((400.0, 800.0))
    assert set(result.timings_ms.keys()) == {"preprocess", "inference", "postprocess"}
    assert set(payload["rows"][0].keys()) == {"index", "y1", "y2", "boxes", "gaps", "fill_rate"}


# ---------------------------------------------------------------------------
# ADR-0002 §4 Row-Aligned 1D Horizontal IoU + Evaluation harness tests
# ---------------------------------------------------------------------------


def test_row_aligned_matcher_vertical_gate_and_1d_iou_x() -> None:
    gt = [RectBox(x1=100, y1=100, x2=300, y2=250)]
    pred_good = [Gap(row_index=0, x1=110, y1=120, x2=290, y2=240)]
    assert vertical_overlap_ratio(pred_good[0], gt[0]) == pytest.approx(1.0)
    assert horizontal_iou_1d(pred_good[0], gt[0]) == pytest.approx(180.0 / 200.0)
    res = match_gaps_row_aligned(pred_good, gt)
    assert (res.tp, res.fp, res.fn) == (1, 0, 0)

    pred_wrong_row = [Gap(row_index=1, x1=100, y1=260, x2=300, y2=400)]
    res_wrong = match_gaps_row_aligned(pred_wrong_row, gt)
    assert (res_wrong.tp, res_wrong.fp, res_wrong.fn) == (0, 1, 1)


def test_row_aligned_matcher_greedy_one_to_one_prefers_higher_iou_x() -> None:
    gt = [RectBox(x1=100, y1=100, x2=300, y2=200)]
    preds = [
        Gap(row_index=0, x1=100, y1=100, x2=220, y2=200),
        Gap(row_index=0, x1=105, y1=100, x2=295, y2=200),
    ]
    res = match_gaps_row_aligned(preds, gt)
    assert (res.tp, res.fp, res.fn) == (1, 1, 0)
    assert res.matches[0].pred_idx == 1
    assert res.unmatched_pred_indices == [0]


def test_evaluate_gaps_end_to_end_cli_and_visuals(tmp_path: Path) -> None:
    """Exercise dataset loading, evaluation, error analysis, visuals, and v2 CLI run dir."""
    labels_dir = tmp_path / "labels"
    images_dir = tmp_path / "images"
    out_dir = tmp_path / "runs"
    labels_dir.mkdir()
    images_dir.mkdir()

    # Synthetic 1000x500 shelf: 1 row with a 300px interior gap at x=[300, 600]
    img = np.full((500, 1000, 3), 200, dtype=np.uint8)
    cv2.imwrite(str(images_dir / "val_syn.jpg"), img)

    yolo_lines = [
        "0 0.05 0.30 0.10 0.20",
        "0 0.15 0.30 0.10 0.20",
        "0 0.25 0.30 0.10 0.20",
        "0 0.65 0.30 0.10 0.20",
        "0 0.75 0.30 0.10 0.20",
        "0 0.85 0.30 0.10 0.20",
        "0 0.95 0.30 0.10 0.20",
    ]
    (labels_dir / "val_syn.txt").write_text("\n".join(yolo_lines) + "\n", encoding="utf-8")

    coco = {
        "categories": [{"id": 1, "name": "gap"}],
        "images": [
            {
                "id": 0,
                "file_name": "val_syn.rf.jpg",
                "width": 1000,
                "height": 500,
                "extra": {"name": "val_syn.jpg"},
            }
        ],
        "annotations": [
            {"id": 1, "image_id": 0, "category_id": 1, "bbox": [300.0, 90.0, 300.0, 120.0]}
        ],
    }
    coco_path = tmp_path / "ann.json"
    coco_path.write_text(json.dumps(coco), encoding="utf-8")

    samples = load_coco_gap_annotations(coco_path)
    boxes = load_yolo_product_boxes(labels_dir / "val_syn.txt", 1000, 500)
    assert len(boxes) == 7

    summary = evaluate_dataset(samples, labels_dir, PostprocessConfig(), keep_outputs=True)
    assert (summary.tp, summary.fp, summary.fn) == (1, 0, 0)
    assert summary.precision == pytest.approx(1.0)
    assert summary.recall == pytest.approx(1.0)

    errs = analyze_errors(summary)
    assert sum(errs["fp_reasons"].values()) == 0
    assert sum(errs["fn_reasons"].values()) == 0

    md = render_markdown_report(summary, errs, coco_json=coco_path, labels_dir=labels_dir)
    assert "val_syn.jpg" in md
    assert "PASS" in md
    assert "Key Engineering Findings" not in md

    vis_dir = tmp_path / "vis_direct"
    assert save_diagnostic_visuals(summary, images_dir, vis_dir) == 1
    assert (vis_dir / "val_syn_eval.jpg").exists()

    rc = eval_main(
        [
            "--coco-json",
            str(coco_path),
            "--labels-dir",
            str(labels_dir),
            "--images-dir",
            str(images_dir),
            "--out-dir",
            str(out_dir),
            "--run-name",
            "syn",
            "--no-stage2b",
            "--save-vis",
        ]
    )
    assert rc == 0
    run_dirs = list(out_dir.iterdir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    assert (run_dir / "report.md").exists()
    assert (run_dir / "config_used.yaml").exists()
    assert (run_dir / "vis" / "val_syn_eval.jpg").exists()
    payload = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    assert payload["final_metrics"]["tp"] == 1
    assert [st["name"] for st in payload["stage_progression"]] == ["Stage 1", "+ Stage 2A"]


def test_filter_by_confidence_keeps_exact_boundary() -> None:
    boxes = [
        BoundingBox(x1=0, y1=0, x2=10, y2=10, confidence=0.24),
        BoundingBox(x1=0, y1=0, x2=10, y2=10, confidence=0.25),
    ]
    assert len(filter_by_confidence(boxes, 0.25)) == 1


def test_load_yolo_product_boxes_supports_optional_confidence_column(tmp_path: Path) -> None:
    """5-column GT defaults to conf=1.0; 6-column predictions preserve per-box confidence."""
    label_file = tmp_path / "sample.txt"
    label_file.write_text(
        "0 0.20 0.50 0.10 0.20\n0 0.50 0.50 0.10 0.20 0.725000\n0 0.80 0.50 0.10 0.20 0.180000\n",
        encoding="utf-8",
    )
    boxes = load_yolo_product_boxes(label_file, image_width=1000, image_height=500)
    assert len(boxes) == 3
    assert boxes[0].confidence == pytest.approx(1.0)
    assert boxes[1].confidence == pytest.approx(0.725)
    assert boxes[2].confidence == pytest.approx(0.18)


def test_evaluate_gaps_cli_isolated_config_dirs_and_stage2a_toggle(tmp_path: Path) -> None:
    """Different configs write separate hashed run folders without overwriting each other."""
    labels_dir = tmp_path / "preds"
    images_dir = tmp_path / "images"
    out_dir = tmp_path / "runs"
    labels_dir.mkdir()
    images_dir.mkdir()

    # Row with 3 high-conf boxes left, 1 low-conf (0.20) middle, 3 high-conf boxes right
    yolo_lines = [
        "0 0.05 0.30 0.10 0.20 0.90",
        "0 0.15 0.30 0.10 0.20 0.88",
        "0 0.25 0.30 0.10 0.20 0.85",
        "0 0.45 0.30 0.10 0.20 0.20",  # dropped by Stage 1, caught by Stage 2A
        "0 0.65 0.30 0.10 0.20 0.87",
        "0 0.75 0.30 0.10 0.20 0.89",
        "0 0.85 0.30 0.10 0.20 0.91",
    ]
    (labels_dir / "val_conf.txt").write_text("\n".join(yolo_lines) + "\n", encoding="utf-8")

    coco = {
        "categories": [{"id": 1, "name": "gap"}],
        "images": [
            {
                "id": 0,
                "file_name": "val_conf.rf.jpg",
                "width": 1000,
                "height": 500,
                "extra": {"name": "val_conf.jpg"},
            }
        ],
        "annotations": [
            {"id": 1, "image_id": 0, "category_id": 1, "bbox": [300.0, 90.0, 300.0, 120.0]}
        ],
    }
    coco_path = tmp_path / "ann.json"
    coco_path.write_text(json.dumps(coco), encoding="utf-8")

    cfg_low_path = tmp_path / "cfg_low.yaml"
    cfg_low_path.write_text(
        yaml.safe_dump({"stage1_filtering": {"conf_threshold": 0.15}}), encoding="utf-8"
    )
    cfg_high_path = tmp_path / "cfg_high.yaml"
    cfg_high_path.write_text(
        yaml.safe_dump({"stage1_filtering": {"conf_threshold": 0.38}}), encoding="utf-8"
    )

    assert (
        eval_main(
            [
                "--config",
                str(cfg_low_path),
                "--coco-json",
                str(coco_path),
                "--labels-dir",
                str(labels_dir),
                "--out-dir",
                str(out_dir),
                "--run-name",
                "exp",
                "--stage1-only",
            ]
        )
        == 0
    )
    assert (
        eval_main(
            [
                "--config",
                str(cfg_high_path),
                "--coco-json",
                str(coco_path),
                "--labels-dir",
                str(labels_dir),
                "--out-dir",
                str(out_dir),
                "--run-name",
                "exp",
                "--stage1-only",
            ]
        )
        == 0
    )

    run_dirs = sorted(out_dir.iterdir())
    assert len(run_dirs) == 2
    results = [json.loads((d / "results.json").read_text(encoding="utf-8")) for d in run_dirs]
    by_conf = {r["config"]["stage1_filtering"]["conf_threshold"]: r for r in results}
    assert by_conf[0.15]["final_metrics"]["tp"] == 0
    assert by_conf[0.38]["final_metrics"]["tp"] == 1


# ---------------------------------------------------------------------------
# Step 1A: K-first y2-baseline per-tier lines & linear_y perspective model
# ---------------------------------------------------------------------------


def test_y2_lines_mixed_tall_short_shelf_has_zero_fake_tilt() -> None:
    """Short boxes on left + tall bottles on right sharing y2=300 must produce 0° tilt."""
    boxes = [
        # Left half: short jars (h=80, y2=300)
        *[BoundingBox(x1=100 + i * 100, y1=220, x2=190 + i * 100, y2=300) for i in range(5)],
        # Right half: tall bottles (h=220, y2=300)
        *[BoundingBox(x1=600 + i * 100, y1=80, x2=690 + i * 100, y2=300) for i in range(5)],
    ]
    geom = estimate_shelf_rows(
        boxes,
        image_width=1200,
        image_height=500,
        config=PostprocessConfig(stage1_rows={"tilt": {"mode": "linear_y"}}),
    )
    assert len(geom.regions) == 1
    assert len(geom.regions[0].row.boxes) == 10
    assert geom.tilt_deg == 0.0
    assert abs(geom.regions[0].angle_deg) < 0.1
    assert geom.regions[0].baseline_y_at(600.0) == pytest.approx(300.0, abs=1.0)


def test_y2_lines_linear_y_recovers_perspective_fan_and_gaps() -> None:
    """5-tier perspective fan (+8° top → -12° bottom) activates linear_y and recovers gaps."""
    angles_deg = [8.0, 3.0, -2.0, -7.0, -12.0]
    y_mids = [260.0, 520.0, 780.0, 1040.0, 1300.0]
    x_mid = 1000.0
    boxes: list[BoundingBox] = []
    for tier_idx, (ang, ym) in enumerate(zip(angles_deg, y_mids, strict=True)):
        slope = math.tan(math.radians(ang))
        for col in range(12):
            if tier_idx == 2 and col in (5, 6):
                continue  # 300px interior gap on tier 2
            cx = 200.0 + col * 145.0
            y2 = ym + slope * (cx - x_mid)
            boxes.append(BoundingBox(x1=cx - 65, y1=y2 - 120, x2=cx + 65, y2=y2))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "framing": {"shelf_bound_mode": "row_extent"},
            "empty_tiers": {"infer_empty_tiers": False},
        },
        stage1_gaps={"gap_width_multiplier": 1.2},
    )
    out = run_postprocess(boxes, image_width=2000, image_height=1600, config=cfg)
    assert out.geometry.tilt_mode_used == "linear_y"
    assert len(out.rows) == 5
    est_angles = [reg.angle_deg for reg in out.geometry.regions]
    for est, expected in zip(est_angles, angles_deg, strict=True):
        assert abs(est - expected) < 1.2
    assert len(out.rows[2].gaps) == 1
    assert len(out.gaps) == 1


def test_y2_lines_linear_y_falls_back_to_global_median_conditions() -> None:
    """linear_y must fall back to global_median on <4 tiers, small spread, or non-linear slopes."""
    x_mid = 600.0

    def _build_fan(angles: list[float]) -> list[BoundingBox]:
        res: list[BoundingBox] = []
        for idx, ang in enumerate(angles):
            slope = math.tan(math.radians(ang))
            ym = 220.0 + idx * 240.0
            for col in range(8):
                cx = 120.0 + col * 130.0
                y2 = ym + slope * (cx - x_mid)
                res.append(BoundingBox(x1=cx - 55, y1=y2 - 100, x2=cx + 55, y2=y2))
        return res

    cfg = PostprocessConfig(stage1_rows={"tilt": {"mode": "linear_y"}})

    # (a) Fewer than 4 valid tiers -> fallback
    g_few = estimate_shelf_rows(
        _build_fan([6.0, 0.0, -6.0]), image_width=1200, image_height=1000, config=cfg
    )
    assert g_few.tilt_mode_used == "global_median"

    # (b) Spread < 2.5° -> fallback
    g_small = estimate_shelf_rows(
        _build_fan([0.8, 0.4, 0.0, -0.4, -0.8]), image_width=1200, image_height=1500, config=cfg
    )
    assert g_small.tilt_mode_used == "global_median"

    # (c) Alternating noisy slopes (linear model does not cut residual by >=30%) -> fallback
    g_noisy = estimate_shelf_rows(
        _build_fan([4.0, -4.0, 4.0, -4.0, 0.0]), image_width=1200, image_height=1500, config=cfg
    )
    assert g_noisy.tilt_mode_used == "global_median"


def test_y2_lines_tilt_mode_flag_forces_global_median() -> None:
    """Explicit tilt_mode='global_median' overrides linear_y even on a strong perspective fan."""
    angles_deg = [8.0, 3.0, -2.0, -7.0, -12.0]
    boxes: list[BoundingBox] = []
    for idx, ang in enumerate(angles_deg):
        slope = math.tan(math.radians(ang))
        ym = 260.0 + idx * 260.0
        for col in range(10):
            cx = 200.0 + col * 150.0
            y2 = ym + slope * (cx - 900.0)
            boxes.append(BoundingBox(x1=cx - 65, y1=y2 - 110, x2=cx + 65, y2=y2))

    cfg = PostprocessConfig(stage1_rows={"tilt": {"mode": "global_median"}})
    geom = estimate_shelf_rows(boxes, image_width=1800, image_height=1600, config=cfg)
    assert geom.tilt_mode_used == "global_median"
    assert len(geom.regions) == 5
    # All tiers share the same global median slope
    slopes = [reg.line_slope for reg in geom.regions]
    assert max(slopes) - min(slopes) < 1e-6


def test_y2_lines_absorbs_sandwiched_back_row_ghost_box() -> None:
    """A stray recessed box inside a normal 1x-pitch shelf headroom must not spawn a ghost row."""
    boxes: list[BoundingBox] = []
    for tier in range(4):
        y2 = 160.0 + tier * 240.0  # uniform pitch=240, h=80, headroom=160
        xs = [(100 + i * 100, 195 + i * 100) for i in range(8)]
        boxes.extend(_make_row_boxes(y2 - 80, y2, xs))
    # Single back-row box floating inside tier 2's headroom (between y2=400 and y2=640)
    ghost = BoundingBox(x1=420, y1=450, x2=510, y2=520)

    out = run_postprocess(
        [*boxes, ghost],
        image_width=1000,
        image_height=1000,
        config=PostprocessConfig(),
    )
    assert len(out.rows) == 4
    assert out.gaps == []
    assert ghost in out.rows[2].boxes


def test_y2_lines_sparse_outlier_tier_inherits_reference_slope_without_crossing() -> None:
    """A sparse tier with 2 noisy boxes inherits the shelf slope and never crosses neighbors."""
    slope = math.tan(math.radians(6.0))
    boxes: list[BoundingBox] = []
    for ym in (200.0, 420.0, 640.0, 860.0):
        for col in range(8):
            cx = 120.0 + col * 110.0
            y2 = ym + slope * (cx - 500.0)
            boxes.append(BoundingBox(x1=cx - 45, y1=y2 - 90, x2=cx + 45, y2=y2))
    # Sparse 5th tier below with 2 boxes at a noisy opposite tilt
    boxes.append(BoundingBox(x1=100, y1=990, x2=190, y2=1080))
    boxes.append(BoundingBox(x1=240, y1=960, x2=330, y2=1050))

    geom = estimate_shelf_rows(
        boxes,
        image_width=1000,
        image_height=1200,
        config=PostprocessConfig(stage1_rows={"tilt": {"mode": "linear_y"}}),
    )
    assert len(geom.regions) == 5
    assert abs(geom.regions[-1].angle_deg - 6.0) < 1.0
    # Strict non-crossing top-to-bottom at both image edges
    for x_check in (0.0, 1000.0):
        ys = [reg.baseline_y_at(x_check) for reg in geom.regions]
        assert ys == sorted(ys)


def test_y2_lines_multi_column_stacked_merges_and_clip_strip_does_not_bridge() -> None:
    """Stacked narrow packs merge via multi-column consensus; 1-column clip-strip cannot bridge."""
    # Tier 0 (y=100..220): 8 products separated by a 55px shelf rail from Tier 1
    tier0 = _make_row_boxes(100, 220, [(150 + i * 100, 240 + i * 100) for i in range(8)])
    # Single vertical clip-strip at x=[50, 120] bridging Tier 0 and Tier 1 (1 column only!)
    clip = [
        BoundingBox(x1=50, y1=140, x2=120, y2=220),
        BoundingBox(x1=50, y1=222, x2=120, y2=290),
    ]
    # Tier 1 (bottom plank y2=520): 2 stacked layers of narrow packs (w=70, h=110, ar=0.64)
    # separated by 12px (0.11*h) across 7 columns -> multi-column touch merges into 1 tier!
    tier1_upper = _make_row_boxes(288, 398, [(155 + i * 100, 225 + i * 100) for i in range(7)])
    tier1_lower = _make_row_boxes(410, 520, [(150 + i * 100, 220 + i * 100) for i in range(7)])

    geom = estimate_shelf_rows(
        tier0 + clip + tier1_upper + tier1_lower,
        image_width=1000,
        image_height=650,
        config=PostprocessConfig(stage1_rows={"empty_tiers": {"infer_empty_tiers": False}}),
    )
    assert len(geom.regions) == 2
    assert geom.regions[0].baseline_y_at(500.0) == pytest.approx(220.0, abs=3.0)
    # Bottom tier line must hug the lower plank (520), NOT float halfway up to upper layer (398)
    assert geom.regions[1].baseline_y_at(500.0) == pytest.approx(520.0, abs=3.0)


def test_y2_lines_linear_y_trapezoid_never_clips_perspective_corners() -> None:
    """In linear_y perspective mode, left/right boundaries stay near-vertical and never clip."""
    angles_deg = [6.0, 1.0, -4.0, -9.0, -14.0]
    y_mids = [240.0, 500.0, 760.0, 1020.0, 1280.0]
    x_mid = 1000.0
    boxes: list[BoundingBox] = []
    for ang, ym in zip(angles_deg, y_mids, strict=True):
        slope = math.tan(math.radians(ang))
        # True vertical shelf posts lean only +1.5° (left) and -1.5° (right)
        x_start = 160.0 + math.tan(math.radians(1.5)) * (ym - 760.0)
        x_end = 1840.0 + math.tan(math.radians(-1.5)) * (ym - 760.0)
        cols = 10
        step = (x_end - x_start) / cols
        for col in range(cols):
            x1 = x_start + col * step
            x2 = x1 + step - 8.0
            cx = 0.5 * (x1 + x2)
            y2 = ym + slope * (cx - x_mid)
            boxes.append(BoundingBox(x1=x1, y1=y2 - 110.0, x2=x2, y2=y2))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "framing": {"shelf_bound_mode": "outer_products", "vertical_edge_max_deg": 5.0},
            "empty_tiers": {"infer_empty_tiers": False},
        }
    )
    geom = estimate_shelf_rows(boxes, image_width=2000, image_height=1600, config=cfg)
    assert geom.tilt_mode_used == "linear_y"
    assert len(geom.regions) == 5
    assert abs(geom.left_edge_angle_deg) <= 5.0
    assert abs(geom.right_edge_angle_deg) <= 5.0
    assert geom.raw_shelf_quad is not None
    assert len(geom.raw_shelf_quad) == 4
    assert geom.shelf_polygon is not None
    assert 4 <= len(geom.shelf_polygon) <= 6
    for px, py in geom.shelf_polygon:
        assert 0.0 <= px <= 2000.0
        assert 0.0 <= py <= 1600.0
    # Never-Clip Invariant: every row's [x1, x2] must enclose all of its boxes
    for reg in geom.regions:
        assert reg.x1 <= min(b.x1 for b in reg.row.boxes) + 1e-6
        assert reg.x2 >= max(b.x2 for b in reg.row.boxes) - 1e-6


def test_y2_lines_bottom_exit_clips_line_and_blocks_off_canvas_gaps() -> None:
    """Option (a): bottom-exiting baseline clamps gap search at x_exit while keeping outer boxes."""
    w, h = 2000.0, 1400.0
    x_mid = 1000.0
    # 4 perspective tiers fanning smoothly; tier 3 (-24 deg) exits y=1400 around x ≈ 1050
    tiers = [
        (5.0, 260.0, 120.0),
        (-4.0, 620.0, 120.0),
        (-13.5, 990.0, 120.0),
        (-24.0, 1420.0, 110.0),
    ]
    boxes: list[BoundingBox] = []
    for t_idx, (ang, ym, bh) in enumerate(tiers):
        slope = math.tan(math.radians(ang))
        for col in range(12):
            x1 = 80.0 + col * 155.0
            x2 = x1 + 140.0
            cx = 0.5 * (x1 + x2)
            y2 = ym + slope * (cx - x_mid)
            if t_idx == 3:
                # Leave a huge empty zone at cols 2..5 (left of x_exit) + keep 2 foreground boxes
                # at cols 0..1 clipped at bottom y2=H (mirrors val_102 bottom-left).
                if col in (2, 3, 4, 5):
                    continue
                if y2 > h:
                    boxes.append(BoundingBox(x1=x1, y1=h - 95.0, x2=x2, y2=h))
                else:
                    boxes.append(BoundingBox(x1=x1, y1=y2 - bh, x2=x2, y2=y2))
            else:
                boxes.append(BoundingBox(x1=x1, y1=y2 - bh, x2=x2, y2=y2))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "framing": {"shelf_bound_mode": "outer_products"},
            "empty_tiers": {"infer_empty_tiers": False},
        },
        stage1_gaps={"gap_width_multiplier": 0.75},
    )
    out = run_postprocess(boxes, image_width=w, image_height=h, config=cfg)
    geom = out.geometry
    assert geom.tilt_mode_used == "linear_y"
    assert len(geom.regions) == 4

    bot_reg = geom.regions[-1]
    # Bottom line exits y=H near x ≈ 1045, so bot_reg.x1 stops at x_exit (NOT 80.0)
    assert bot_reg.x1 > 800.0
    assert bot_reg.baseline_y_at(bot_reg.x1) == pytest.approx(h, abs=2.0)
    # Foreground bottom-left boxes outside x_exit are still kept in row.boxes
    assert any(b.x2 < bot_reg.x1 for b in bot_reg.row.boxes)
    # Zero edge or internal gaps emitted in the off-canvas exited zone (x < bot_reg.x1)
    for g in bot_reg.row.gaps:
        assert g.x1 >= bot_reg.x1 - 1e-3


def test_y2_lines_sutherland_hodgman_clipped_polygon_and_raw_quad() -> None:
    """Unclipped 4-vertex raw_shelf_quad is preserved while shelf_polygon is clipped to 5–6 pts."""
    w, h = 2000.0, 1400.0
    x_mid = 1000.0
    # Top tier exits y=0 near top-left; bottom tier exits y=H near bottom-left
    tiers = [
        (6.0, 170.0),
        (-4.0, 560.0),
        (-14.0, 970.0),
        (-24.0, 1420.0),
    ]
    boxes: list[BoundingBox] = []
    for ang, ym in tiers:
        slope = math.tan(math.radians(ang))
        for col in range(12):
            x1 = 60.0 + col * 158.0
            x2 = x1 + 145.0
            cx = 0.5 * (x1 + x2)
            y2 = ym + slope * (cx - x_mid)
            # Perspective-shrinking height from left (170 px) to right (100 px)
            bh = 170.0 - 70.0 * (cx / w)
            y1 = max(0.0, y2 - bh)
            y2_c = min(h, y2)
            if y2_c - y1 >= 40.0:
                boxes.append(BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2_c))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "framing": {"shelf_bound_mode": "outer_products"},
            "empty_tiers": {"infer_empty_tiers": False},
        }
    )
    geom = estimate_shelf_rows(boxes, image_width=w, image_height=h, config=cfg)
    assert geom.tilt_mode_used == "linear_y"
    assert geom.raw_shelf_quad is not None and len(geom.raw_shelf_quad) == 4
    # Raw quad keeps true off-canvas bottom-left corner (y > H)
    assert geom.raw_shelf_quad[3][1] > h
    # Clipped polygon has 5–6 vertices all strictly within [0, W] x [0, H]
    assert geom.shelf_polygon is not None
    assert 5 <= len(geom.shelf_polygon) <= 6
    for px, py in geom.shelf_polygon:
        assert 0.0 <= px <= w
        assert 0.0 <= py <= h
    # Bottom exit vertex lies cleanly on y = H at interior x > 500
    assert any(abs(py - h) <= 1e-3 and px > 500.0 for px, py in geom.shelf_polygon)


def test_y2_lines_excludes_bottom_clipped_boxes_from_plank_fit() -> None:
    """Bottom-border-clipped boxes (y2 == H) must not flatten a steeply sloped bottom tier."""
    w, h = 2000.0, 1400.0
    x_mid = 1000.0
    # 4 tiers with true angles [+4, -4, -12, -20] deg; bottom tier has 5 clipped left boxes at y2=H
    tiers = [(4.0, 260.0), (-4.0, 600.0), (-12.0, 960.0), (-20.0, 1340.0)]
    boxes: list[BoundingBox] = []
    for t_idx, (ang, ym) in enumerate(tiers):
        slope = math.tan(math.radians(ang))
        for col in range(11):
            x1 = 100.0 + col * 165.0
            x2 = x1 + 145.0
            cx = 0.5 * (x1 + x2)
            y2 = ym + slope * (cx - x_mid)
            if t_idx == 3 and y2 >= h - 2.0:
                boxes.append(BoundingBox(x1=x1, y1=h - 100.0, x2=x2, y2=h))
            else:
                boxes.append(BoundingBox(x1=x1, y1=y2 - 110.0, x2=x2, y2=y2))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "empty_tiers": {"infer_empty_tiers": False},
        }
    )
    geom = estimate_shelf_rows(boxes, image_width=w, image_height=h, config=cfg)
    assert len(geom.regions) == 4
    assert geom.regions[-1].angle_deg == pytest.approx(-20.0, abs=3.0)


def test_y2_lines_vanishing_point_top_edge_hugs_shrinking_bottles() -> None:
    """Cyan top edge follows the linear_y vanishing-point pencil and hugs far-side bottles."""
    w, h = 2000.0, 1500.0
    x_mid = 1000.0
    # Exact vanishing point at (x_vp = 3500, y_vp = 750) -> m = -1 / (x_vp - x_mid) = -0.0004
    x_vp, y_vp = 3500.0, 750.0
    y_mids = [450.0, 750.0, 1050.0, 1350.0]
    y_top_mid = 230.0  # True top of R0 bottles at x_mid
    boxes: list[BoundingBox] = []
    for t_idx, ym in enumerate(y_mids):
        slope = (y_vp - ym) / (x_vp - x_mid)
        for col in range(12):
            x1 = 80.0 + col * 155.0
            x2 = x1 + 140.0
            cx = 0.5 * (x1 + x2)
            y2 = ym + slope * (cx - x_mid)
            if t_idx == 0:
                slope_top = (y_vp - y_top_mid) / (x_vp - x_mid)
                y1 = y_top_mid + slope_top * (cx - x_mid)
                # First 2 bottles on left get clipped at y1 = 0
                y1_c = max(0.0, y1)
                boxes.append(BoundingBox(x1=x1, y1=y1_c, x2=x2, y2=y2))
            else:
                bh = 150.0 * (x_vp - cx) / (x_vp - x_mid)
                boxes.append(BoundingBox(x1=x1, y1=y2 - bh, x2=x2, y2=y2))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "empty_tiers": {"infer_empty_tiers": False},
        }
    )
    geom = estimate_shelf_rows(boxes, image_width=w, image_height=h, config=cfg)
    assert geom.tilt_mode_used == "linear_y"
    assert geom.raw_shelf_quad is not None
    tl, tr = geom.raw_shelf_quad[0], geom.raw_shelf_quad[1]
    a_top = (tr[1] - tl[1]) / max(tr[0] - tl[0], 1.0)
    # Top edge must be noticeably steeper than R0 baseline (+6.8 deg -> ~+11.7 deg)
    assert math.degrees(math.atan(a_top)) > geom.regions[0].angle_deg + 2.5
    # And at the far-right bottle (x ≈ 1855), the cyan top edge hugs its y1 within 20 px
    r0_right = max(geom.regions[0].row.boxes, key=lambda b: b.center[0])
    y_cyan_right = tl[1] + a_top * (r0_right.center[0] - tl[0])
    assert abs(y_cyan_right - r0_right.y1) < 20.0


def test_y2_lines_frontier_merge_four_high_stack_and_protects_thin_plank() -> None:
    """Frontier-based stack merge consolidates 4-high stacks without over-merging thin planks."""
    # Part A: 3 normal tiers + 1 bottom tier with a 4-high touching pallet stack
    boxes_stack: list[BoundingBox] = []
    for ym in (220.0, 520.0, 820.0):
        for col in range(8):
            x1 = 100.0 + col * 110.0
            boxes_stack.append(BoundingBox(x1=x1, y1=ym - 110.0, x2=x1 + 95.0, y2=ym))
    # 4-high touching stack on bottom plank y2 = 1360 (layers at 1120, 1200, 1280, 1360)
    for layer_y2 in (1120.0, 1200.0, 1280.0, 1360.0):
        for col in range(8):
            x1 = 100.0 + col * 110.0
            boxes_stack.append(BoundingBox(x1=x1, y1=layer_y2 - 78.0, x2=x1 + 95.0, y2=layer_y2))
    cfg = PostprocessConfig(stage1_rows={"empty_tiers": {"infer_empty_tiers": False}})
    geom_stack = estimate_shelf_rows(boxes_stack, image_width=1100, image_height=1450, config=cfg)
    assert len(geom_stack.regions) == 4
    assert geom_stack.regions[-1].baseline_y_at(550.0) == pytest.approx(1360.0, abs=5.0)

    # Part B: 6-tier tight thin-plank shelf (val_269-like: h=155, pitch=180, gap=25 -> r≈0.16)
    boxes_thin: list[BoundingBox] = []
    for tier in range(6):
        y2 = 220.0 + tier * 180.0
        for col in range(8):
            x1 = 80.0 + col * 110.0
            boxes_thin.append(BoundingBox(x1=x1, y1=y2 - 155.0, x2=x1 + 95.0, y2=y2))
    geom_thin = estimate_shelf_rows(boxes_thin, image_width=1100, image_height=1300, config=cfg)
    assert len(geom_thin.regions) == 6


def test_y2_lines_postfit_protects_disjoint_multibay_staggered_rows() -> None:
    """Post-fit small-dy guard must NOT merge horizontally disjoint staggered multi-bay tiers."""
    boxes: list[BoundingBox] = []
    # Left bay (x in [60, 860]): 4 tiers at y2 = 260, 540, 820, 1100 (pitch = 280)
    for y2 in (260.0, 540.0, 820.0, 1100.0):
        for col in range(7):
            x1 = 60.0 + col * 115.0
            boxes.append(BoundingBox(x1=x1, y1=y2 - 110.0, x2=x1 + 100.0, y2=y2))
    # Right bay (x in [1100, 1900]): 4 tiers staggered by +115 px (dy_mid ≈ 115 < 0.50 * 280)
    for y2 in (375.0, 655.0, 935.0, 1215.0):
        for col in range(7):
            x1 = 1100.0 + col * 115.0
            boxes.append(BoundingBox(x1=x1, y1=y2 - 110.0, x2=x1 + 100.0, y2=y2))

    cfg = PostprocessConfig(
        stage1_rows={
            "tilt": {"mode": "linear_y"},
            "empty_tiers": {"infer_empty_tiers": False},
        }
    )
    geom = estimate_shelf_rows(boxes, image_width=2000, image_height=1400, config=cfg)
    # Disjoint staggered tiers must remain separated (not collapsed just because dy_mid is small)
    assert len(geom.regions) == 8


def test_stage1_high_recall_v2_defaults_aligned_with_settings() -> None:
    """config.yaml, PostprocessConfig(), and Settings(_env_file=None) stay strictly aligned."""
    cfg = PostprocessConfig()
    cfg_from_settings = PostprocessConfig.from_settings(Settings(_env_file=None))
    for c in (cfg, cfg_from_settings):
        assert c.stage1_filtering.conf_threshold == pytest.approx(0.3802)
        assert c.stage1_rows.tilt.mode == "linear_y"
        assert c.stage1_rows.tilt.max_deg == pytest.approx(28.0)
        assert c.stage1_rows.framing.shelf_bound_mode == "outer_products"
        assert c.stage1_gaps.gap_width_multiplier == pytest.approx(0.75)
        assert c.stage1_rows.empty_tiers.infer_empty_tiers is False
        assert c.stage2a_lowconf.enabled is True
        assert c.stage2a_lowconf.low_conf_min == pytest.approx(0.12)

    # YAML enables Stage 2B by default; Settings keeps Stage 2B opt-in for API/CI safety
    assert cfg.stage2b_verifier.enabled is True
    assert cfg_from_settings.stage2b_verifier.enabled is False
    prompts = cfg.stage2b_verifier.prompts
    assert len(prompts.group_a_empty_gap) == 4
    assert len(prompts.group_b_non_shelf) == 4
    assert len(prompts.group_c_products) == 2


# ---------------------------------------------------------------------------
# Post-Processing v2: config.yaml, Stage 2A, Stage 2B, Runner & Eval guards
# ---------------------------------------------------------------------------


def test_config_yaml_override_and_validation(tmp_path: Path) -> None:
    custom = tmp_path / "custom.yaml"
    custom.write_text(
        yaml.safe_dump(
            {
                "stage1_gaps": {"gap_width_multiplier": 1.1},
                "stage2b_verifier": {"threshold_mode": "split"},
            }
        ),
        encoding="utf-8",
    )
    cfg = PostprocessConfig.from_yaml(custom)
    assert cfg.stage1_gaps.gap_width_multiplier == pytest.approx(1.1)
    assert cfg.stage1_gaps.neighbor_count == 5
    assert cfg.stage2b_verifier.threshold_mode == "split"
    assert cfg.stage2b_verifier.threshold_global == pytest.approx(2.3887)

    with pytest.raises(ValidationError):
        PostprocessConfig(unknown_section={"x": 1})

    over = PostprocessConfig.from_settings(
        Settings(_env_file=None, conf_threshold=0.5, stage2a_enabled=False, stage2b_enabled=True)
    )
    assert over.stage1_filtering.conf_threshold == pytest.approx(0.5)
    assert over.stage2a_lowconf.enabled is False
    assert over.stage2b_verifier.enabled is True


def test_stage2a_2d_union_area_resists_thin_vertical_slivers() -> None:
    """Thin vertically misaligned slivers or overlapping slivers must not falsely drop gaps."""
    cfg = PostprocessConfig().stage2a_lowconf
    gap = Gap(row_index=0, x1=100.0, y1=100.0, x2=300.0, y2=200.0)  # area = 200*100 = 20_000

    # Vertical sliver covers 60% width horizontally, but only 20% of gap height (< 0.25 gate)
    thin_sliver = BoundingBox(x1=110.0, y1=100.0, x2=230.0, y2=120.0, confidence=0.25)
    cov_thin, n_thin = lowconf_union_coverage(gap, [thin_sliver], cfg)
    assert n_thin == 0
    assert cov_thin == 0.0

    # Two overlapping same-tier boxes covering x=[100..155] (27.5% union < 30%)
    dup_a = BoundingBox(x1=100.0, y1=100.0, x2=155.0, y2=200.0, confidence=0.22)
    dup_b = BoundingBox(x1=105.0, y1=100.0, x2=155.0, y2=200.0, confidence=0.24)
    cov_dup, n_dup = lowconf_union_coverage(gap, [dup_a, dup_b], cfg)
    assert n_dup == 2
    assert cov_dup == pytest.approx(0.275)

    # Box covering 40% area (>= 0.30) drops the gap; below-floor 0.08 box is ignored
    full_cov = BoundingBox(x1=120.0, y1=100.0, x2=200.0, y2=200.0, confidence=0.25)
    noise_box = BoundingBox(x1=100.0, y1=100.0, x2=300.0, y2=200.0, confidence=0.08)
    selected = select_low_conf_boxes(
        [noise_box, full_cov, BoundingBox(x1=0, y1=0, x2=10, y2=10, confidence=0.5)],
        stage1_conf_threshold=0.3802,
        cfg=cfg,
    )
    assert selected == [full_cov]
    kept, dropped = suppress_lowconf_gaps([gap], selected, cfg)
    assert kept == []
    assert dropped == [gap]


def test_stage2b_visual_prompt_crop_scoring_and_threshold_modes() -> None:
    """Verify crop geometry, visual-prompt red outline, margin scoring, and global/split rules."""
    cfg = PostprocessConfig().stage2b_verifier
    ctx = visual_context_box((100.0, 100.0, 200.0, 200.0), width=400, height=400, cfg=cfg)
    # gw=100, gh=100 -> pad = max(45, 15, 24) = 45 -> [55, 55, 245, 245]
    assert ctx == (55, 55, 245, 245)

    rgb = np.full((400, 400, 3), 200, dtype=np.uint8)
    gap = Gap(row_index=0, x1=100.0, y1=100.0, x2=200.0, y2=200.0)
    vp_crop = make_gap_crop(rgb, gap, cfg)
    assert vp_crop.shape == (190, 190, 3)
    # Red outline drawn on the gap border inside crop (offset 45)
    assert tuple(vp_crop[45, 95]) == (255, 0, 0)
    # Interior center stays background
    assert tuple(vp_crop[95, 95]) == (200, 200, 200)

    tight_cfg = cfg.model_copy(update={"crop_mode": "tight"})
    tight_crop = make_gap_crop(rgb, gap, tight_cfg)
    assert tight_crop.shape == (100, 100, 3)
    assert np.all(tight_crop == 200)

    logits = np.array([[5.0, 5.0, 5.0, 5.0, 1.0, 1.0, 1.0, 1.0, 2.5, 2.5]], dtype=np.float32)
    score, a_m, b_m, c_m = margin_scores(logits, cfg)
    assert a_m[0] == pytest.approx(5.0)
    assert b_m[0] == pytest.approx(1.0)
    assert c_m[0] == pytest.approx(2.5)
    assert score[0] == pytest.approx(2.5)  # 5.0 - max(1.0, 2.5)

    assert (
        gap_position_type(Gap(row_index=0, x1=0.0, y1=0.0, x2=50.0, y2=50.0), 0.0, 500.0)
        == "left_edge"
    )
    assert (
        gap_position_type(Gap(row_index=0, x1=450.0, y1=0.0, x2=500.0, y2=50.0), 0.0, 500.0)
        == "right_edge"
    )
    assert (
        gap_position_type(Gap(row_index=0, x1=100.0, y1=0.0, x2=200.0, y2=50.0), 0.0, 500.0)
        == "interior"
    )

    split_cfg = cfg.model_copy(update={"threshold_mode": "split"})
    verdicts = [GapVerdict(score=3.0, a_mean=5.0, b_mean=1.0, c_mean=2.0)] * 2
    g_int = Gap(row_index=0, x1=100.0, y1=0.0, x2=200.0, y2=50.0)
    g_edge = Gap(row_index=0, x1=450.0, y1=0.0, x2=500.0, y2=50.0)
    judged = judge_gaps([g_int, g_edge], verdicts, ["interior", "right_edge"], split_cfg)
    assert judged[0].keep is True  # 3.0 >= 2.209
    assert judged[1].keep is False  # 3.0 < 4.445


class _StubVerifier:
    """Deterministic Stage 2B verifier stub: keeps gaps whose x1 < 450, drops others."""

    def __init__(self) -> None:
        self.calls = 0
        self.last_timing = {"crop_ms": 0.4, "gpu_ms": 1.1, "n_crops": 0.0}

    def verify(
        self,
        image: np.ndarray,
        gaps: list[Gap],
        position_types: list[str],
    ) -> list[GapVerdict]:
        self.calls += 1
        self.last_timing["n_crops"] = float(len(gaps))
        return [
            GapVerdict(
                score=4.0 if g.x1 < 450.0 else 0.5,
                a_mean=5.0 if g.x1 < 450.0 else 1.5,
                b_mean=1.0,
                c_mean=1.0,
            )
            for g in gaps
        ]


def test_runner_full_v2_trace_and_pure_bbox_bypass() -> None:
    """Stage 1 -> 2A -> 2B trace with mock verifier, plus graceful Stage 2B skip when image=None."""
    # Single row [0, 1000]: boxes at [0..100], [300..400], [600..700], [900..1000]
    # Stage 1 emits 3 gaps: [100..300], [400..600], [700..900]
    high_boxes = _make_row_boxes(
        100, 200, [(0, 100), (300, 400), (600, 700), (900, 1000)], conf=0.9
    )
    # Low-conf box (conf=0.22) covers gap [400..600] completely -> dropped by Stage 2A
    low_box = BoundingBox(x1=410, y1=100, x2=590, y2=200, confidence=0.22)

    # Pure-bbox mode (image=None): Stage 2B skipped silently even though enabled in config
    out_bbox = run_postprocess([*high_boxes, low_box], image_width=1000, image_height=300)
    assert len(out_bbox.stage1_gaps) == 3
    assert len(out_bbox.stage2a_dropped) == 1
    assert out_bbox.stage2a_dropped[0].x1 == pytest.approx(400.0)
    assert out_bbox.stage2b_dropped == []
    assert len(out_bbox.gaps) == 2

    # Full v2 mode with image + stub verifier: [700..900] dropped by Stage 2B, [100..300] kept
    img = np.zeros((300, 1000, 3), dtype=np.uint8)
    stub = _StubVerifier()
    out_full = run_postprocess(
        [*high_boxes, low_box], image_width=1000, image_height=300, image=img, verifier=stub
    )
    assert stub.calls == 1
    assert len(out_full.stage1_gaps) == 3
    assert len(out_full.stage2a_dropped) == 1
    assert len(out_full.stage2b_dropped) == 1
    assert out_full.stage2b_dropped[0].x1 == pytest.approx(700.0)
    assert [(g.x1, g.x2) for g in out_full.gaps] == [(100.0, 300.0)]
    assert [(g.x1, g.x2) for g in out_full.rows[0].gaps] == [(100.0, 300.0)]
    assert len(out_full.stage2b_scores) == 2
    assert set(out_full.timings_ms) >= {"stage1_ms", "stage2a_ms", "stage2b_ms", "total_ms"}


def test_pipeline_single_yolo_pass_feeds_stage2a_and_stage2b() -> None:
    """analyze_image runs detector once at low_conf_min and passes image + verifier to v2."""

    class _SpyDetector(FakeDetector):
        def __init__(self, boxes: list[BoundingBox]) -> None:
            super().__init__(boxes=boxes, version="spy-v2")
            self.seen_conf: float | None = None

        def detect(self, image: np.ndarray, conf: float = 0.25) -> list[BoundingBox]:
            self.seen_conf = conf
            return [b for b in self._boxes if b.confidence >= conf]

    boxes = [
        *_make_row_boxes(100, 200, [(0, 100), (300, 400), (600, 700), (900, 1000)], conf=0.9),
        BoundingBox(x1=410, y1=100, x2=590, y2=200, confidence=0.20),
    ]
    detector = _SpyDetector(boxes)
    stub = _StubVerifier()
    settings = Settings(_env_file=None, stage2a_enabled=True, stage2b_enabled=True)
    img = np.zeros((300, 1000, 3), dtype=np.uint8)
    result = analyze_image(
        img, store_id="S002", detector=detector, settings=settings, verifier=stub
    )

    assert detector.seen_conf == pytest.approx(0.12)
    assert stub.calls == 1
    assert [(g.x1, g.x2) for g in result.gaps] == [(100.0, 300.0)]


def test_evaluate_gaps_rejects_test_split_and_hashes_configs(tmp_path: Path) -> None:
    """Test-split paths are rejected; config hashes differ whenever parameters change."""
    with pytest.raises(ValueError, match="test split"):
        assert_not_test_split(Path("data/gap_eval/roboflow_v4/test/_annotations.coco.json"))
    with pytest.raises(ValueError, match="test split"):
        assert_not_test_split(Path("data/sku110k_subset/labels/test"))

    # pytest tmp_path containing 'test_' in parent folder name must remain allowed
    assert_not_test_split(tmp_path / "ann.json")

    c1 = PostprocessConfig()
    c2 = PostprocessConfig(stage1_gaps={"gap_width_multiplier": 0.85})
    assert compute_config_hash(c1) != compute_config_hash(c2)


def test_evaluate_dataset_stage2b_progression_and_report_format(tmp_path: Path) -> None:
    """Full Stage 1 -> 2A -> 2B evaluation produces progression + runtime tables without prose."""
    labels_dir = tmp_path / "labels"
    images_dir = tmp_path / "images"
    labels_dir.mkdir()
    images_dir.mkdir()
    cv2.imwrite(str(images_dir / "val_full.jpg"), np.full((300, 1000, 3), 200, dtype=np.uint8))

    # 4 high-conf boxes -> gaps [100..300], [400..600], [700..900]
    # 1 low-conf box covering [400..600] -> Stage 2A drops [400..600]
    # Stub verifier keeps [100..300] (GT!) and drops [700..900] (FP!)
    yolo_lines = [
        "0 0.05 0.50 0.10 0.333333 0.90",
        "0 0.35 0.50 0.10 0.333333 0.90",
        "0 0.65 0.50 0.10 0.333333 0.90",
        "0 0.95 0.50 0.10 0.333333 0.90",
        "0 0.50 0.50 0.18 0.333333 0.22",
    ]
    (labels_dir / "val_full.txt").write_text("\n".join(yolo_lines) + "\n", encoding="utf-8")
    coco = {
        "categories": [{"id": 1, "name": "gap"}],
        "images": [
            {
                "id": 0,
                "file_name": "val_full.rf.jpg",
                "width": 1000,
                "height": 300,
                "extra": {"name": "val_full.jpg"},
            }
        ],
        "annotations": [
            {"id": 1, "image_id": 0, "category_id": 1, "bbox": [100.0, 100.0, 200.0, 100.0]}
        ],
    }
    coco_path = tmp_path / "ann.json"
    coco_path.write_text(json.dumps(coco), encoding="utf-8")

    samples = load_coco_gap_annotations(coco_path)
    cfg = PostprocessConfig()
    summary = evaluate_dataset(
        samples, labels_dir, cfg, images_dir=images_dir, verifier=_StubVerifier(), keep_outputs=True
    )
    assert [st.name for st in summary.stage_progression] == ["Stage 1", "+ Stage 2A", "+ Stage 2B"]
    assert [(st.pred, st.tp, st.fp) for st in summary.stage_progression] == [
        (3, 1, 2),
        (2, 1, 1),
        (1, 1, 0),
    ]
    errs = analyze_errors(summary)
    md = render_markdown_report(
        summary, errs, coco_json=coco_path, labels_dir=labels_dir, run_name="stub_v2"
    )
    assert "## 1. Stage Progression" in md
    assert "## 2. Error Breakdown" in md
    assert "## 3. Per-Image Results" in md
    assert "## 4. Runtime & Resources" in md
    assert "Stage Filter Drops" in md
    for forbidden in ("Key Engineering Findings", "ADR-0003 §1", "Naive ADR", "v1 center_y"):
        assert forbidden not in md
