from __future__ import annotations

import importlib
import sys
from datetime import UTC, datetime
from typing import Any

import pytest

from shelfmon.schemas import AnalysisResult, BoundingBox
from tests.smoke.real_yolo_upload import validate_smoke_response


def _smoke_payload(**overrides: Any) -> dict[str, Any]:
    result = AnalysisResult(
        analysis_id="abc123",
        store_id="REAL_YOLO_SMOKE",
        created_at=datetime.now(UTC),
        model_version="yolo26s-sku110k-stage2-ep20",
        product_count=1,
        boxes=[BoundingBox(x1=10.0, y1=12.0, x2=50.0, y2=48.0, confidence=0.88)],
        rows=[],
        gaps=[],
        fill_rate=0.5,
        alert=True,
        timings_ms={"inference": 10.0},
    )
    payload = result.model_dump(mode="json")
    payload.update(overrides)
    return payload


def test_smoke_module_import_is_lightweight(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "ultralytics", raising=False)
    monkeypatch.delitem(sys.modules, "tests.smoke.real_yolo_upload", raising=False)
    importlib.import_module("tests.smoke.real_yolo_upload")
    assert "ultralytics" not in sys.modules


def test_validate_smoke_response_accepts_valid_result() -> None:
    assert (
        validate_smoke_response(
            _smoke_payload(), "yolo26s-sku110k-stage2-ep20", image_size=(100, 100)
        )
        == "abc123"
    )


@pytest.mark.parametrize(
    ("overrides", "image_size"),
    [
        ({"model_version": "fake-0"}, None),
        ({"analysis_id": "   "}, None),
        ({"product_count": 0, "boxes": []}, None),
        ({"product_count": 2}, None),
        ({"boxes": "not-a-list"}, None),
        ({}, (40, 100)),
    ],
)
def test_validate_smoke_response_rejects_invalid_payload(
    overrides: dict[str, Any], image_size: tuple[int, int] | None
) -> None:
    with pytest.raises(ValueError):
        validate_smoke_response(
            _smoke_payload(**overrides), "yolo26s-sku110k-stage2-ep20", image_size=image_size
        )


def test_validate_smoke_response_rejects_non_dict() -> None:
    with pytest.raises(ValueError):
        validate_smoke_response(["not-a-dict"], "yolo26s-sku110k-stage2-ep20")  # type: ignore[arg-type]
