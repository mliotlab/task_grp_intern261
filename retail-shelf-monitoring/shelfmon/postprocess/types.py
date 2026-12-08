"""Typed configuration (mirrors ``config.yaml``) and geometry carriers for post-processing v2.

``config.yaml`` is the single source of truth for every parameter: the Pydantic models below
declare *no* numeric defaults, so ``PostprocessConfig()`` can never drift from the YAML file.
Stage 1 follows ADR-0005; Stage 2A / 2B follow ADR-0006.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from shelfmon.alert import AlertReason
from shelfmon.schemas import BoundingBox, Gap, ShelfRow

if TYPE_CHECKING:
    from shelfmon.config import Settings

DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")
_REPO_RELATIVE_DEFAULT = "shelfmon/postprocess/config.yaml"


class _Section(BaseModel):
    """Base for config sections: every field is required in YAML, unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")


# --- [1] stage1_filtering ---------------------------------------------------------------------
class Stage1FilteringConfig(_Section):
    conf_threshold: float
    clamp_to_image: bool
    enable_outlier_filter: bool
    min_box_side_px: float
    min_height_ratio: float
    max_height_ratio: float
    min_area_ratio: float
    outlier_min_boxes: int


# --- [2] stage1_stack_consolidation -----------------------------------------------------------
class Stage1StackConfig(_Section):
    consolidate_stacked_boxes: bool
    stack_x_overlap_ratio: float
    stack_v_overlap_floor_ratio: float
    stack_v_gap_ratio: float
    flat_stack_aspect_ratio: float
    flat_stack_v_gap_ratio: float
    square_stack_x_overlap_ratio: float
    square_stack_width_ratio: float
    square_stack_aspect_ratio: float
    square_stack_v_gap_ratio: float


# --- [3] stage1_rows --------------------------------------------------------------------------
class TrackingConfig(_Section):
    x_overlap_skip: float
    max_dx_width_mult: float
    max_dx_span_ratio: float
    init_cone_max_deg: float
    init_near_dx_mult: float
    init_near_cone_h_ratio: float
    init_far_cone_h_ratio: float
    init_base_h_ratio: float
    init_min_tol_h_ratio: float
    steady_h_ratio: float
    steady_med_h_ratio: float
    near_v_overlap: float
    near_err_h_ratio: float
    dx_score_weight: float
    window_units: int
    recent_h_units: int
    two_point_slope_damping: float


class CollinearMergeConfig(_Section):
    passes: int
    x_overlap_ratio: float
    overlap_err_h_ratio: float
    disjoint_err_h_ratio: float
    reliable_min_units: int


class TierCleanupConfig(_Section):
    subtier_dy_h_ratio: float
    subtier_pair_dy_h_ratio: float
    subtier_pair_v_overlap: float
    subtier_heavy_v_overlap: float
    subtier_heavy_dy_h_ratio: float
    ghost_min_strong_units: int
    ghost_weak_max_units: int
    ghost_weak_max_span_ratio: float
    ghost_pitch_percentile: float
    fallback_pitch_h_ratio: float
    ghost_sandwich_pitch_ratio: float
    ghost_neighbor_h_ratio: float
    ghost_top_h_ratio: float
    ghost_top_pitch_ratio: float
    ghost_bottom_h_ratio: float
    ghost_bottom_pitch_ratio: float
    ghost_touch_x_overlap: float
    ghost_touch_v_gap: float


class FrontierMergeConfig(_Section):
    x_overlap_ratio: float
    layer_h_ratio: float
    min_columns: int
    touch_min_ratio: float
    stacked_layer_v_gap_ratio: float
    touch_frac: float
    med_ratio_slack: float
    pitch_percentile: float
    fallback_pitch_h_ratio: float
    subpitch_ratio: float
    tight_med_ratio: float
    alt_dy_pitch_ratio: float
    alt_med_ratio: float


class TiltConfig(_Section):
    mode: Literal["global_median", "linear_y"]
    min_boxes_per_row: int
    min_span_width_mult: float
    min_dx_width_ratio: float
    deadband_deg: float
    max_deg: float
    linear_min_tiers: int
    linear_min_dx_h_ratio: float
    linear_min_spread_deg: float
    linear_min_improvement: float
    outlier_deg: float
    blend_min_span_ratio: float
    blend_max_weight: float
    border_eps_min_px: float
    border_eps_h_ratio: float


class PostfitAssignConfig(_Section):
    clipped_unclipped_max_ratio: float
    offcanvas_h_ratio: float
    offcanvas_min_frac: float
    small_dy_pitch_ratio: float
    x_overlap_ratio: float
    frontier_min_pairs: int
    frontier_percentile: float
    frontier_p25_max: float
    frontier_med_max: float
    assign_tol_h_ratio: float
    assign_tol_pitch_ratio: float
    assign_straddle_pitch_ratio: float
    dissolve_max_boxes: int
    dissolve_pitch_ratio: float
    fallback_pitch_h_ratio: float
    polish_inlier_h_ratio: float
    row_height_percentile: float


