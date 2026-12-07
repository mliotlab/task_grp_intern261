"""Opt-in HTTP real-YOLO smoke check against a running Compose API + PostgreSQL stack."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

from shelfmon.schemas import AnalysisResult

_IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


def validate_smoke_response(
    payload: dict[str, Any],
    expected_model_version: str,
    *,
    image_size: tuple[int, int] | None = None,
) -> str:
    """Validate a `POST /v1/analyze` payload and return its `analysis_id`."""
    if not isinstance(payload, dict):
        raise ValueError("Smoke response payload must be a JSON object")

    result = AnalysisResult.model_validate(payload)
    if not result.analysis_id.strip():
        raise ValueError("Smoke response is missing analysis_id")
    if result.model_version != expected_model_version:
        raise ValueError(
            f"Expected model_version {expected_model_version!r}, got {result.model_version!r}"
        )
    if result.product_count <= 0:
        raise ValueError(f"Expected positive product_count, got {result.product_count}")
    if len(result.boxes) != result.product_count:
        raise ValueError(
            f"product_count ({result.product_count}) does not match boxes ({len(result.boxes)})"
        )

    width, height = image_size if image_size is not None else (None, None)
    for box in result.boxes:
        if not all(math.isfinite(v) for v in (box.x1, box.y1, box.x2, box.y2, box.confidence)):
            raise ValueError("Smoke response contains non-finite bounding box values")
        if box.x1 < 0.0 or box.y1 < 0.0:
            raise ValueError("Smoke response contains negative box coordinates")
        if width is not None and height is not None and (box.x2 > width or box.y2 > height):
            raise ValueError("Smoke response contains out-of-bounds box coordinates")

    return result.analysis_id


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Opt-in HTTP real-YOLO smoke check.")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--store-id", default="REAL_YOLO_SMOKE")
    args = parser.parse_args(argv)

    import cv2
    import httpx
    import numpy as np
    from sqlalchemy.orm import Session

    from shelfmon.config import get_settings
    from shelfmon.persistence.database import get_engine
    from shelfmon.persistence.repository import PersistenceRepository

    image_path: Path = args.image
    if not image_path.is_file():
        raise FileNotFoundError(f"Smoke validation image not found: {image_path}")
    content_type = _IMAGE_MIME_TYPES.get(image_path.suffix.lower())
    if content_type is None:
        raise ValueError(f"Unsupported smoke image format: {image_path.suffix}")

    image_bytes = image_path.read_bytes()
    decoded = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if decoded is None:
        raise ValueError(f"Could not decode smoke image: {image_path}")
    orig_h, orig_w = decoded.shape[:2]

    settings = get_settings()
    engine = get_engine(settings.database_url)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        raise AssertionError("Real-YOLO smoke must verify PostgreSQL persistence, not SQLite")

    try:
        with httpx.Client(timeout=300.0) as client:
            response = client.post(
                f"{args.api_url.rstrip('/')}/v1/analyze",
                files={"image": (image_path.name, image_bytes, content_type)},
                data={"store_id": args.store_id},
            )
        if response.status_code != 200:
            raise RuntimeError(
                f"POST /v1/analyze failed with HTTP {response.status_code}: {response.text}"
            )

        payload = response.json()
        analysis_id = validate_smoke_response(
            payload, settings.model_version, image_size=(orig_w, orig_h)
        )
        print(
            f"PASS HTTP: analysis_id={analysis_id} "
            f"model_version={payload['model_version']} product_count={payload['product_count']}"
        )

        with Session(engine) as session:
            analysis = PersistenceRepository(session).get_analysis(analysis_id)
        if analysis is None:
            raise AssertionError(f"Analysis {analysis_id} is missing from PostgreSQL")
        if analysis.store_id != args.store_id:
            raise AssertionError(
                f"PostgreSQL store_id mismatch: expected {args.store_id!r}, "
                f"got {analysis.store_id!r}"
            )
        if analysis.model_version != settings.model_version:
            raise AssertionError(
                f"PostgreSQL model_version mismatch: expected {settings.model_version!r}, "
                f"got {analysis.model_version!r}"
            )
        if analysis.product_count != payload["product_count"]:
            raise AssertionError(
                f"PostgreSQL product_count mismatch: expected {payload['product_count']}, "
                f"got {analysis.product_count}"
            )

        original_path = settings.image_dir / analysis.original_image_path
        annotated_path = settings.image_dir / analysis.annotated_image_path
        if not original_path.is_file():
            raise AssertionError(f"Original image missing at {original_path}")
        if not annotated_path.is_file():
            raise AssertionError(f"Annotated image missing at {annotated_path}")
        print(
            f"PASS PostgreSQL: analysis_id={analysis_id} "
            f"store_id={analysis.store_id} product_count={analysis.product_count}"
        )

        annotated = cv2.imread(str(annotated_path), cv2.IMREAD_COLOR)
        if annotated is None:
            raise AssertionError(f"Could not decode annotated image at {annotated_path}")
        if annotated.shape[:2] != (orig_h, orig_w):
            raise AssertionError(
                f"Annotated dimensions {annotated.shape[:2]} != original {(orig_h, orig_w)}"
            )
        print(f"PASS Annotation: path={analysis.annotated_image_path} size={orig_w}x{orig_h}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
