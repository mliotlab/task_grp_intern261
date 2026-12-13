"""Stage 1 shelf-tier estimation: ``y2_lines`` tracking and ``linear_y`` tilt (ADR-0005)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from shelfmon.postprocess.types import (
    FramingConfig,
    FrontierMergeConfig,
    PostprocessConfig,
    RowRegion,
    ShelfGeometry,
    TrackingConfig,
)
from shelfmon.schemas import BoundingBox, ShelfRow


@dataclass(frozen=True)
class _ProjectedBox:
    """Product box represented in the deskewed frame ``(x', y')``."""

    box: BoundingBox
    x1: float
    y1: float
    x2: float
    y2: float
    cx: float
    cy: float

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1


@dataclass(frozen=True)
class _StackUnit:
    """One atomic product column on a shelf tier (single box or vertically stacked boxes)."""

    items: tuple[_ProjectedBox, ...]
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def cx(self) -> float:
        return 0.5 * (self.x1 + self.x2)

    @property
    def cy(self) -> float:
        return 0.5 * (self.y1 + self.y2)

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    @property
    def orig_y1(self) -> float:
        return min(p.box.y1 for p in self.items)

    @property
    def orig_y2(self) -> float:
        return max(p.box.y2 for p in self.items)


def _to_deskewed(
    x: float,
    y: float,
    pivot_x: float,
    pivot_y: float,
    cos_t: float,
    sin_t: float,
) -> tuple[float, float]:
    """Rotate image point ``(x, y)`` by ``-theta`` into the deskewed frame."""
    dx = x - pivot_x
    dy = y - pivot_y
    return (dx * cos_t + dy * sin_t + pivot_x, -dx * sin_t + dy * cos_t + pivot_y)


def _from_deskewed(
    xp: float,
    yp: float,
    pivot_x: float,
    pivot_y: float,
    cos_t: float,
    sin_t: float,
) -> tuple[float, float]:
    """Rotate deskewed point ``(x', y')`` by ``+theta`` back into image coordinates."""
    dx = xp - pivot_x
    dy = yp - pivot_y
    return (dx * cos_t - dy * sin_t + pivot_x, dx * sin_t + dy * cos_t + pivot_y)


def _project_boxes(
    boxes: list[BoundingBox],
    pivot_x: float,
    pivot_y: float,
    theta_rad: float,
) -> list[_ProjectedBox]:
    if theta_rad == 0.0:
        return [
            _ProjectedBox(
                box=b,
                x1=b.x1,
                y1=b.y1,
                x2=b.x2,
                y2=b.y2,
                cx=b.center[0],
                cy=b.center[1],
            )
            for b in boxes
        ]

    cos_t = math.cos(theta_rad)
    sin_t = math.sin(theta_rad)
    projected: list[_ProjectedBox] = []
    for b in boxes:
        cx, cy = b.center
        cxp, cyp = _to_deskewed(cx, cy, pivot_x, pivot_y, cos_t, sin_t)
        hw = 0.5 * b.width
        hh = 0.5 * b.height
        projected.append(
            _ProjectedBox(
                box=b,
                x1=cxp - hw,
                y1=cyp - hh,
                x2=cxp + hw,
                y2=cyp + hh,
                cx=cxp,
                cy=cyp,
            )
        )
    return projected


def _find_root(parent: list[int], i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def _union_sets(parent: list[int], a: int, b: int) -> None:
    ra, rb = _find_root(parent, a), _find_root(parent, b)
    if ra != rb:
        parent[rb] = ra


def _build_stack_units(
    projected: list[_ProjectedBox],
    config: PostprocessConfig,
) -> list[_StackUnit]:
    """Group vertically stacked product boxes into atomic stack columns (ADR-0005 Stage 1)."""
    sc = config.stage1_stack_consolidation
    if not sc.consolidate_stacked_boxes or len(projected) < 2:
        return [_StackUnit(items=(p,), x1=p.x1, y1=p.y1, x2=p.x2, y2=p.y2) for p in projected]

    n = len(projected)
    parent = list(range(n))
    for i in range(n):
        a = projected[i]
        ar_a = a.width / max(a.height, 1.0)
        for j in range(i + 1, n):
            b = projected[j]
            ix = min(a.x2, b.x2) - max(a.x1, b.x1)
            if ix <= 0.0:
                continue
            min_w = min(a.width, b.width)
            max_w = max(a.width, b.width)
            x_ov = ix / min_w if min_w > 0.0 else 0.0
            if min_w <= 0.0 or x_ov < sc.stack_x_overlap_ratio:
                continue

            upper, lower = (a, b) if a.cy <= b.cy else (b, a)
            v_sep = lower.y1 - upper.y2
            min_h = min(upper.height, lower.height)
            ar_b = b.width / max(b.height, 1.0)
            is_flat_pair = ar_a >= sc.flat_stack_aspect_ratio and ar_b >= sc.flat_stack_aspect_ratio
            is_same_col_square = (
                x_ov >= sc.square_stack_x_overlap_ratio
                and (min_w / max(max_w, 1e-6)) >= sc.square_stack_width_ratio
                and ar_a >= sc.square_stack_aspect_ratio
                and ar_b >= sc.square_stack_aspect_ratio
            )
            if is_flat_pair:
                max_sep = sc.flat_stack_v_gap_ratio * min_h
            elif is_same_col_square:
                max_sep = sc.square_stack_v_gap_ratio * min_h
            else:
                max_sep = sc.stack_v_gap_ratio * min_h
            if (sc.stack_v_overlap_floor_ratio * min_h) <= v_sep <= max_sep:
                _union_sets(parent, i, j)

    groups: dict[int, list[_ProjectedBox]] = {}
    for i, item in enumerate(projected):
        groups.setdefault(_find_root(parent, i), []).append(item)

    units: list[_StackUnit] = []
    for items in groups.values():
        items.sort(key=lambda p: (p.y1, p.x1))
        units.append(
            _StackUnit(
                items=tuple(items),
                x1=min(p.x1 for p in items),
                y1=min(p.y1 for p in items),
                x2=max(p.x2 for p in items),
                y2=max(p.y2 for p in items),
            )
        )
    return units


def _vertical_overlap_fraction(a_y1: float, a_y2: float, b_y1: float, b_y2: float) -> float:
    min_h = min(a_y2 - a_y1, b_y2 - b_y1)
    if min_h <= 0.0:
        return 0.0
    inter = max(0.0, min(a_y2, b_y2) - max(a_y1, b_y1))
    return inter / min_h


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(val, hi))


def _fast_median(vals: list[float]) -> float:
    """Fast pure-Python median for small lists without NumPy dispatch overhead."""
    n = len(vals)
    if n == 0:
        return 0.0
    s = sorted(vals)
    mid = n // 2
    if n & 1:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


def _theil_sen(xs: list[float], ys: list[float], min_dx: float = 1e-6) -> tuple[float, float]:
    """Robust Theil-Sen line fit ``y = a * x + b`` (pure Python for small n, vectorized large)."""
    n = len(xs)
    if n < 2:
        return 0.0, (ys[0] if n == 1 else 0.0)
    if n <= 16:
        slopes: list[float] = []
        for i in range(n):
            xi = xs[i]
            yi = ys[i]
            for j in range(i + 1, n):
                dx = xs[j] - xi
                if abs(dx) >= min_dx:
                    slopes.append((ys[j] - yi) / dx)
        if not slopes:
            return 0.0, _fast_median(ys)
        a = _fast_median(slopes)
        b = _fast_median([y - a * x for x, y in zip(xs, ys, strict=True)])
        return a, b

    x_arr = np.asarray(xs, dtype=np.float64)
    y_arr = np.asarray(ys, dtype=np.float64)
    iu, ju = np.triu_indices(n, k=1)
    dx_u = x_arr[ju] - x_arr[iu]
    dy_u = y_arr[ju] - y_arr[iu]
    mask = np.abs(dx_u) >= min_dx
    if not np.any(mask):
        return 0.0, float(np.median(y_arr))
    a = float(np.median(dy_u[mask] / dx_u[mask]))
    b = float(np.median(y_arr - a * x_arr))
    return a, b


@dataclass
class _BaselineTrack:
    """Incremental left-to-right track following one shelf tier's ``y2`` baseline."""

    units: list[_StackUnit]
    slope: float = 0.0
    intercept: float = 0.0
    recent_h: float = 0.0

    def update(self, max_slope: float, min_dx: float, trk: TrackingConfig) -> None:
        recent = self.units[-trk.window_units :]
        self.recent_h = _fast_median([u.height for u in recent[-trk.recent_h_units :]])
        if len(recent) == 1:
            self.slope = 0.0
            self.intercept = recent[0].y2
            return
        xs = [u.cx for u in recent]
        ys = [u.y2 for u in recent]
        if len(recent) == 2:
            dx = xs[1] - xs[0]
            if abs(dx) >= min_dx:
                self.slope = _clamp(
                    trk.two_point_slope_damping * (ys[1] - ys[0]) / dx, -max_slope, max_slope
                )
            else:
                self.slope = 0.0
            self.intercept = ys[-1] - self.slope * xs[-1]
        else:
            a, _ = _theil_sen(xs, ys, min_dx=min_dx)
            self.slope = _clamp(a, -max_slope, max_slope)
            self.intercept = _fast_median([y - self.slope * x for x, y in zip(xs, ys, strict=True)])

    def predict_y2(self, x: float) -> float:
        return self.slope * x + self.intercept

    @property
    def last(self) -> _StackUnit:
        return self.units[-1]


