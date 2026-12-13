"""Detector interface and implementations.

The API and post-processing depend only on `Detector`, so they can be tested with `FakeDetector`
and synthetic boxes — no GPU, no model weights, no ultralytics in CI.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from shelfmon.schemas import BoundingBox

_SHA256_LINE_RE = re.compile(r"([0-9a-fA-F]{64})[ \t]+(\S+)")


def verify_weights_checksum(weights: Path, checksum_file: Path) -> None:
    """Verify `weights` against a single-entry `SHA256SUMS` manifest."""
    if not weights.is_file():
        raise FileNotFoundError(f"Model weights not found at {weights}. See models/README.md.")
    if not checksum_file.is_file():
        raise FileNotFoundError(f"Model checksum manifest not found at {checksum_file}.")
    lines = [ln.strip() for ln in checksum_file.read_text("utf-8").splitlines() if ln.strip()]
    if len(lines) != 1:
        raise ValueError(f"Expected a single entry in {checksum_file}, found {len(lines)}.")
    match = _SHA256_LINE_RE.fullmatch(lines[0])
    if match is None:
        raise ValueError(f"Malformed SHA-256 line in {checksum_file}.")
    expected_digest, target_name = match.groups()
    if target_name != weights.name:
        raise ValueError(f"SHA256SUMS targets {target_name!r}, expected {weights.name!r}.")
    with weights.open("rb") as handle:
        actual_digest = hashlib.file_digest(handle, "sha256").hexdigest()
    expected = expected_digest.lower()
    if actual_digest != expected:
        raise ValueError(f"Checksum mismatch for {weights}: {actual_digest} != {expected}.")


def _to_numpy(value: Any) -> np.ndarray:
    """Convert a tensor-like or array-like object into a float64 NumPy array."""
    for attr in ("detach", "cpu", "numpy"):
        if hasattr(value, attr):
            value = getattr(value, attr)()
    try:
        return np.asarray(value, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid YOLO box array") from exc


def _require_product_class(names: Any) -> None:
    """Validate that `names` is a class mapping containing the `'product'` class."""
    if not isinstance(names, dict | list | tuple):
        raise ValueError("YOLO checkpoint is missing a valid class name mapping")
    values = names.values() if isinstance(names, dict) else names
    if not any(isinstance(v, str) and v == "product" for v in values):
        raise ValueError("YOLO checkpoint is missing required 'product' class")


def _resolve_class_name(names: Any, cls_value: float) -> str | None:
    """Resolve a numeric YOLO class ID into a class name string, if valid."""
    if not math.isfinite(cls_value) or not cls_value.is_integer():
        return None
    cls_id = int(cls_value)
    if isinstance(names, dict):
        val = names.get(cls_id)
        if val is None:
            val = names.get(str(cls_id))
    elif isinstance(names, list | tuple) and 0 <= cls_id < len(names):
        val = names[cls_id]
    else:
        return None
    return val if isinstance(val, str) else None


class Detector(Protocol):
    version: str

    def detect(self, image: np.ndarray, conf: float = 0.25) -> list[BoundingBox]:
        """`image` is an HxWx3 BGR uint8 array (OpenCV convention)."""
        ...


class FakeDetector:
    """Returns pre-defined boxes. For tests and for running the API without a model."""

    def __init__(self, boxes: list[BoundingBox] | None = None, version: str = "fake-0") -> None:
        self._boxes = boxes or []
        self.version = version

    def detect(self, image: np.ndarray, conf: float = 0.25) -> list[BoundingBox]:
        return [b for b in self._boxes if b.confidence >= conf]


class YoloDetector:
    """Ultralytics YOLO detector (requires `pip install -e ".[ml]"`)."""

    def __init__(
        self,
        weights: Path,
        version: str,
        device: str = "cpu",
        imgsz: int = 1024,
        *,
        end2end: bool = False,
        iou: float = 0.6,
        max_det: int = 1000,
    ) -> None:
        from ultralytics import YOLO  # lazy import: heavy dependency

        self.model = YOLO(str(weights))
        _require_product_class(getattr(self.model, "names", None))
        self.version = version
        self.device = device
        self.imgsz = imgsz
        self.end2end = end2end
        self.iou = iou
        self.max_det = max_det
        self._predict_lock = threading.Lock()

    def detect(self, image: np.ndarray, conf: float = 0.25) -> list[BoundingBox]:
        """Run YOLO prediction and return valid `product` boxes in detector-input coordinates."""
        with self._predict_lock:
            results = self.model.predict(
                image,
                conf=conf,
                imgsz=self.imgsz,
                device=self.device,
                end2end=self.end2end,
                iou=self.iou,
                max_det=self.max_det,
                verbose=False,
            )

        if not isinstance(results, list | tuple) or len(results) != 1:
            raise ValueError("Expected a single YOLO prediction result")
        result = results[0]
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            raise ValueError("YOLO prediction result is missing detection boxes")
        names = getattr(result, "names", None)
        if names is None:
            names = getattr(self.model, "names", None)
        _require_product_class(names)
        raw = [getattr(boxes, k, None) for k in ("xyxy", "conf", "cls")]
        if any(v is None for v in raw):
            raise ValueError("YOLO boxes missing xyxy, conf, or cls")
        xyxy, confs, classes = (_to_numpy(v) for v in raw)
        n = xyxy.shape[0] if xyxy.ndim == 2 else -1
        if xyxy.ndim != 2 or xyxy.shape[1] != 4 or confs.shape != (n,) or classes.shape != (n,):
            raise ValueError("Malformed YOLO box tensor shapes")
        detections: list[BoundingBox] = []
        for coords, score, cls_val in zip(xyxy, confs, classes, strict=True):
            x1, y1, x2, y2 = (float(c) for c in coords)
            score_f = float(score)
            if not all(math.isfinite(v) for v in (x1, y1, x2, y2, score_f)):
                continue
            if not (0.0 <= score_f <= 1.0) or x2 <= x1 or y2 <= y1:
                continue
            if _resolve_class_name(names, float(cls_val)) != "product":
                continue
            detections.append(BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2, confidence=score_f))
        return detections


def load_detector(
    model_dir: Path,
    version: str,
    device: str = "cpu",
    imgsz: int = 1024,
    *,
    end2end: bool = False,
    iou: float = 0.6,
    max_det: int = 1000,
) -> Detector:
    """Verify `SHA256SUMS` and load `models/<version>/weights.pt` from the model registry."""
    version_dir = Path(model_dir) / version
    weights = version_dir / "weights.pt"
    verify_weights_checksum(weights, version_dir / "SHA256SUMS")
    return YoloDetector(weights, version, device, imgsz, end2end=end2end, iou=iou, max_det=max_det)
