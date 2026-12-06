"""Post-processing v2: Stage 1 bbox geometry (ADR-0005), Stage 2A / 2B gap verification (ADR-0006).

Importing this package needs no ML dependency; ``torch`` / ``transformers`` load lazily only when
the Stage 2B SigLIP2 verifier is created.
"""

from shelfmon.postprocess.fill_rate import image_fill_rate, row_fill_rate
from shelfmon.postprocess.filtering import (
    clamp_boxes,
    filter_by_confidence,
    filter_geometric_outliers,
    rescale_boxes,
)
from shelfmon.postprocess.gaps import find_gaps, merge_intervals
from shelfmon.postprocess.roi import StoreROI
from shelfmon.postprocess.rows import estimate_shelf_rows, group_into_rows
from shelfmon.postprocess.runner import run_postprocess
from shelfmon.postprocess.stage2_lowconf import suppress_lowconf_gaps
from shelfmon.postprocess.stage2_verifier import GapVerdict, GapVerifier, Siglip2GapVerifier
from shelfmon.postprocess.types import (
    PostprocessConfig,
    PostprocessOutput,
    RowRegion,
    ShelfGeometry,
    Stage2BScore,
)
from shelfmon.postprocess.visualize import draw_annotations

__all__ = [
    "GapVerdict",
    "GapVerifier",
    "PostprocessConfig",
    "PostprocessOutput",
    "RowRegion",
    "ShelfGeometry",
    "Siglip2GapVerifier",
    "Stage2BScore",
    "StoreROI",
    "clamp_boxes",
    "draw_annotations",
    "estimate_shelf_rows",
    "filter_by_confidence",
    "filter_geometric_outliers",
    "find_gaps",
    "group_into_rows",
    "image_fill_rate",
    "merge_intervals",
    "rescale_boxes",
    "row_fill_rate",
    "run_postprocess",
    "suppress_lowconf_gaps",
]