@dataclass
class _SlopedDraftRow:
    """Intermediate tier representation with its own per-tier baseline line ``y = a*x + b``."""

    boxes: list[BoundingBox]
    units: list[_StackUnit]
    slope: float
    intercept: float
    row_height: float
    orig_y1: float
    orig_y2: float
    deskew_x1: float
    deskew_x2: float
    deskew_cy: float
    is_inferred_empty: bool = False

    def baseline_y_at(self, x: float) -> float:
        return self.slope * x + self.intercept


def _extract_plank_anchors(units: list[_StackUnit], fm: FrontierMergeConfig) -> list[_StackUnit]:
    """Return bottom/front-layer units sitting on the shelf plank (exclude upper stacked layers)."""
    n = len(units)
    if n < 3:
        return units
    ordered = sorted(units, key=lambda u: u.x1)
    is_upper = [False] * n
    active: list[int] = []
    for i, u in enumerate(ordered):
        ux1 = u.x1
        ux2 = u.x2
        uw = ux2 - ux1
        uy2 = u.y2
        uh = u.height
        next_active: list[int] = []
        for k in active:
            v = ordered[k]
            if v.x2 <= ux1:
                continue
            next_active.append(k)
            ix = (ux2 if ux2 < v.x2 else v.x2) - ux1
            vw = v.x2 - v.x1
            min_w = uw if uw < vw else vw
            if min_w <= 0.0 or ix < fm.x_overlap_ratio * min_w:
                continue
            min_h = uh if uh < v.height else v.height
            thresh = fm.layer_h_ratio * min_h
            if v.y2 > uy2 + thresh:
                is_upper[i] = True
            elif uy2 > v.y2 + thresh:
                is_upper[k] = True
        next_active.append(i)
        active = next_active
    anchors = [ordered[i] for i in range(n) if not is_upper[i]]
    return anchors if len(anchors) >= 2 else units


def _extract_top_frontier(units: list[_StackUnit], fm: FrontierMergeConfig) -> list[_StackUnit]:
    """Return top-layer units of a tier (exclude lower units buried underneath another unit)."""
    n = len(units)
    if n < 3:
        return units
    ordered = sorted(units, key=lambda u: u.x1)
    is_lower = [False] * n
    active: list[int] = []
    for i, u in enumerate(ordered):
        ux1 = u.x1
        ux2 = u.x2
        uw = ux2 - ux1
        uy1 = u.y1
        uh = u.height
        next_active: list[int] = []
        for k in active:
            v = ordered[k]
            if v.x2 <= ux1:
                continue
            next_active.append(k)
            ix = (ux2 if ux2 < v.x2 else v.x2) - ux1
            vw = v.x2 - v.x1
            min_w = uw if uw < vw else vw
            if min_w <= 0.0 or ix < fm.x_overlap_ratio * min_w:
                continue
            min_h = uh if uh < v.height else v.height
            thresh = fm.layer_h_ratio * min_h
            if v.y1 < uy1 - thresh:
                is_lower[i] = True
            elif uy1 < v.y1 - thresh:
                is_lower[k] = True
        next_active.append(i)
        active = next_active
    top_units = [ordered[i] for i in range(n) if not is_lower[i]]
    return top_units if len(top_units) >= 2 else units


def _filter_bottom_unclipped(
    anchors: list[_StackUnit],
    image_height: float | None,
    border_eps: float,
) -> list[_StackUnit]:
    """Exclude units whose bottom edge is clipped at ``y = H`` so they do not flatten fits."""
    if image_height is None or border_eps <= 0.0:
        return anchors
    limit = float(image_height) - border_eps
    return [u for u in anchors if u.y2 < limit]


def _clip_line_x_to_canvas(
    a: float,
    b: float,
    x1: float,
    x2: float,
    image_width: float | None,
    image_height: float | None,
) -> tuple[float, float]:
    """Analytically clip ``y = a*x + b`` over ``[x1, x2]`` to the image canvas ``[0, W] x [0, H]``.

    Returns the visible horizontal interval ``(lo, hi)`` where ``0 <= a*x + b <= H``.
    Falls back to ``[x1, x2]`` clamped to ``[0, W]`` if the line misses the canvas entirely.
    """
    lo, hi = (x1, x2) if x1 <= x2 else (x2, x1)
    if image_width is not None:
        w_f = float(image_width)
        lo = _clamp(lo, 0.0, w_f)
        hi = _clamp(hi, 0.0, w_f)
    if image_height is None:
        return lo, hi

    h_f = float(image_height)
    if abs(a) > 1e-6:
        xa = -b / a
        xb = (h_f - b) / a
        x_y_lo, x_y_hi = (xa, xb) if xa <= xb else (xb, xa)
        c_lo = max(lo, x_y_lo)
        c_hi = min(hi, x_y_hi)
        if c_lo < c_hi:
            return c_lo, c_hi
    return lo, hi


def _clip_polygon_to_rect(
    poly: list[tuple[float, float]],
    width: float,
    height: float,
    fr: FramingConfig,
) -> list[tuple[float, float]]:
    """Clip a polygon to ``[0, width] x [0, height]`` via Sutherland-Hodgman (preserves angles)."""
    if not poly:
        return []

    def _clip_edge(
        pts: list[tuple[float, float]],
        inside_fn,
        intersect_fn,
    ) -> list[tuple[float, float]]:
        if not pts:
            return []
        out: list[tuple[float, float]] = []
        prev = pts[-1]
        prev_in = inside_fn(prev)
        for curr in pts:
            curr_in = inside_fn(curr)
            if curr_in:
                if not prev_in:
                    out.append(intersect_fn(prev, curr))
                out.append(curr)
            elif prev_in:
                out.append(intersect_fn(prev, curr))
            prev, prev_in = curr, curr_in
        return out

    def _ix_x(x_bound: float):
        def _fn(p1: tuple[float, float], p2: tuple[float, float]) -> tuple[float, float]:
            dx = p2[0] - p1[0]
            t = (x_bound - p1[0]) / dx if abs(dx) > 1e-9 else 0.0
            return (x_bound, p1[1] + t * (p2[1] - p1[1]))

        return _fn

    def _ix_y(y_bound: float):
        def _fn(p1: tuple[float, float], p2: tuple[float, float]) -> tuple[float, float]:
            dy = p2[1] - p1[1]
            t = (y_bound - p1[1]) / dy if abs(dy) > 1e-9 else 0.0
            return (p1[0] + t * (p2[0] - p1[0]), y_bound)

        return _fn

    eps = 1e-6
    clipped = list(poly)
    clipped = _clip_edge(clipped, lambda p: p[0] >= -eps, _ix_x(0.0))
    clipped = _clip_edge(clipped, lambda p: p[0] <= width + eps, _ix_x(width))
    clipped = _clip_edge(clipped, lambda p: p[1] >= -eps, _ix_y(0.0))
    clipped = _clip_edge(clipped, lambda p: p[1] <= height + eps, _ix_y(height))

    # Remove near-duplicate consecutive vertices
    dedup: list[tuple[float, float]] = []
    for pt in clipped:
        cx, cy = _clamp(pt[0], 0.0, width), _clamp(pt[1], 0.0, height)
        if not dedup or (abs(cx - dedup[-1][0]) > 1e-3 or abs(cy - dedup[-1][1]) > 1e-3):
            dedup.append((cx, cy))
    if (
        len(dedup) >= 2
        and abs(dedup[0][0] - dedup[-1][0]) <= 1e-3
        and abs(dedup[0][1] - dedup[-1][1]) <= 1e-3
    ):
        dedup.pop()

    # Prune near-collinear intermediate vertices (keeps clean 4–6 vertex clipped polygons)
    collinear_tol = max(
        fr.polygon_collinear_tol_px, fr.polygon_collinear_tol_ratio * max(width, height)
    )
    pruned = True
    while pruned and len(dedup) > 3:
        pruned = False
        m = len(dedup)
        for i in range(m):
            a = dedup[(i - 1) % m]
            b = dedup[i]
            c = dedup[(i + 1) % m]
            seg_len = math.hypot(c[0] - a[0], c[1] - a[1])
            if seg_len <= 1e-6:
                dedup.pop(i)
                pruned = True
                break
            perp = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / seg_len
            if perp <= collinear_tol:
                dedup.pop(i)
                pruned = True
                break
    return dedup


def _intersect_hv(a: float, b: float, u: float, v: float) -> tuple[float, float]:
    """Intersect horizontal-ish line ``y = a*x + b`` with vertical-ish line ``x = u*y + v``."""
    denom = 1.0 - a * u
    if abs(denom) < 1e-6:
        denom = 1e-6 if denom >= 0.0 else -1e-6
    x = (u * b + v) / denom
    y = a * x + b
    return x, y


