"""Runtime settings (environment variables / .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _yaml_default(section: str, key: str) -> Any:
    from shelfmon.postprocess.types import load_default_config_dict

    return load_default_config_dict()[section][key]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", protected_namespaces=())

    log_level: str = "INFO"

    # Model registry (NFR-06): models/<version>/weights.pt + MODEL_CARD.md + SHA256SUMS
    model_dir: Path = Path("models")
    model_version: str = "yolov8n-pretrained"
    device: str = "cpu"
    imgsz: int = 1024

    # Post-processing v2 (FR-03, FR-04): every tunable lives in ``postprocess_config_path``
    # (ADR-0005 Stage 1, ADR-0006 Stage 2). The fields below only *override* the YAML when they are
    # explicitly set via the environment / .env; ``conf_threshold``, ``gap_width_multiplier`` and
    # ``fill_rate_alert_threshold`` default to the YAML values (read-only info for the API).
    postprocess_config_path: Path = Path("shelfmon/postprocess/config.yaml")
    conf_threshold: float = Field(
        default_factory=lambda: _yaml_default("stage1_filtering", "conf_threshold"), ge=0, le=1
    )
    gap_width_multiplier: float = Field(
        default_factory=lambda: _yaml_default("stage1_gaps", "gap_width_multiplier"),
        gt=0,
        description="A gap is reported if wider than k x the local median product width.",
    )
    fill_rate_alert_threshold: float = Field(
        default_factory=lambda: _yaml_default("fill_rate_and_alert", "fill_rate_alert_threshold"),
        ge=0,
        le=1,
    )
    gap_neighbor_count: int | None = Field(None, ge=1)
    shelf_bound_mode: (
        Literal["outer_products", "neighbor_median", "row_extent", "image_width"] | None
    ) = None
    tilt_mode: Literal["global_median", "linear_y"] | None = None
    tilt_deadband_deg: float | None = Field(None, ge=0)
    tilt_max_deg: float | None = Field(None, gt=0)
    infer_empty_tiers: bool | None = None
    empty_tier_kv: float | None = Field(None, gt=0)

    # Stage 2 switches (always applied on top of the YAML ``enabled`` flags).
    # Stage 2B (SigLIP2, ~1.5 GB download) is opt-in for the API / CI.
    stage2a_enabled: bool = True
    stage2b_enabled: bool = False

    # Input validation (FR-01, FR-06)
    max_upload_mb: int = 10
    max_image_pixels: int = Field(16_000_000, gt=0)
    max_image_side: int = 1920

    # Storage (FR-05)
    database_url: str = "sqlite:///var/shelfmon.db"
    image_dir: Path = Path("var/images")

    # Alerts (FR-09)
    alert_webhook_url: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
