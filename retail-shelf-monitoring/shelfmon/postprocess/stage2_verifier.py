"""Stage 2B: zero-shot SigLIP2 context judge for Stage 1/2A gap proposals (ADR-0006).

``Siglip2GapVerifier`` is the production implementation of the ``GapVerifier`` protocol; unit
tests and CI use mocks. ``torch`` and ``transformers`` are imported lazily inside the loader, so
importing this module (and running pure-bbox pipelines) never requires them.

Per gap the verifier renders a *visual prompt* crop (context window around the gap with the gap
box drawn in red), embeds all crops of an image in one batched vision forward, and scores
``margin_A_vs_BC_mean = mean(logit A) - max(mean(logit B), mean(logit C))`` against 10
precomputed text embeddings (A = empty gap, B = non-shelf background, C = stocked products).
"""

from __future__ import annotations

import math
import time
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from shelfmon.postprocess.types import Stage2BScore, Stage2BVerifierConfig
from shelfmon.schemas import Gap

INTERIOR = "interior"
LEFT_EDGE = "left_edge"
RIGHT_EDGE = "right_edge"


@dataclass(frozen=True)
class GapVerdict:
    """Raw Stage 2B logits for one gap (``score`` = ``margin_A_vs_BC_mean``)."""

    score: float
    a_mean: float
    b_mean: float
    c_mean: float


class GapVerifier(Protocol):
    """Interface of a Stage 2B verifier (mockable in tests)."""

    def verify(
        self,
        image: np.ndarray,
        gaps: Sequence[Gap],
        position_types: Sequence[str],
    ) -> list[GapVerdict]:
        """Score ``gaps`` on a BGR ``uint8`` image (``position_types`` is parallel to ``gaps``)."""
        ...


# --- pure helpers (no ML imports) --------------------------------------------------------------
def gap_position_type(gap: Gap, region_x1: float, region_x2: float, *, eps: float = 1e-3) -> str:
    """Classify a gap as ``left_edge`` / ``right_edge`` / ``interior`` within its tier extent."""
    if gap.x1 <= region_x1 + eps:
        return LEFT_EDGE
    if gap.x2 >= region_x2 - eps:
        return RIGHT_EDGE
    return INTERIOR


def select_threshold(position_type: str, cfg: Stage2BVerifierConfig) -> float:
    """Keep threshold for a gap: one ``global`` value, or ``split`` interior vs edge values."""
    if cfg.threshold_mode == "global":
        return cfg.threshold_global
    return cfg.threshold_interior if position_type == INTERIOR else cfg.threshold_edge


def judge_gaps(
    gaps: Sequence[Gap],
    verdicts: Sequence[GapVerdict],
    position_types: Sequence[str],
    cfg: Stage2BVerifierConfig,
) -> list[Stage2BScore]:
    """Apply the ``global`` / ``split`` keep threshold to raw verdicts (any verifier)."""
    out: list[Stage2BScore] = []
    for gap, verdict, pos in zip(gaps, verdicts, position_types, strict=True):
        threshold = select_threshold(pos, cfg)
        out.append(
            Stage2BScore(
                gap=gap,
                score=verdict.score,
                a_mean=verdict.a_mean,
                b_mean=verdict.b_mean,
                c_mean=verdict.c_mean,
                position_type=pos,
                threshold=threshold,
                keep=verdict.score >= threshold,
            )
        )
    return out