def _fit_vertical_edge_lines(
    occupied: list[_SlopedDraftRow],
    fr: FramingConfig,
    *,
    image_height: float | None = None,
    border_eps: float = 0.0,
) -> tuple[float, float, float, float]:
    """Fit slightly-tilted left/right vertical boundaries ``x_L(y) = u_L*y + v_L`` and ``x_R(y)``.

    Excludes row endpoints whose baseline already exited the top/bottom image border so off-canvas
    exits (e.g. ``val_102`` bottom-left, ``val_120`` bottom-right) do not skew vertical edges.
    """
    all_left_pts: list[tuple[float, float]] = []
    all_right_pts: list[tuple[float, float]] = []
    fit_left_pts: list[tuple[float, float]] = []
    fit_right_pts: list[tuple[float, float]] = []

    for r in occupied:
        if not r.boxes:
            continue
        x1 = min(b.x1 for b in r.boxes)
        x2 = max(b.x2 for b in r.boxes)
        y_base_l = r.baseline_y_at(x1)
        y_base_r = r.baseline_y_at(x2)
        yl = y_base_l - 0.5 * r.row_height
        yr = y_base_r - 0.5 * r.row_height
        all_left_pts.append((yl, x1))
        all_right_pts.append((yr, x2))

        l_in_canvas = image_height is None or (border_eps < y_base_l < image_height - border_eps)
        r_in_canvas = image_height is None or (border_eps < y_base_r < image_height - border_eps)
        if len(r.boxes) >= fr.edge_fit_min_boxes and l_in_canvas:
            fit_left_pts.append((yl, x1))
        if len(r.boxes) >= fr.edge_fit_min_boxes and r_in_canvas:
            fit_right_pts.append((yr, x2))

    if not all_left_pts:
        return 0.0, 0.0, 0.0, 0.0

    max_u = math.tan(math.radians(fr.vertical_edge_max_deg))
    use_l = fit_left_pts if len(fit_left_pts) >= fr.edge_fit_min_points else all_left_pts
    use_r = fit_right_pts if len(fit_right_pts) >= fr.edge_fit_min_points else all_right_pts

    u_l, _ = _theil_sen([p[0] for p in use_l], [p[1] for p in use_l], min_dx=1.0)
    u_r, _ = _theil_sen([p[0] for p in use_r], [p[1] for p in use_r], min_dx=1.0)
    u_l = _clamp(u_l, -max_u, max_u)
    u_r = _clamp(u_r, -max_u, max_u)

    # Outer intercepts anchor to in-canvas endpoints (fallback to all if none)
    env_l = fit_left_pts if fit_left_pts else all_left_pts
    env_r = fit_right_pts if fit_right_pts else all_right_pts
    v_l = min(x1 - u_l * yl for yl, x1 in env_l)
    v_r = max(x2 - u_r * yr for yr, x2 in env_r)
    return u_l, v_l, u_r, v_r


def _frontier_clearance_ratios(
    upper: list[_StackUnit],
    lower: list[_StackUnit],
    fm: FrontierMergeConfig,
) -> list[float]:
    """Compute normalized vertical gaps between ``upper``'s bottom frontier and ``lower``'s top."""
    up_front = _extract_plank_anchors(upper, fm)
    lo_front = _extract_top_frontier(lower, fm)
    up_boxes = [max(u.items, key=lambda p: p.y2).box for u in up_front]
    lo_boxes = [min(v.items, key=lambda p: p.y1).box for v in lo_front]
    if not up_boxes or not lo_boxes:
        return []

    ratios: list[float] = []
    for ub in up_boxes:
        uw = ub.width
        best_r: float | None = None
        for lb in lo_boxes:
            ix = min(ub.x2, lb.x2) - max(ub.x1, lb.x1)
            min_w = min(uw, lb.width)
            if min_w <= 0.0 or ix < fm.x_overlap_ratio * min_w:
                continue
            r = (lb.y1 - ub.y2) / max(min(ub.height, lb.height), 1.0)
            if best_r is None or r < best_r:
                best_r = r
        if best_r is not None:
            ratios.append(best_r)
    return ratios


def _is_multi_column_stacked_pair(
    upper: list[_StackUnit],
    lower: list[_StackUnit],
    *,
    dy_base: float,
    pitch_ref: float,
    has_multi_pitch: bool,
    fm: FrontierMergeConfig,
) -> bool:
    """Return True when ``upper`` is stacked on / pushed deep behind ``lower`` on the same tier.

    Uses bottom-frontier vs top-frontier boxes so multi-layer merges (e.g. 4-high stacks on
    ``val_102``/``val_120``) are never diluted by upper boxes, while requiring multi-column
    consensus and sub-pitch guard so single clip-strips and thin-plank tiers (``val_269``) never
    over-merge.
    """
    ratios = _frontier_clearance_ratios(upper, lower, fm)
    ov_cnt = len(ratios)
    if ov_cnt < fm.min_columns:
        return False

    touch_cnt = sum(1 for r in ratios if fm.touch_min_ratio <= r <= fm.stacked_layer_v_gap_ratio)
    touch_frac = touch_cnt / ov_cnt
    med_r = _fast_median(ratios)

    pitch_ok = (
        (not has_multi_pitch)
        or (dy_base < fm.subpitch_ratio * pitch_ref)
        or (med_r <= fm.tight_med_ratio)
    )
    if (
        touch_cnt >= fm.min_columns
        and touch_frac >= fm.touch_frac
        and med_r <= fm.stacked_layer_v_gap_ratio + fm.med_ratio_slack
        and pitch_ok
    ):
        return True
    return bool(
        pitch_ref > 0.0
        and dy_base < fm.alt_dy_pitch_ratio * pitch_ref
        and med_r <= fm.alt_med_ratio
    )


def _fit_linear_top_edge(
    top_row: _SlopedDraftRow,
    *,
    m_lin: float,
    c_lin: float,
    x_mid: float,
    max_slope: float,
    border_eps: float,
    fr: FramingConfig,
) -> tuple[float, float]:
    """Estimate the perspective top envelope line ``y = a_top*x + b_top`` from the linear_y pencil.

    Solves ``y_{0,i} = (y_{1,i} - c*(x_i - x_mid)) / (1 + m*(x_i - x_mid))`` on unclipped R0 boxes
    (filtering ``y1 <= border_eps`` and near-singular denominators), selects a robust low percentile
    for ``y_top``, and evaluates ``a_top = m*y_top + c``.
    """
    y0_vals: list[float] = []
    for b in top_row.boxes:
        if b.y1 <= border_eps:
            continue
        dx = b.center[0] - x_mid
        denom = 1.0 + m_lin * dx
        if denom <= fr.top_edge_min_denom:
            continue
        y0_vals.append((b.y1 - c_lin * dx) / denom)

    base_mid = top_row.baseline_y_at(x_mid)
    fallback_y_top = base_mid - top_row.row_height
    if len(y0_vals) >= 5:
        y_top = float(np.percentile(y0_vals, fr.top_edge_percentile))
    elif len(y0_vals) >= 3:
        y_top = min(y0_vals)
    else:
        y_top = fallback_y_top

    if y_top >= base_mid - fr.top_edge_min_height_ratio * max(top_row.row_height, 1.0):
        y_top = fallback_y_top

    a_top = _clamp(m_lin * y_top + c_lin, -max_slope, max_slope)
    b_top = y_top - a_top * x_mid
    return a_top, b_top


def _fit_cross_tier_slope_model(
    clusters: list[list[_StackUnit]],
    *,
    x_mid: float,
    med_w: float,
    med_h: float,
    min_dx: float,
    cfg: PostprocessConfig,
    image_height: float | None = None,
    border_eps: float = 0.0,
) -> tuple[
    dict[int, tuple[float, float, float]],
    Literal["global_median", "linear_y"],
    float,
    float,
    float,
]:
    """Fit per-tier Theil-Sen slopes and cross-tier model (``linear_y`` / ``global_median``).

    Excludes bottom-border-clipped anchors (``y2 >= H - border_eps``) from slope fitting so
    clipped foreground boxes do not flatten bottom perspective tiers.
    """
    tl = cfg.stage1_rows.tilt
    fm = cfg.stage1_rows.frontier_merge
    valid: list[tuple[int, float, float, float]] = []
    for idx, cl in enumerate(clusters):
        anchors = _extract_plank_anchors(cl, fm)
        unclipped = _filter_bottom_unclipped(anchors, image_height, border_eps)
        if len(unclipped) < tl.min_boxes_per_row:
            continue
        xs = [u.cx for u in unclipped]
        if (max(xs) - min(xs)) < tl.min_span_width_mult * med_w:
            continue
        ys = [u.y2 for u in unclipped]
        a, b = _theil_sen(xs, ys, min_dx=min_dx)
        if abs(math.degrees(math.atan(a))) > tl.max_deg:
            continue
        valid.append((idx, a * x_mid + b, a, b))

    valid_map = {idx: (ym, a, b) for idx, ym, a, b in valid}
    if not valid:
        return valid_map, "global_median", 0.0, 0.0, 0.0

    slopes = [v[2] for v in valid]
    ymids = [v[1] for v in valid]
    a_med = _fast_median(slopes)
    a_med_db = 0.0 if abs(math.degrees(math.atan(a_med))) < tl.deadband_deg else a_med

    if tl.mode == "linear_y" and len(valid) >= tl.linear_min_tiers:
        m, c = _theil_sen(ymids, slopes, min_dx=max(tl.linear_min_dx_h_ratio * med_h, 1.0))
        y_lo, y_hi = min(ymids), max(ymids)
        spread_deg = abs(
            math.degrees(math.atan(m * y_hi + c)) - math.degrees(math.atan(m * y_lo + c))
        )
        err_med = sum(abs(s - a_med) for s in slopes) / len(slopes)
        err_lin = sum(abs(s - (m * ym + c)) for s, ym in zip(slopes, ymids, strict=True)) / len(
            slopes
        )
        improvement = (err_med - err_lin) / err_med if err_med > 1e-6 else 0.0
        if spread_deg >= tl.linear_min_spread_deg and improvement >= tl.linear_min_improvement:
            return valid_map, "linear_y", a_med, m, c

    return valid_map, "global_median", a_med_db, 0.0, a_med_db