class FramingConfig(_Section):
    vertical_edge_max_deg: float
    edge_fit_min_boxes: int
    edge_fit_min_points: int
    top_edge_min_denom: float
    top_edge_percentile: float
    top_edge_min_height_ratio: float
    shelf_bound_mode: Literal["outer_products", "neighbor_median", "row_extent", "image_width"]
    edge_min_neighbor_boxes: int
    polygon_collinear_tol_px: float
    polygon_collinear_tol_ratio: float


class EmptyTiersConfig(_Section):
    infer_empty_tiers: bool
    kv: float
    min_pitch_ratio: float
    pitch_percentile: float
    fallback_pitch_h_ratio: float
    h_ref_floor_ratio: float
    max_per_gap: int


class Stage1RowsConfig(_Section):
    tracking: TrackingConfig
    collinear_merge: CollinearMergeConfig
    tier_cleanup: TierCleanupConfig
    frontier_merge: FrontierMergeConfig
    tilt: TiltConfig
    postfit_and_assign: PostfitAssignConfig
    framing: FramingConfig
    empty_tiers: EmptyTiersConfig


# --- [4] stage1_gaps --------------------------------------------------------------------------
class Stage1GapsConfig(_Section):
    gap_width_multiplier: float
    neighbor_count: int
    single_box_use_shelf_median: bool
    sloped_min_local_h_ratio: float
    sloped_fallback_h_ratio: float
    enable_cross_row_mask: bool
    sloped_mask_box_v_overlap: float
    sloped_mask_gap_v_overlap: float
    max_gap_product_coverage: float
    deduplicate_gaps: bool
    dedup_v_overlap: float
    dedup_iou_x: float


# --- [5] stage2a_lowconf ----------------------------------------------------------------------
class Stage2ALowConfConfig(_Section):
    enabled: bool
    low_conf_min: float
    gate_box_v_overlap: float
    gate_gap_v_overlap: float
    max_union_area_cov: float


# --- [6] stage2b_verifier ---------------------------------------------------------------------
class PromptsConfig(_Section):
    group_a_empty_gap: list[str]
    group_b_non_shelf: list[str]
    group_c_products: list[str]

    def flat(self) -> list[str]:
        """All prompts in A, B, C order (the order of the precomputed text embeddings)."""
        return [*self.group_a_empty_gap, *self.group_b_non_shelf, *self.group_c_products]


class Stage2BVerifierConfig(_Section):
    enabled: bool
    model_id: str
    device: Literal["auto", "cuda", "cpu"]
    crop_mode: Literal["visual_prompt", "tight"]
    context_pad_ratio: float
    context_min_pad_ratio: float
    context_min_pad_px: float
    visual_prompt_color_rgb: tuple[int, int, int]
    visual_prompt_thickness_divisor: int
    max_text_length: int
    score_mode: Literal["margin_A_vs_BC_mean"]
    threshold_mode: Literal["global", "split"]
    threshold_global: float
    threshold_interior: float
    threshold_edge: float
    prompts: PromptsConfig


# --- [7] fill_rate_and_alert ------------------------------------------------------------------
class FillRateAlertConfig(_Section):
    fill_rate_alert_threshold: float


# --- [8] evaluation ---------------------------------------------------------------------------
class EvaluationConfig(_Section):
    v_overlap_thresh: float
    iou_x_thresh: float
    nfr02_min_precision: float
    nfr02_min_recall: float
    edge_border_margin_ratio: float
    near_miss_v_overlap: float
    near_miss_iou_x: float
    high_score_fp_threshold: float


@lru_cache(maxsize=1)
def _default_config_dict() -> dict[str, Any]:
    config_resource = resources.files("shelfmon.postprocess").joinpath("config.yaml")
    with config_resource.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_default_config_dict() -> dict[str, Any]:
    """Return a fresh copy of the parsed default ``config.yaml``."""
    return copy.deepcopy(_default_config_dict())


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