def margin_scores(
    logits: np.ndarray, cfg: Stage2BVerifierConfig
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """From ``(n_gaps, n_prompts)`` logits return ``(score, a_mean, b_mean, c_mean)`` vectors."""
    n_a = len(cfg.prompts.group_a_empty_gap)
    n_b = len(cfg.prompts.group_b_non_shelf)
    a_mean = logits[:, :n_a].mean(axis=1)
    b_mean = logits[:, n_a : n_a + n_b].mean(axis=1)
    c_mean = logits[:, n_a + n_b :].mean(axis=1)
    return a_mean - np.maximum(b_mean, c_mean), a_mean, b_mean, c_mean


def _clamp_bbox(
    bbox: Sequence[float], width: int, height: int
) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = (float(v) for v in bbox)
    x1 = max(0.0, min(float(width), x1))
    y1 = max(0.0, min(float(height), y1))
    x2 = max(0.0, min(float(width), x2))
    y2 = max(0.0, min(float(height), y2))
    if x2 <= x1:
        x2 = min(float(width), x1 + 1.0)
    if y2 <= y1:
        y2 = min(float(height), y1 + 1.0)
    return x1, y1, x2, y2


def visual_context_box(
    bbox: Sequence[float], width: int, height: int, cfg: Stage2BVerifierConfig
) -> tuple[int, int, int, int]:
    """Context window ``(x1, y1, x2, y2)`` in integer pixels around the gap box."""
    x1, y1, x2, y2 = _clamp_bbox(bbox, width, height)
    gw = max(1.0, x2 - x1)
    gh = max(1.0, y2 - y1)
    min_pad = cfg.context_min_pad_ratio * max(gw, gh)
    pad_x = max(cfg.context_pad_ratio * gw, min_pad, cfg.context_min_pad_px)
    pad_y = max(cfg.context_pad_ratio * gh, min_pad, cfg.context_min_pad_px)
    context = (
        max(0, math.floor(x1 - pad_x)),
        max(0, math.floor(y1 - pad_y)),
        min(width, math.ceil(x2 + pad_x)),
        min(height, math.ceil(y2 + pad_y)),
    )
    if context[2] <= context[0]:
        context = (context[0], context[1], min(width, context[0] + 1), context[3])
    if context[3] <= context[1]:
        context = (context[0], context[1], context[2], min(height, context[1] + 1))
    return context


def make_visual_prompt_crop(
    rgb: np.ndarray,
    bbox: Sequence[float],
    context: tuple[int, int, int, int],
    cfg: Stage2BVerifierConfig,
) -> np.ndarray:
    """Crop ``context`` from an RGB image and draw the gap box as a coloured outline."""
    cx1, cy1, cx2, cy2 = context
    crop = np.array(rgb[cy1:cy2, cx1:cx2], copy=True)
    ch, cw = crop.shape[:2]
    x1, y1, x2, y2 = (float(v) for v in bbox)
    rx1 = min(max(0, round(x1 - cx1)), max(cw, 1) - 1)
    ry1 = min(max(0, round(y1 - cy1)), max(ch, 1) - 1)
    rx2 = min(max(rx1 + 1, round(x2 - cx1)), max(cw, 1) - 1)
    ry2 = min(max(ry1 + 1, round(y2 - cy1)), max(ch, 1) - 1)
    thickness = max(2, round(max(cw, ch) / float(cfg.visual_prompt_thickness_divisor)))
    color = np.asarray(cfg.visual_prompt_color_rgb, dtype=crop.dtype)
    crop[ry1 : min(ry1 + thickness, ry2 + 1), rx1 : rx2 + 1] = color  # top
    crop[max(ry2 - thickness + 1, ry1) : ry2 + 1, rx1 : rx2 + 1] = color  # bottom
    crop[ry1 : ry2 + 1, rx1 : min(rx1 + thickness, rx2 + 1)] = color  # left
    crop[ry1 : ry2 + 1, max(rx2 - thickness + 1, rx1) : rx2 + 1] = color  # right
    return crop


def make_gap_crop(rgb: np.ndarray, gap: Gap, cfg: Stage2BVerifierConfig) -> np.ndarray:
    """Build the model input crop for one gap according to ``cfg.crop_mode``."""
    height, width = rgb.shape[:2]
    bbox = (gap.x1, gap.y1, gap.x2, gap.y2)
    if cfg.crop_mode == "tight":
        x1, y1, x2, y2 = _clamp_bbox(bbox, width, height)
        ix1, iy1 = math.floor(x1), math.floor(y1)
        ix2, iy2 = max(ix1 + 1, math.ceil(x2)), max(iy1 + 1, math.ceil(y2))
        return np.array(rgb[iy1:iy2, ix1:ix2], copy=True)
    context = visual_context_box(bbox, width, height, cfg)
    return make_visual_prompt_crop(rgb, bbox, context, cfg)


# --- SigLIP2 implementation --------------------------------------------------------------------
def _pooler_output(features: Any) -> Any:
    return features.pooler_output if hasattr(features, "pooler_output") else features


def _l2_normalize(features: Any) -> Any:
    return features / features.norm(p=2, dim=-1, keepdim=True).clamp_min(1e-12)


class Siglip2GapVerifier:
    """Zero-shot SigLIP2 gap judge (loads the model and precomputes text embeddings once)."""

    def __init__(self, cfg: Stage2BVerifierConfig, *, warmup: bool = True) -> None:
        self.cfg = cfg
        self.info: dict[str, Any] = {}
        self.last_timing: dict[str, float] = {"crop_ms": 0.0, "gpu_ms": 0.0, "n_crops": 0.0}
        self._load(warmup)

    # -- loading --------------------------------------------------------------------------
    def _load(self, warmup: bool) -> None:
        import torch  # lazy: not required for pure-bbox runs
        from transformers import AutoModel, AutoProcessor
        from transformers.utils import logging as hf_logging

        cfg = self.cfg
        warnings.filterwarnings("ignore")
        hf_logging.set_verbosity_error()

        want_cuda = cfg.device in ("auto", "cuda") and torch.cuda.is_available()
        if cfg.device == "cuda" and not want_cuda:
            warnings.warn(
                "CUDA requested but unavailable; Stage 2B falls back to CPU.", stacklevel=2
            )
        self._torch = torch
        self.device = torch.device("cuda" if want_cuda else "cpu")
        self.dtype = torch.float16 if self.device.type == "cuda" else torch.float32

        start = time.perf_counter()
        try:
            model = AutoModel.from_pretrained(cfg.model_id, dtype=self.dtype)
        except TypeError:
            model = AutoModel.from_pretrained(cfg.model_id, torch_dtype=self.dtype)
        self.model = model.to(self.device).eval()
        self.processor = AutoProcessor.from_pretrained(cfg.model_id)
        model_load_ms = (time.perf_counter() - start) * 1000.0

        self.logit_scale = math.exp(float(self.model.logit_scale.detach().float().cpu().item()))
        self.logit_bias = float(self.model.logit_bias.detach().float().cpu().item())

        start = time.perf_counter()
        prompts = [p.lower() for p in cfg.prompts.flat()]
        text_inputs = self.processor(
            text=prompts,
            padding="max_length",
            max_length=cfg.max_text_length,
            truncation=True,
            return_tensors="pt",
        )
        text_inputs = {k: v.to(self.device) for k, v in text_inputs.items()}
        with torch.inference_mode():
            features = self.model.get_text_features(**text_inputs)
            text_embeds = _l2_normalize(_pooler_output(features)).float().cpu()
        self.text_embeds = text_embeds.numpy().astype(np.float32)
        text_ms = (time.perf_counter() - start) * 1000.0

        warmup_ms = self._warmup() if warmup else 0.0
        self.info = {
            "model_id": cfg.model_id,
            "device": str(self.device),
            "dtype": str(self.dtype).replace("torch.", ""),
            "parameters_millions": sum(p.numel() for p in self.model.parameters()) / 1e6,
            "model_load_ms": model_load_ms,
            "text_precompute_ms": text_ms,
            "warmup_ms": warmup_ms,
            "n_prompts": len(prompts),
        }

    def _sync(self) -> None:
        if self.device.type == "cuda":
            self._torch.cuda.synchronize()

    def _warmup(self) -> float:
        start = time.perf_counter()
        dummy = np.full((512, 512, 3), 128, dtype=np.uint8)
        self._image_embeds([dummy])
        return (time.perf_counter() - start) * 1000.0

    # -- inference ------------------------------------------------------------------------
    def _image_embeds(self, crops: list[np.ndarray]) -> np.ndarray:
        torch = self._torch
        inputs = self.processor(images=crops, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(device=self.device, dtype=self.dtype)
        self._sync()
        with torch.inference_mode():
            features = self.model.get_image_features(pixel_values=pixel_values)
            embeds = _l2_normalize(_pooler_output(features)).float().cpu().numpy()
        self._sync()
        return embeds.astype(np.float32)

    def verify(
        self,
        image: np.ndarray,
        gaps: Sequence[Gap],
        position_types: Sequence[str],
    ) -> list[GapVerdict]:
        if not gaps:
            self.last_timing = {"crop_ms": 0.0, "gpu_ms": 0.0, "n_crops": 0.0}
            return []
        if image.ndim == 2:
            rgb = np.repeat(image[..., None], 3, axis=2)
        else:
            rgb = np.ascontiguousarray(image[..., 2::-1])
        start = time.perf_counter()
        crops = [make_gap_crop(rgb, gap, self.cfg) for gap in gaps]
        crop_ms = (time.perf_counter() - start) * 1000.0

        start = time.perf_counter()
        embeds = self._image_embeds(crops)
        gpu_ms = (time.perf_counter() - start) * 1000.0
        self.last_timing = {"crop_ms": crop_ms, "gpu_ms": gpu_ms, "n_crops": float(len(crops))}

        logits = embeds @ self.text_embeds.T * self.logit_scale + self.logit_bias
        score, a_mean, b_mean, c_mean = margin_scores(logits, self.cfg)
        return [
            GapVerdict(
                score=float(score[i]),
                a_mean=float(a_mean[i]),
                b_mean=float(b_mean[i]),
                c_mean=float(c_mean[i]),
            )
            for i in range(len(gaps))
        ]


_SHARED: dict[tuple[Any, ...], Siglip2GapVerifier] = {}


def get_shared_verifier(cfg: Stage2BVerifierConfig) -> Siglip2GapVerifier:
    """Process-wide cached verifier so the model loads once per distinct Stage 2B configuration."""
    key = (cfg.model_dump_json(),)
    if key not in _SHARED:
        _SHARED[key] = Siglip2GapVerifier(cfg)
    return _SHARED[key]