def _infer_empty_tiers_sloped(
    occupied: list[_SlopedDraftRow],
    *,
    x_mid: float,
    pivot_x: float,
    pivot_y: float,
    cos_t: float,
    sin_t: float,
    image_height: float | None,
    cfg: PostprocessConfig,
) -> list[_SlopedDraftRow]:
    """Insert sandwiched empty middle tiers along estimated shelf-baseline pitches (ADR-0005)."""
    et = cfg.stage1_rows.empty_tiers
    if not et.infer_empty_tiers or len(occupied) < 2:
        return occupied

    heights = [r.row_height for r in occupied if r.row_height > 0.0]
    if not heights:
        return occupied
    global_med_h = _fast_median(heights)

    y_mids = [r.baseline_y_at(x_mid) for r in occupied]
    pitches = [
        y_mids[i + 1] - y_mids[i] for i in range(len(y_mids) - 1) if y_mids[i + 1] > y_mids[i]
    ]
    if len(pitches) >= 3:
        pitch_ref = float(np.percentile(pitches, et.pitch_percentile))
    elif len(pitches) == 2:
        pitch_ref = min(pitches)
    else:
        pitch_ref = et.fallback_pitch_h_ratio * global_med_h
    pitch_ref = max(pitch_ref, global_med_h)

    all_rows: list[_SlopedDraftRow] = []
    for i, r_top in enumerate(occupied):
        all_rows.append(r_top)
        if i == len(occupied) - 1:
            break

        r_bot = occupied[i + 1]
        y_top_base = r_top.baseline_y_at(x_mid)
        y_bot_base = r_bot.baseline_y_at(x_mid)
        y_bot_top = y_bot_base - r_bot.row_height
        delta_y = y_bot_top - y_top_base
        h_ref = max(
            0.5 * (r_top.row_height + r_bot.row_height), et.h_ref_floor_ratio * global_med_h
        )
        delta_c = y_bot_base - y_top_base

        if delta_y <= et.kv * h_ref or delta_c < et.min_pitch_ratio * pitch_ref:
            continue

        missing_count = min(et.max_per_gap, round(delta_c / pitch_ref) - 1)
        if missing_count < 1:
            continue
        slot_span = delta_y / missing_count
        if slot_span <= 1e-6:
            continue

        for s in range(missing_count):
            frac = (s + 1) / (missing_count + 1)
            slope_s = (1.0 - frac) * r_top.slope + frac * r_bot.slope
            sy1 = y_top_base + s * slot_span
            sy2 = y_top_base + (s + 1) * slot_span
            intercept_s = sy2 - slope_s * x_mid
            oy1, oy2 = sy1, sy2
            if image_height is not None:
                oy1 = _clamp(oy1, 0.0, float(image_height))
                oy2 = _clamp(oy2, 0.0, float(image_height))
            if oy2 <= oy1:
                continue
            _, d_cy = _to_deskewed(x_mid, 0.5 * (oy1 + oy2), pivot_x, pivot_y, cos_t, sin_t)
            all_rows.append(
                _SlopedDraftRow(
                    boxes=[],
                    units=[],
                    slope=slope_s,
                    intercept=intercept_s,
                    row_height=oy2 - oy1,
                    orig_y1=oy1,
                    orig_y2=oy2,
                    deskew_x1=min(r_top.deskew_x1, r_bot.deskew_x1),
                    deskew_x2=max(r_top.deskew_x2, r_bot.deskew_x2),
                    deskew_cy=d_cy,
                    is_inferred_empty=True,
                )
            )
    return all_rows