class PostprocessConfig(BaseModel):
    """Complete post-processing v2 configuration; sections follow ``config.yaml`` order.

    ``PostprocessConfig()`` loads ``config.yaml``. Keyword overrides (dicts or section models)
    are deep-merged over those defaults, so ``PostprocessConfig(stage1_filtering={"conf_threshold":
    0.5})`` changes only that one key.
    """

    model_config = ConfigDict(extra="forbid")

    stage1_filtering: Stage1FilteringConfig
    stage1_stack_consolidation: Stage1StackConfig
    stage1_rows: Stage1RowsConfig
    stage1_gaps: Stage1GapsConfig
    stage2a_lowconf: Stage2ALowConfConfig
    stage2b_verifier: Stage2BVerifierConfig
    fill_rate_and_alert: FillRateAlertConfig
    evaluation: EvaluationConfig

    @model_validator(mode="before")
    @classmethod
    def _merge_over_yaml_defaults(cls, data: Any) -> Any:
        if data is None:
            data = {}
        if not isinstance(data, dict):
            return data
        base = load_default_config_dict()
        plain: dict[str, Any] = {}
        for key, value in data.items():
            plain[key] = value.model_dump() if isinstance(value, BaseModel) else value
        return _deep_merge(base, plain)

    @classmethod
    def default(cls) -> PostprocessConfig:
        """Configuration exactly as written in ``config.yaml``."""
        return cls()

    @classmethod
    def from_yaml(cls, path: str | Path) -> PostprocessConfig:
        """Load a YAML file; keys it omits fall back to the default ``config.yaml``."""
        with Path(path).open(encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"{path}: expected a YAML mapping at top level")
        return cls(**raw)

    @classmethod
    def from_settings(cls, settings: Settings) -> PostprocessConfig:
        """Load ``settings.postprocess_config_path`` then apply the runtime ``Settings`` overrides.

        Tunables (``conf_threshold`` etc.) override the YAML only when explicitly set via the
        environment / init kwargs; ``stage2a_enabled`` / ``stage2b_enabled`` always apply.
        """
        path = Path(settings.postprocess_config_path)
        if path.exists():
            cfg = cls.from_yaml(path)
        elif path.as_posix() == _REPO_RELATIVE_DEFAULT:
            cfg = cls()  # default path given relative to a different working directory
        else:
            raise FileNotFoundError(f"Post-processing config not found: {path}")
        explicit = settings.model_fields_set

        def pick(name: str) -> Any:
            return getattr(settings, name) if name in explicit else None

        overrides: dict[str, Any] = {
            "stage1_filtering": {"conf_threshold": pick("conf_threshold")},
            "stage1_gaps": {
                "gap_width_multiplier": pick("gap_width_multiplier"),
                "neighbor_count": pick("gap_neighbor_count"),
            },
            "fill_rate_and_alert": {
                "fill_rate_alert_threshold": pick("fill_rate_alert_threshold"),
            },
            "stage2a_lowconf": {"enabled": settings.stage2a_enabled},
            "stage2b_verifier": {"enabled": settings.stage2b_enabled},
        }
        overrides["stage1_rows"] = {
            "tilt": {
                "mode": pick("tilt_mode"),
                "deadband_deg": pick("tilt_deadband_deg"),
                "max_deg": pick("tilt_max_deg"),
            },
            "framing": {"shelf_bound_mode": pick("shelf_bound_mode")},
            "empty_tiers": {
                "infer_empty_tiers": pick("infer_empty_tiers"),
                "kv": pick("empty_tier_kv"),
            },
        }
        cleaned = _drop_none(overrides)
        return cls(**_deep_merge(cfg.model_dump(), cleaned))


def _drop_none(tree: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in tree.items():
        if isinstance(value, dict):
            sub = _drop_none(value)
            if sub:
                out[key] = sub
        elif value is not None:
            out[key] = value
    return out


# --- Geometry carriers ------------------------------------------------------------------------
@dataclass
class RowRegion:
    """Unified per-row geometry produced by rule-based estimation (ADR-0005) or Store ROI."""

    row: ShelfRow
    x1: float
    x2: float
    y1: float
    y2: float
    is_inferred_empty: bool = False
    line_slope: float = 0.0
    line_intercept: float = 0.0
    has_baseline_line: bool = False
    row_height: float = 0.0
    stack_unit_spans: tuple[tuple[float, float, float], ...] = ()

    def baseline_y_at(self, x: float) -> float:
        """Evaluate the estimated shelf-plank baseline ``y = a*x + b`` at horizontal ``x``."""
        if self.has_baseline_line:
            return self.line_slope * x + self.line_intercept
        return self.y2

    @property
    def angle_deg(self) -> float:
        """Tilt angle of this tier's baseline line in degrees."""
        return math.degrees(math.atan(self.line_slope))


@dataclass
class ShelfGeometry:
    """Estimated shelf frame and per-row regions (internal to post-processing / visuals)."""

    mode: Literal["rule", "roi"]
    regions: list[RowRegion] = field(default_factory=list)
    tilt_deg: float = 0.0
    tilt_mode_used: Literal["global_median", "linear_y"] = "global_median"
    left_edge_angle_deg: float = 0.0
    right_edge_angle_deg: float = 0.0
    raw_shelf_quad: list[tuple[float, float]] | None = None
    shelf_polygon: list[tuple[float, float]] | None = None

    @property
    def rows(self) -> list[ShelfRow]:
        return [reg.row for reg in self.regions]


@dataclass
class Stage2BScore:
    """Stage 2B verdict for one gap (``score`` is the ``margin_A_vs_BC_mean`` logit margin)."""

    gap: Gap
    score: float
    a_mean: float
    b_mean: float
    c_mean: float
    position_type: str
    threshold: float
    keep: bool


@dataclass
class PostprocessOutput:
    """Complete output of the post-processing pipeline (Stage 1 -> 2A -> 2B)."""

    boxes: list[BoundingBox]
    rows: list[ShelfRow]
    gaps: list[Gap]
    fill_rate: float
    alert: bool
    alert_reason: AlertReason | None
    geometry: ShelfGeometry
    # Trace (debug / evaluation only; the public API schemas are unchanged)
    stage1_gaps: list[Gap] = field(default_factory=list)
    stage2a_dropped: list[Gap] = field(default_factory=list)
    stage2b_dropped: list[Gap] = field(default_factory=list)
    stage2b_scores: list[Stage2BScore] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