def _estimate_shelf_rows_y2_lines(
    boxes: list[BoundingBox],
    *,
    image_width: float | None,
    image_height: float | None,
    cfg: PostprocessConfig,
) -> ShelfGeometry:
    """Estimate K shelf tiers first, then fit per-tier ``y2`` baseline lines (Step 1A).

    Steps:
      1. Consolidate vertically stacked columns into atomic ``_StackUnit`` anchors.
      2. Left-to-right ``y2`` multi-track chaining (tilt- & perspective-agnostic).
      3. Two-pass collinear segment merging across interior gaps.
      4. Predict exact tier count ``K`` via physics-based vertical separation + periodic-pitch
         ghost-fragment filtering (preserving genuine sparse 1–2 box tiers).
      5. Fit per-tier Theil-Sen baseline lines with ``linear_y`` perspective model
         ``a(y) = m*y + c`` and automatic fallback to ``global_median``, plus outlier
         regularization and non-crossing monotonicity guard.
      6. Gravity tilted-band box assignment, intercept polish, optional empty-tier inference,
         and deskewed parallelogram / local horizontal framing.
    """
    rc = cfg.stage1_rows
    trk, cm, tc, fm = rc.tracking, rc.collinear_merge, rc.tier_cleanup, rc.frontier_merge
    tl, pf, fr = rc.tilt, rc.postfit_and_assign, rc.framing
    if image_width is not None and image_height is not None:
        pivot_x = 0.5 * float(image_width)
        pivot_y = 0.5 * float(image_height)
    else:
        pivot_x = float(np.mean([b.center[0] for b in boxes]))
        pivot_y = float(np.mean([b.center[1] for b in boxes]))

    raw_projected = _project_boxes(boxes, pivot_x, pivot_y, theta_rad=0.0)
    units = _build_stack_units(raw_projected, cfg)
    units.sort(key=lambda u: (u.cx, u.y2))

    med_w = _fast_median([p.width for u in units for p in u.items])
    med_h = _fast_median([u.height for u in units])
    x_min_all = min(u.x1 for u in units)
    x_max_all = max(u.x2 for u in units)
    shelf_span = max(x_max_all - x_min_all, 1.0)
    x_mid = 0.5 * (x_min_all + x_max_all)
    max_slope = math.tan(math.radians(tl.max_deg))
    min_dx = max(tl.min_dx_width_ratio * med_w, 1.0)
    border_eps = (
        max(tl.border_eps_min_px, tl.border_eps_h_ratio * float(image_height))
        if image_height is not None
        else 0.0
    )

    # Step 1: Left-to-right y2 multi-track chaining
    tracks: list[_BaselineTrack] = []
    tan_init = math.tan(math.radians(min(trk.init_cone_max_deg, tl.max_deg)))
    for u in units:
        best_idx = -1
        best_score = float("inf")
        uw = u.x2 - u.x1
        for idx, tr in enumerate(tracks):
            last = tr.last
            lw = last.x2 - last.x1
            ix = min(u.x2, last.x2) - max(u.x1, last.x1)
            min_w_pair = min(uw, lw)
            if min_w_pair > 0.0 and (ix / min_w_pair) >= trk.x_overlap_skip:
                continue
            dx = u.cx - last.cx
            if dx <= 0.0:
                continue
            local_w = max(med_w, 0.5 * (uw + lw))
            if dx > max(trk.max_dx_width_mult * local_w, trk.max_dx_span_ratio * shelf_span):
                continue

            pred_y2 = tr.predict_y2(u.cx)
            h_ref = 0.5 * (tr.recent_h + u.height)
            err = abs(u.y2 - pred_y2)
            if len(tr.units) <= 2:
                max_cone = (
                    trk.init_near_cone_h_ratio * h_ref
                    if dx <= trk.init_near_dx_mult * local_w
                    else trk.init_far_cone_h_ratio * h_ref
                )
                cone = min(max_cone, dx * tan_init)
                tol = max(trk.init_min_tol_h_ratio * h_ref, trk.init_base_h_ratio * h_ref + cone)
            else:
                tol = max(trk.steady_h_ratio * h_ref, trk.steady_med_h_ratio * med_h)

            ok = err <= tol or (
                dx <= trk.init_near_dx_mult * local_w
                and _vertical_overlap_fraction(last.y1, last.y2, u.y1, u.y2) >= trk.near_v_overlap
                and err <= trk.near_err_h_ratio * h_ref
            )
            if not ok:
                continue
            score = (err / max(h_ref, 1.0)) + trk.dx_score_weight * (dx / max(local_w, 1.0))
            if score < best_score:
                best_score = score
                best_idx = idx

        if best_idx >= 0:
            tracks[best_idx].units.append(u)
            tracks[best_idx].update(max_slope, min_dx, trk)
        else:
            tracks.append(_BaselineTrack(units=[u], slope=0.0, intercept=u.y2, recent_h=u.height))

    clusters: list[list[_StackUnit]] = [tr.units for tr in tracks]

    # Step 2: Fast 2-pass collinear segment merging across large gaps
    for _pass in range(cm.passes):
        valid_map, mode_used, a_med, m_lin, c_lin = _fit_cross_tier_slope_model(
            clusters,
            x_mid=x_mid,
            med_w=med_w,
            med_h=med_h,
            min_dx=min_dx,
            cfg=cfg,
            image_height=image_height,
            border_eps=border_eps,
        )

        def _prior_s(
            y: float,
            *,
            _mode: str = mode_used,
            _m: float = m_lin,
            _c: float = c_lin,
            _amed: float = a_med,
        ) -> float:
            s = (_m * y + _c) if _mode == "linear_y" else _amed
            return _clamp(s, -max_slope, max_slope)

        def _cl_stats(
            cl: list[_StackUnit],
            v_entry: tuple[float, float, float] | None,
            *,
            _prior=_prior_s,
        ):
            xs = [u.cx for u in cl]
            ys = [u.y2 for u in cl]
            if v_entry is not None:
                ym, a_raw, _ = v_entry
                a_ref = _prior(ym)
                slope = (
                    a_raw
                    if abs(math.degrees(math.atan(a_raw)) - math.degrees(math.atan(a_ref)))
                    <= tl.outlier_deg
                    else a_ref
                )
            else:
                slope = _prior(_fast_median(ys))
            intercept = _fast_median([y - slope * x for x, y in zip(xs, ys, strict=True)])
            h_med = _fast_median([u.height for u in cl])
            return (
                slope,
                intercept,
                h_med,
                min(u.x1 for u in cl),
                max(u.x2 for u in cl),
                xs,
                ys,
            )

        stats = [_cl_stats(cl, valid_map.get(i)) for i, cl in enumerate(clusters)]
        merged_any = False
        while len(clusters) > 1:
            best_pair: tuple[int, int] | None = None
            best_err = float("inf")
            m_len = len(clusters)
            for i in range(m_len):
                ai, bi, hi, xi1, xi2, xsi, ysi = stats[i]
                for j in range(i + 1, m_len):
                    aj, bj, hj, xj1, xj2, xsj, ysj = stats[j]
                    ix = max(0.0, min(xi2, xj2) - max(xi1, xj1))
                    min_span = min(xi2 - xi1, xj2 - xj1)
                    h_ref = 0.5 * (hi + hj)

                    err_ij = _fast_median(
                        [abs(y - (ai * x + bi)) for x, y in zip(xsj, ysj, strict=True)]
                    )
                    err_ji = _fast_median(
                        [abs(y - (aj * x + bj)) for x, y in zip(xsi, ysi, strict=True)]
                    )
                    if len(xsi) >= cm.reliable_min_units and len(xsj) < cm.reliable_min_units:
                        err = err_ij
                    elif len(xsj) >= cm.reliable_min_units and len(xsi) < cm.reliable_min_units:
                        err = err_ji
                    else:
                        err = 0.5 * (err_ij + err_ji)

                    if min_span > 0.0 and (ix / min_span) >= cm.x_overlap_ratio:
                        if err > cm.overlap_err_h_ratio * h_ref:
                            continue
                    else:
                        if err > cm.disjoint_err_h_ratio * h_ref:
                            continue
                    ne = err / max(h_ref, 1.0)
                    if ne < best_err:
                        best_err = ne
                        best_pair = (i, j)

            if best_pair is None:
                break
            i, j = best_pair
            clusters[i] = sorted(clusters[i] + clusters[j], key=lambda u: (u.cx, u.y2))
            clusters.pop(j)
            v_new = None
            if len(clusters[i]) >= tl.min_boxes_per_row:
                xs_n = [u.cx for u in clusters[i]]
                if (max(xs_n) - min(xs_n)) >= tl.min_span_width_mult * med_w:
                    ys_n = [u.y2 for u in clusters[i]]
                    an, bn = _theil_sen(xs_n, ys_n, min_dx=min_dx)
                    if abs(math.degrees(math.atan(an))) <= tl.max_deg:
                        v_new = (an * x_mid + bn, an, bn)
            stats[i] = _cl_stats(clusters[i], v_new)
            stats.pop(j)
            merged_any = True
        if not merged_any:
            break

    # Step 3: Predict exact tier count K (physics-based vertical separation + ghost filtering)
    valid_map, mode_used, a_med, m_lin, c_lin = _fit_cross_tier_slope_model(
        clusters,
        x_mid=x_mid,
        med_w=med_w,
        med_h=med_h,
        min_dx=min_dx,
        cfg=cfg,
        image_height=image_height,
        border_eps=border_eps,
    )

    def _prior_s_k(y: float) -> float:
        s = (m_lin * y + c_lin) if mode_used == "linear_y" else a_med
        return _clamp(s, -max_slope, max_slope)

    def _cl_meta(cl: list[_StackUnit]) -> tuple[float, float, float, float, float]:
        """Return ``(slope, intercept, y_mid, med_h, med_cx)`` using unclipped plank anchors."""
        anchors = _extract_plank_anchors(cl, fm)
        unclipped = _filter_bottom_unclipped(anchors, image_height, border_eps)
        fit_u = unclipped if len(unclipped) >= 2 else anchors
        xs = [u.cx for u in fit_u]
        ys = [u.y2 for u in fit_u]
        s = _prior_s_k(_fast_median(ys))
        b = _fast_median([y - s * x for x, y in zip(xs, ys, strict=True)])
        return s, b, s * x_mid + b, _fast_median([u.height for u in cl]), _fast_median(xs)

    # 3a. Merge vertically overlapping / impossibly close sub-tiers
    changed = True
    while changed and len(clusters) > 1:
        changed = False
        metas = [_cl_meta(cl) for cl in clusters]
        order = sorted(range(len(clusters)), key=lambda i: metas[i][2])
        clusters = [clusters[i] for i in order]
        metas = [metas[i] for i in order]

        merged_cl: list[list[_StackUnit]] = [clusters[0]]
        merged_mt: list[tuple[float, float, float, float, float]] = [metas[0]]
        for nxt, nxt_m in zip(clusters[1:], metas[1:], strict=True):
            cur = merged_cl[-1]
            cur_m = merged_mt[-1]
            x_eval = 0.5 * (cur_m[4] + nxt_m[4])
            c_y2 = cur_m[0] * x_eval + cur_m[1]
            c_h = cur_m[3]
            n_y2 = nxt_m[0] * x_eval + nxt_m[1]
            n_h = nxt_m[3]
            dy_base = n_y2 - c_y2
            v_ov = _vertical_overlap_fraction(c_y2 - c_h, c_y2, n_y2 - n_h, n_y2)

            h_pair = 0.5 * (c_h + n_h)
            too_close = dy_base < tc.subtier_dy_h_ratio * n_h or (
                dy_base < tc.subtier_pair_dy_h_ratio * h_pair and v_ov >= tc.subtier_pair_v_overlap
            )
            heavy_overlap = v_ov >= tc.subtier_heavy_v_overlap and dy_base < (
                tc.subtier_heavy_dy_h_ratio * max(c_h, n_h)
            )
            if too_close or heavy_overlap:
                combined = sorted(cur + nxt, key=lambda u: (u.cx, u.y2))
                merged_cl[-1] = combined
                merged_mt[-1] = _cl_meta(combined)
                changed = True
            else:
                merged_cl.append(nxt)
                merged_mt.append(nxt_m)
        clusters = merged_cl

    # 3b. Filter sandwiched small ghost/back-row fragments using periodic shelf pitch
    metas = [_cl_meta(cl) for cl in clusters]
    order = sorted(range(len(clusters)), key=lambda i: metas[i][2])
    clusters = [clusters[i] for i in order]
    metas = [metas[i] for i in order]

    strong_indices = [i for i, cl in enumerate(clusters) if len(cl) >= tc.ghost_min_strong_units]
    if len(strong_indices) >= 2:
        strong_ymids = [metas[i][2] for i in strong_indices]
        pitches = [
            strong_ymids[i + 1] - strong_ymids[i]
            for i in range(len(strong_ymids) - 1)
            if strong_ymids[i + 1] > strong_ymids[i]
        ]
        pitch_ref = (
            float(np.percentile(pitches, tc.ghost_pitch_percentile))
            if len(pitches) >= 3
            else (_fast_median(pitches) if pitches else tc.fallback_pitch_h_ratio * med_h)
        )
        pitch_ref = max(pitch_ref, med_h)

        kept: list[list[_StackUnit]] = []
        for idx, cl in enumerate(clusters):
            cl_span = (max(u.x2 for u in cl) - min(u.x1 for u in cl)) / shelf_span
            is_weak = len(cl) < tc.ghost_min_strong_units or (
                len(cl) <= tc.ghost_weak_max_units and cl_span < tc.ghost_weak_max_span_ratio
            )
            if not is_weak:
                kept.append(cl)
                continue
            ym = metas[idx][2]
            cl_h = metas[idx][3]
            above = [s_y for s_y in strong_ymids if s_y < ym - 1e-3]
            below = [s_y for s_y in strong_ymids if s_y > ym + 1e-3]
            if above and below:
                if (below[0] - above[-1]) < tc.ghost_sandwich_pitch_ratio * pitch_ref:
                    continue
                if (ym - above[-1]) < tc.ghost_neighbor_h_ratio * cl_h or (
                    below[0] - ym
                ) < tc.ghost_neighbor_h_ratio * cl_h:
                    continue
                kept.append(cl)
            elif below:
                if (below[0] - ym) >= max(
                    tc.ghost_top_h_ratio * cl_h, tc.ghost_top_pitch_ratio * pitch_ref
                ):
                    below_cl = clusters[strong_indices[strong_ymids.index(below[0])]]
                    touching = any(
                        min(u.x2, b.x2) - max(u.x1, b.x1)
                        > tc.ghost_touch_x_overlap * min(u.x2 - u.x1, b.x2 - b.x1)
                        and (b.y1 - u.y2) < tc.ghost_touch_v_gap * min(u.height, b.height)
                        for u in cl
                        for b in below_cl
                    )
                    if not touching:
                        kept.append(cl)
            elif above:
                if (ym - above[-1]) >= max(
                    tc.ghost_bottom_h_ratio * cl_h, tc.ghost_bottom_pitch_ratio * pitch_ref
                ):
                    kept.append(cl)
            else:
                kept.append(cl)
        if kept:
            clusters = kept

    # 3c. Multi-column stacked / deep-layer group merge (prevents single-column clip-strip bridges)
    if cfg.stage1_stack_consolidation.consolidate_stacked_boxes and len(clusters) > 1:
        changed = True
        while changed and len(clusters) > 1:
            changed = False
            metas = [_cl_meta(cl) for cl in clusters]
            order = sorted(range(len(clusters)), key=lambda i: metas[i][2])
            clusters = [clusters[i] for i in order]
            metas = [metas[i] for i in order]

            pitches_c = [
                metas[i + 1][2] - metas[i][2]
                for i in range(len(metas) - 1)
                if metas[i + 1][2] > metas[i][2]
            ]
            p_ref_c = (
                float(np.percentile(pitches_c, fm.pitch_percentile))
                if len(pitches_c) >= 3
                else (_fast_median(pitches_c) if pitches_c else fm.fallback_pitch_h_ratio * med_h)
            )
            p_ref_c = max(p_ref_c, med_h)
            has_multi_pitch = len(pitches_c) >= 3

            merged_cl = [clusters[0]]
            merged_mt = [metas[0]]
            for nxt, nxt_m in zip(clusters[1:], metas[1:], strict=True):
                cur = merged_cl[-1]
                cur_m = merged_mt[-1]
                dy_base = nxt_m[2] - cur_m[2]
                if _is_multi_column_stacked_pair(
                    cur,
                    nxt,
                    dy_base=dy_base,
                    pitch_ref=p_ref_c,
                    has_multi_pitch=has_multi_pitch,
                    fm=fm,
                ):
                    combined = sorted(cur + nxt, key=lambda u: (u.cx, u.y2))
                    merged_cl[-1] = combined
                    merged_mt[-1] = _cl_meta(combined)
                    changed = True
                else:
                    merged_cl.append(nxt)
                    merged_mt.append(nxt_m)
            clusters = merged_cl

    # Step 4: Final per-tier Theil-Sen fit + linear_y / global_median + post-fit verification
    x_check_lo = 0.0 if image_width is not None else x_min_all
    x_check_hi = float(image_width) if image_width is not None else x_max_all

    def _fit_all_tier_lines(
        cl_list: list[list[_StackUnit]],
    ) -> tuple[
        list[list[_StackUnit]],
        list[tuple[float, float, float]],
        dict[int, tuple[float, float, float]],
        Literal["global_median", "linear_y"],
        float,
        float,
        float,
    ]:
        # Sort clusters top-to-bottom by baseline at x_mid
        _pre_valid, pre_mode, pre_amed, pre_m, pre_c = _fit_cross_tier_slope_model(
            cl_list,
            x_mid=x_mid,
            med_w=med_w,
            med_h=med_h,
            min_dx=min_dx,
            cfg=cfg,
            image_height=image_height,
            border_eps=border_eps,
        )

        def _sort_ym(cl: list[_StackUnit]) -> float:
            anc = _extract_plank_anchors(cl, fm)
            uncl = _filter_bottom_unclipped(anc, image_height, border_eps)
            fu = uncl if len(uncl) >= 2 else anc
            xs_l = [u.cx for u in fu]
            ys_l = [u.y2 for u in fu]
            ym0 = _fast_median(ys_l)
            s0 = _clamp(
                (pre_m * ym0 + pre_c) if pre_mode == "linear_y" else pre_amed,
                -max_slope,
                max_slope,
            )
            return _fast_median([y - s0 * x for x, y in zip(xs_l, ys_l, strict=True)]) + s0 * x_mid

        cl_sorted = sorted(cl_list, key=_sort_ym)
        v_map, m_used, a_m, m_l, c_l = _fit_cross_tier_slope_model(
            cl_sorted,
            x_mid=x_mid,
            med_w=med_w,
            med_h=med_h,
            min_dx=min_dx,
            cfg=cfg,
            image_height=image_height,
            border_eps=border_eps,
        )

        lines_out: list[tuple[float, float, float]] = []
        fit_anchors_list: list[list[_StackUnit]] = []
        for idx, cl in enumerate(cl_sorted):
            anc = _extract_plank_anchors(cl, fm)
            uncl = _filter_bottom_unclipped(anc, image_height, border_eps)
            fu = uncl if len(uncl) >= 2 else anc
            fit_anchors_list.append(fu)
            xs_l = [u.cx for u in fu]
            ys_l = [u.y2 for u in fu]
            h_k = _fast_median([u.height for u in cl])
            ym_init = v_map[idx][0] if idx in v_map else _fast_median(ys_l)
            a_ref = _clamp(
                (m_l * ym_init + c_l) if m_used == "linear_y" else a_m,
                -max_slope,
                max_slope,
            )

            if idx in v_map and m_used == "linear_y":
                _, a_raw, _ = v_map[idx]
                diff_deg = abs(math.degrees(math.atan(a_raw)) - math.degrees(math.atan(a_ref)))
                span_ratio = (max(xs_l) - min(xs_l)) / shelf_span
                if diff_deg <= tl.outlier_deg and span_ratio >= tl.blend_min_span_ratio:
                    w_blend = min(tl.blend_max_weight, span_ratio)
                    a_k = w_blend * a_raw + (1.0 - w_blend) * a_ref
                else:
                    a_k = a_ref
            else:
                a_k = a_ref

            b_k = _fast_median([y - a_k * x for x, y in zip(xs_l, ys_l, strict=True)])
            lines_out.append((a_k, b_k, h_k))

        # Guard 1: Perspective slope monotonicity & non-crossing across [x_check_lo, x_check_hi]
        for k in range(len(lines_out)):
            ak, bk, hk = lines_out[k]
            violates = False
            if k > 0:
                ap, bp, _ = lines_out[k - 1]
                if (ak * x_check_lo + bk) <= (ap * x_check_lo + bp) or (ak * x_check_hi + bk) <= (
                    ap * x_check_hi + bp
                ):
                    violates = True
                if m_used == "linear_y" and (
                    (m_l < -1e-7 and ak > ap + 1e-5) or (m_l > 1e-7 and ak < ap - 1e-5)
                ):
                    violates = True
            if k + 1 < len(lines_out):
                an, bn, _ = lines_out[k + 1]
                if (ak * x_check_lo + bk) >= (an * x_check_lo + bn) or (ak * x_check_hi + bk) >= (
                    an * x_check_hi + bn
                ):
                    violates = True
                if m_used == "linear_y" and (
                    (m_l < -1e-7 and ak < an - 1e-5) or (m_l > 1e-7 and ak > an + 1e-5)
                ):
                    violates = True
            if violates:
                ym_k = ak * x_mid + bk
                a_ref = _clamp(
                    (m_l * ym_k + c_l) if m_used == "linear_y" else a_m,
                    -max_slope,
                    max_slope,
                )
                fu = fit_anchors_list[k]
                lines_out[k] = (
                    a_ref,
                    _fast_median([u.y2 - a_ref * u.cx for u in fu]),
                    hk,
                )

        return cl_sorted, lines_out, v_map, m_used, a_m, m_l, c_l

    # Step 4b: Conditional post-fit pairwise verification (re-estimates linear_y if any pair merges)
    clusters, tier_lines, valid_map, mode_used, a_med, m_lin, c_lin = _fit_all_tier_lines(clusters)

    # First absorb any predominantly bottom-clipped cluster sitting in an unclipped tier's
    # off-canvas exited zone (y = H), where no lower physical tier can possibly be visible.
    if image_height is not None and border_eps > 0.0:
        while len(clusters) >= 2:
            absorb_pair: tuple[int, int] | None = None
            for i, cl in enumerate(clusters):
                anc_i = _extract_plank_anchors(cl, fm)
                if not anc_i:
                    continue
                uncl_i = _filter_bottom_unclipped(anc_i, image_height, border_eps)
                if len(uncl_i) > pf.clipped_unclipped_max_ratio * len(anc_i):
                    continue
                for j in range(len(clusters) - 1, -1, -1):
                    if j == i:
                        continue
                    anc_j = _extract_plank_anchors(clusters[j], fm)
                    if len(_filter_bottom_unclipped(anc_j, image_height, border_eps)) < 2:
                        continue
                    aj, bj, _ = tier_lines[j]
                    off_cnt = sum(
                        1
                        for u in anc_i
                        if (aj * u.cx + bj)
                        >= image_height - pf.offcanvas_h_ratio * max(u.height, med_h)
                    )
                    if off_cnt >= pf.offcanvas_min_frac * len(anc_i):
                        absorb_pair = (j, i)
                        break
                if absorb_pair is not None:
                    break
            if absorb_pair is None:
                break
            dst_idx, src_idx = absorb_pair
            clusters[dst_idx] = sorted(
                clusters[dst_idx] + clusters[src_idx], key=lambda u: (u.cx, u.y2)
            )
            clusters.pop(src_idx)
            clusters, tier_lines, valid_map, mode_used, a_med, m_lin, c_lin = _fit_all_tier_lines(
                clusters
            )

    while len(clusters) >= 3:
        ymids_v = [ak * x_mid + bk for ak, bk, _ in tier_lines]
        dys_v = [ymids_v[i + 1] - ymids_v[i] for i in range(len(ymids_v) - 1)]
        p_med_v = max(_fast_median([d for d in dys_v if d > 0.0]) if dys_v else med_h, med_h)

        merge_idx: int | None = None
        for k in range(len(clusters) - 1):
            a1, b1, _ = tier_lines[k]
            a2, b2, _ = tier_lines[k + 1]
            crosses = (a2 * x_check_lo + b2) <= (a1 * x_check_lo + b1) or (
                a2 * x_check_hi + b2
            ) <= (a1 * x_check_hi + b1)
            wrong_convergence = False
            if mode_used == "linear_y" and k in valid_map and (k + 1) in valid_map:
                a_raw1 = valid_map[k][1]
                a_raw2 = valid_map[k + 1][1]
                if (a_raw2 - a_raw1) * m_lin < -1e-5:
                    wrong_convergence = True

            small_dy = dys_v[k] < pf.small_dy_pitch_ratio * p_med_v
            if not (crosses or small_dy):
                continue

            # Never merge solely for small_dy (protects staggered multi-bay shelves like val_171).
            # Require crossing/wrong-side convergence OR strong x-overlap + vertical frontier touch.
            should_merge = crosses or (small_dy and wrong_convergence)
            if not should_merge and small_dy:
                c1, c2 = clusters[k], clusters[k + 1]
                x1_lo, x1_hi = min(u.x1 for u in c1), max(u.x2 for u in c1)
                x2_lo, x2_hi = min(u.x1 for u in c2), max(u.x2 for u in c2)
                min_sp = min(x1_hi - x1_lo, x2_hi - x2_lo)
                x_ov = max(0.0, min(x1_hi, x2_hi) - max(x1_lo, x2_lo))
                if min_sp > 0.0 and (x_ov / min_sp) >= pf.x_overlap_ratio:
                    f_ratios = _frontier_clearance_ratios(c1, c2, fm)
                    if len(f_ratios) >= pf.frontier_min_pairs:
                        p25_r = float(np.percentile(f_ratios, pf.frontier_percentile))
                        med_r = _fast_median(f_ratios)
                        if p25_r <= pf.frontier_p25_max and med_r <= pf.frontier_med_max:
                            should_merge = True

            if should_merge:
                merge_idx = k
                break

        if merge_idx is None:
            break
        clusters[merge_idx] = sorted(
            clusters[merge_idx] + clusters[merge_idx + 1], key=lambda u: (u.cx, u.y2)
        )
        clusters.pop(merge_idx + 1)
        clusters, tier_lines, valid_map, mode_used, a_med, m_lin, c_lin = _fit_all_tier_lines(
            clusters
        )

    # Step 5: Gravity tilted-band assignment of ALL stack units to the K tiers
    def _assign_units(lines: list[tuple[float, float, float]]) -> list[list[_StackUnit]]:
        kc = len(lines)
        out: list[list[_StackUnit]] = [[] for _ in range(kc)]
        for u in units:
            cx = u.cx
            ls = [ak * cx + bk for ak, bk, _ in lines]
            chosen = kc - 1
            for k in range(kc):
                hk = lines[k][2]
                pitch_below = (ls[k + 1] - ls[k]) if (k + 1 < kc) else max(hk, med_h)
                tol_below = min(
                    pf.assign_tol_h_ratio * hk, pf.assign_tol_pitch_ratio * max(pitch_below, 1.0)
                )
                straddles_plank = (
                    k + 1 < kc
                    and u.y1 < ls[k]
                    and (u.y2 - ls[k]) < pf.assign_straddle_pitch_ratio * max(pitch_below, 1.0)
                )
                if u.y2 <= ls[k] + tol_below or straddles_plank:
                    chosen = k
                    break
            if chosen > 0 and u.cy < ls[chosen - 1]:
                chosen -= 1
            out[chosen].append(u)
        return out

    assigned = _assign_units(tier_lines)

    # Step 5b: Post-assignment dissolution of sandwiched ghost tiers (e.g. val_127 R4, val_308 R2)
    while len(tier_lines) >= 3:
        non_empty = [k for k in range(len(tier_lines)) if assigned[k]]
        if len(non_empty) < len(tier_lines):
            tier_lines = [tier_lines[k] for k in non_empty]
            assigned = _assign_units(tier_lines)
            continue
        ymids_a = [ak * x_mid + bk for ak, bk, _ in tier_lines]
        pitches_a = [
            ymids_a[i + 1] - ymids_a[i]
            for i in range(len(ymids_a) - 1)
            if ymids_a[i + 1] > ymids_a[i]
        ]
        p_ref_a = max(
            _fast_median(pitches_a) if pitches_a else pf.fallback_pitch_h_ratio * med_h, med_h
        )
        drop_idx: int | None = None
        for k in range(1, len(tier_lines) - 1):
            box_cnt = sum(len(u.items) for u in assigned[k])
            if (
                box_cnt <= pf.dissolve_max_boxes
                and (ymids_a[k + 1] - ymids_a[k - 1]) < pf.dissolve_pitch_ratio * p_ref_a
            ):
                drop_idx = k
                break
        if drop_idx is None:
            break
        tier_lines.pop(drop_idx)
        assigned = _assign_units(tier_lines)

    # Deskewed frame using global median tilt (used for roll-only global_median parallelogram)
    theta_med_rad = math.atan(a_med)
    cos_t = math.cos(theta_med_rad)
    sin_t = math.sin(theta_med_rad)
    deskewed_all = _project_boxes(boxes, pivot_x, pivot_y, theta_rad=theta_med_rad)
    shelf_x1_p = min(p.x1 for p in deskewed_all)
    shelf_x2_p = max(p.x2 for p in deskewed_all)
    shelf_y1_p = min(p.y1 for p in deskewed_all)
    shelf_y2_p = max(p.y2 for p in deskewed_all)

    # Polish intercept on unclipped plank anchors and build occupied draft rows
    occupied: list[_SlopedDraftRow] = []
    for k in range(len(tier_lines)):
        tier_units = assigned[k]
        if not tier_units:
            continue
        ak, bk, hk = tier_lines[k]
        plank_u = _extract_plank_anchors(tier_units, fm)
        uncl_u = _filter_bottom_unclipped(plank_u, image_height, border_eps)
        polish_pool = uncl_u if len(uncl_u) >= 2 else plank_u
        dists = [abs(u.y2 - (ak * u.cx + bk)) for u in polish_pool]
        base_u = [
            u
            for u, d in zip(polish_pool, dists, strict=True)
            if d <= pf.polish_inlier_h_ratio * max(hk, med_h)
        ]
        if not base_u:
            base_u = polish_pool
        bk_new = _fast_median([u.y2 - ak * u.cx for u in base_u])
        # Effective vertical height above shelf plank (captures multi-layer merged stacks cleanly)
        eff_heights = [max(u.height, (ak * u.cx + bk_new) - u.y1) for u in tier_units]
        hk_new = (
            float(np.percentile(eff_heights, pf.row_height_percentile))
            if len(eff_heights) >= 4
            else _fast_median(eff_heights)
        )

        row_boxes = sorted(
            [p.box for u in tier_units for p in u.items],
            key=lambda b: (b.x1, b.x2),
        )
        row_x_mid = 0.5 * (min(b.x1 for b in row_boxes) + max(b.x2 for b in row_boxes))
        base_mid = ak * row_x_mid + bk_new
        orig_y2 = base_mid
        orig_y1 = base_mid - hk_new
        if image_height is not None:
            orig_y1 = _clamp(orig_y1, 0.0, float(image_height))
            orig_y2 = _clamp(orig_y2, 0.0, float(image_height))
        if orig_y2 <= orig_y1:
            orig_y1 = min(b.y1 for b in row_boxes)
            orig_y2 = max(b.y2 for b in row_boxes)
            if image_height is not None:
                orig_y1 = _clamp(orig_y1, 0.0, float(image_height))
                orig_y2 = _clamp(orig_y2, 0.0, float(image_height))

        row_proj = _project_boxes(row_boxes, pivot_x, pivot_y, theta_rad=theta_med_rad)
        _, d_cy = _to_deskewed(row_x_mid, 0.5 * (orig_y1 + orig_y2), pivot_x, pivot_y, cos_t, sin_t)
        occupied.append(
            _SlopedDraftRow(
                boxes=row_boxes,
                units=tier_units,
                slope=ak,
                intercept=bk_new,
                row_height=max(hk_new, orig_y2 - orig_y1),
                orig_y1=orig_y1,
                orig_y2=orig_y2,
                deskew_x1=min(p.x1 for p in row_proj),
                deskew_x2=max(p.x2 for p in row_proj),
                deskew_cy=d_cy,
                is_inferred_empty=False,
            )
        )

    # Step 6: Optional sandwiched empty middle-tier inference
    draft_rows = _infer_empty_tiers_sloped(
        occupied=occupied,
        x_mid=x_mid,
        pivot_x=pivot_x,
        pivot_y=pivot_y,
        cos_t=cos_t,
        sin_t=sin_t,
        image_height=image_height,
        cfg=cfg,
    )

    # Step 7: Fit vertical boundaries (trapezoid in linear_y, parallelogram in global_median)
    use_trapezoid = mode_used == "linear_y" and len(occupied) >= 2
    if use_trapezoid:
        u_l, v_l_outer, u_r, v_r_outer = _fit_vertical_edge_lines(
            occupied,
            fr,
            image_height=image_height,
            border_eps=border_eps,
        )
        left_edge_deg = round(math.degrees(math.atan(u_l)), 2)
        right_edge_deg = round(math.degrees(math.atan(u_r)), 2)
    else:
        u_l = u_r = v_l_outer = v_r_outer = 0.0
        left_edge_deg = right_edge_deg = round(-math.degrees(theta_med_rad), 2)

    regions: list[RowRegion] = []
    for idx, draft in enumerate(draft_rows):
        own_x1 = min(b.x1 for b in draft.boxes) if draft.boxes else None
        own_x2 = max(b.x2 for b in draft.boxes) if draft.boxes else None
        row_cy_img = draft.baseline_y_at(x_mid) - 0.5 * draft.row_height

        if fr.shelf_bound_mode == "image_width" and image_width is not None:
            row_x1, row_x2 = 0.0, float(image_width)
        elif fr.shelf_bound_mode == "row_extent" and own_x1 is not None and own_x2 is not None:
            row_x1, row_x2 = own_x1, own_x2
        elif use_trapezoid:
            if fr.shelf_bound_mode == "neighbor_median" and len(draft_rows) >= 3:
                lo = max(0, idx - 1)
                hi = min(len(draft_rows), idx + 2)
                nbrs = [
                    draft_rows[m]
                    for m in range(lo, hi)
                    if (len(draft_rows[m].boxes) >= fr.edge_min_neighbor_boxes or m == idx)
                    and draft_rows[m].boxes
                ]
                if nbrs:
                    v_ls = [
                        min(b.x1 for b in r.boxes)
                        - u_l * (r.baseline_y_at(min(b.x1 for b in r.boxes)) - 0.5 * r.row_height)
                        for r in nbrs
                    ]
                    v_rs = [
                        max(b.x2 for b in r.boxes)
                        - u_r * (r.baseline_y_at(max(b.x2 for b in r.boxes)) - 0.5 * r.row_height)
                        for r in nbrs
                    ]
                    row_x1 = u_l * row_cy_img + _fast_median(v_ls)
                    row_x2 = u_r * row_cy_img + _fast_median(v_rs)
                else:
                    row_x1 = u_l * row_cy_img + v_l_outer
                    row_x2 = u_r * row_cy_img + v_r_outer
            else:
                row_x1 = u_l * row_cy_img + v_l_outer
                row_x2 = u_r * row_cy_img + v_r_outer
        elif fr.shelf_bound_mode == "neighbor_median" and len(draft_rows) >= 3:
            lo = max(0, idx - 1)
            hi = min(len(draft_rows), idx + 2)
            nbrs = [
                draft_rows[m]
                for m in range(lo, hi)
                if len(draft_rows[m].boxes) >= fr.edge_min_neighbor_boxes or m == idx
            ]
            win_x1 = _fast_median([r.deskew_x1 for r in nbrs])
            win_x2 = _fast_median([r.deskew_x2 for r in nbrs])
            eff_x1_p = min(win_x1, draft.deskew_x1) if draft.boxes else win_x1
            eff_x2_p = max(win_x2, draft.deskew_x2) if draft.boxes else win_x2
            left_x, _ = _from_deskewed(eff_x1_p, draft.deskew_cy, pivot_x, pivot_y, cos_t, sin_t)
            right_x, _ = _from_deskewed(eff_x2_p, draft.deskew_cy, pivot_x, pivot_y, cos_t, sin_t)
            row_x1, row_x2 = (left_x, right_x) if left_x <= right_x else (right_x, left_x)
        else:
            left_x, _ = _from_deskewed(shelf_x1_p, draft.deskew_cy, pivot_x, pivot_y, cos_t, sin_t)
            right_x, _ = _from_deskewed(shelf_x2_p, draft.deskew_cy, pivot_x, pivot_y, cos_t, sin_t)
            row_x1, row_x2 = (left_x, right_x) if left_x <= right_x else (right_x, left_x)

        # Never-Clip Invariant for in-canvas products, then analytically clip gap range to where
        # baseline L_k(x) remains inside [0, H] (blocks gaps on off-canvas floor exits, Option a).
        if own_x1 is not None and own_x2 is not None:
            row_x1 = min(row_x1, own_x1)
            row_x2 = max(row_x2, own_x2)
        row_x1, row_x2 = _clip_line_x_to_canvas(
            draft.slope, draft.intercept, row_x1, row_x2, image_width, image_height
        )

        shelf_row = ShelfRow(
            index=idx,
            y1=draft.orig_y1,
            y2=draft.orig_y2,
            boxes=draft.boxes,
            gaps=[],
            fill_rate=0.0 if not draft.boxes else 1.0,
        )
        eff_spans = tuple(
            (u.x1, u.x2, max(u.height, draft.baseline_y_at(u.cx) - u.y1)) for u in draft.units
        )
        regions.append(
            RowRegion(
                row=shelf_row,
                x1=row_x1,
                x2=row_x2,
                y1=draft.orig_y1,
                y2=draft.orig_y2,
                is_inferred_empty=draft.is_inferred_empty,
                line_slope=draft.slope,
                line_intercept=draft.intercept,
                has_baseline_line=True,
                row_height=draft.row_height,
                stack_unit_spans=eff_spans,
            )
        )

    if use_trapezoid and draft_rows:
        top_row = draft_rows[0]
        bot_row = draft_rows[-1]
        a_top, b_top = _fit_linear_top_edge(
            top_row,
            m_lin=m_lin,
            c_lin=c_lin,
            x_mid=x_mid,
            max_slope=max_slope,
            border_eps=border_eps,
            fr=fr,
        )
        a_bot, b_bot = bot_row.slope, bot_row.intercept
        raw_corners = [
            _intersect_hv(a_top, b_top, u_l, v_l_outer),
            _intersect_hv(a_top, b_top, u_r, v_r_outer),
            _intersect_hv(a_bot, b_bot, u_r, v_r_outer),
            _intersect_hv(a_bot, b_bot, u_l, v_l_outer),
        ]
    else:
        raw_corners = [
            _from_deskewed(shelf_x1_p, shelf_y1_p, pivot_x, pivot_y, cos_t, sin_t),
            _from_deskewed(shelf_x2_p, shelf_y1_p, pivot_x, pivot_y, cos_t, sin_t),
            _from_deskewed(shelf_x2_p, shelf_y2_p, pivot_x, pivot_y, cos_t, sin_t),
            _from_deskewed(shelf_x1_p, shelf_y2_p, pivot_x, pivot_y, cos_t, sin_t),
        ]
    if image_width is not None and image_height is not None:
        polygon = _clip_polygon_to_rect(raw_corners, float(image_width), float(image_height), fr)
        if len(polygon) < 3:
            polygon = [
                (_clamp(x, 0.0, float(image_width)), _clamp(y, 0.0, float(image_height)))
                for x, y in raw_corners
            ]
    else:
        polygon = raw_corners

    return ShelfGeometry(
        mode="rule",
        regions=regions,
        tilt_deg=round(math.degrees(theta_med_rad), 3),
        tilt_mode_used=mode_used,
        left_edge_angle_deg=left_edge_deg,
        right_edge_angle_deg=right_edge_deg,
        raw_shelf_quad=raw_corners,
        shelf_polygon=polygon,
    )


def estimate_shelf_rows(
    boxes: list[BoundingBox],
    *,
    image_width: float | None = None,
    image_height: float | None = None,
    config: PostprocessConfig | None = None,
) -> ShelfGeometry:
    """Estimate shelf geometry and row regions in no-ROI rule-based mode (ADR-0005 Stage 1)."""
    cfg = config or PostprocessConfig()
    if not boxes:
        return ShelfGeometry(mode="rule", regions=[], tilt_deg=0.0, shelf_polygon=None)
    return _estimate_shelf_rows_y2_lines(
        boxes,
        image_width=image_width,
        image_height=image_height,
        cfg=cfg,
    )


def group_into_rows(
    boxes: list[BoundingBox],
    *,
    image_width: float | None = None,
    image_height: float | None = None,
    config: PostprocessConfig | None = None,
) -> list[ShelfRow]:
    """Group product boxes into shelf rows ordered top → bottom, boxes left → right (FR-03)."""
    geometry = estimate_shelf_rows(
        boxes,
        image_width=image_width,
        image_height=image_height,
        config=config,
    )
    return geometry.rows
