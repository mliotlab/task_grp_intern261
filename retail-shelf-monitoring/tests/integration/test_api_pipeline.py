from __future__ import annotations

import hashlib
import sys
import types
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import services.api.main as api_main
from services.api.main import (
    app,
    get_analysis_runner,
    get_image_storage,
    get_repository,
    get_settings,
)
from shelfmon.config import Settings
from shelfmon.inference.detector import FakeDetector
from shelfmon.persistence.image_storage import ImageStorage
from shelfmon.persistence.models import Base
from shelfmon.persistence.repository import PersistenceRepository
from shelfmon.pipeline import analyze_image
from shelfmon.postprocess import StoreROI
from shelfmon.schemas import AnalysisResult, BoundingBox


def encode_image(suffix: str = ".png") -> tuple[bytes, np.ndarray]:
    image = np.full((40, 80, 3), 245, dtype=np.uint8)
    success, encoded = cv2.imencode(suffix, image)
    assert success
    return encoded.tobytes(), image


@pytest.fixture
def integrated_api(tmp_path: Path):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    repository = PersistenceRepository(session)
    image_dir = tmp_path / "images"
    storage = ImageStorage(image_dir)
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        image_dir=image_dir,
        max_image_side=40,
        conf_threshold=0.1,
    )
    detector = FakeDetector(
        [BoundingBox(x1=5, y1=4, x2=15, y2=14, confidence=0.95)],
        version="integration-fake",
    )
    empty_detector = FakeDetector([], version="integration-empty")
    roi = StoreROI(shelf_bbox=(0.0, 0.0, 80.0, 40.0))

    def runner(image: np.ndarray, store_id: str) -> AnalysisResult:
        selected_detector = detector
        selected_roi = roi
        if store_id == "EMPTY":
            selected_detector = empty_detector
        elif store_id == "NOSHELF":
            selected_detector = empty_detector
            selected_roi = None
        return analyze_image(
            image,
            store_id,
            selected_detector,
            settings,
            roi=selected_roi,
        )

    app.dependency_overrides.clear()
    app.dependency_overrides[get_analysis_runner] = lambda: runner
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_image_storage] = lambda: storage
    app.dependency_overrides[get_settings] = lambda: settings
    yield TestClient(app), repository, storage, image_dir, settings, detector
    app.dependency_overrides.clear()
    session.close()
    engine.dispose()


def post_analysis(
    client: TestClient,
    store_id: str,
    image_bytes: bytes,
    *,
    filename: str = "shelf.png",
    content_type: str = "image/png",
):
    return client.post(
        "/v1/analyze",
        files={"image": (filename, image_bytes, content_type)},
        data={"store_id": store_id},
    )


def test_real_pipeline_renderer_and_persistence_alert_lifecycle(integrated_api) -> None:
    client, repository, _, image_dir, _, _ = integrated_api
    image_bytes, original = encode_image()

    response = post_analysis(client, "S001", image_bytes)

    assert response.status_code == 200
    result = AnalysisResult.model_validate(response.json())
    assert result.model_version == "integration-fake"
    assert result.product_count == 1
    assert result.boxes[0].model_dump(exclude={"confidence", "label"}) == {
        "x1": 10.0,
        "y1": 8.0,
        "x2": 30.0,
        "y2": 28.0,
    }
    assert result.alert is True

    analysis = repository.get_analysis(result.analysis_id)
    assert analysis is not None
    assert analysis.result_json == result.model_dump(mode="json")
    assert (image_dir / analysis.original_image_path).read_bytes() == image_bytes
    annotated_path = image_dir / analysis.annotated_image_path
    annotated = cv2.imread(str(annotated_path), cv2.IMREAD_COLOR)
    assert annotated is not None
    assert annotated.shape == original.shape
    assert not np.array_equal(annotated, original)

    alerts = client.get("/v1/alerts?status=unresolved").json()
    assert len(alerts) == 1
    assert alerts[0]["analysis_id"] == result.analysis_id
    assert alerts[0]["reason"] == "low_fill"
    assert alerts[0]["status"] == "unresolved"

    resolved = client.patch(f"/v1/alerts/{alerts[0]['alert_id']}", json={"status": "resolved"})
    assert resolved.status_code == 200
    resolved_at = datetime.fromisoformat(resolved.json()["resolved_at"])
    assert resolved_at.tzinfo is not None
    assert resolved_at.utcoffset() == UTC.utcoffset(resolved_at)
    assert client.get("/v1/alerts?status=unresolved").json() == []

    empty_row_response = post_analysis(client, "EMPTY", image_bytes)
    assert empty_row_response.status_code == 200
    empty_row_result = AnalysisResult.model_validate(empty_row_response.json())
    assert empty_row_result.product_count == 0
    assert len(empty_row_result.rows) == 1
    assert empty_row_result.rows[0].boxes == []
    assert empty_row_result.alert is True
    empty_row_alerts = client.get("/v1/alerts?status=unresolved").json()
    assert len(empty_row_alerts) == 1
    assert empty_row_alerts[0]["reason"] == "low_fill"

    no_row_response = post_analysis(client, "NOSHELF", image_bytes)
    assert no_row_response.status_code == 200
    no_row_result = AnalysisResult.model_validate(no_row_response.json())
    assert no_row_result.rows == []
    no_row_alerts = client.get("/v1/alerts?status=unresolved").json()
    assert len(no_row_alerts) == 2
    assert {alert["reason"] for alert in no_row_alerts} == {"low_fill", "no_detection"}


def test_default_api_runner_uses_real_pipeline_and_rescales_boxes(
    integrated_api, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _, _, _, detector = integrated_api
    app.dependency_overrides.pop(get_analysis_runner)
    monkeypatch.setattr(api_main, "_load_detector", lambda *_args: detector)
    image_bytes, _ = encode_image()

    response = post_analysis(client, "S001", image_bytes)

    assert response.status_code == 200
    result = AnalysisResult.model_validate(response.json())
    assert result.model_version == "integration-fake"
    assert result.boxes[0].x1 == 10.0
    assert result.boxes[0].y1 == 8.0
    assert result.boxes[0].x2 == 30.0
    assert result.boxes[0].y2 == 28.0


def test_persistence_failure_cleans_only_current_request_artifacts(integrated_api) -> None:
    client, _, storage, image_dir, _, _ = integrated_api
    image_bytes, image = encode_image()
    sentinel_paths = storage.save("S001", "preserve-me", b"sentinel", image, ".png")
    sentinel_contents = [(image_dir / path).read_bytes() for path in sentinel_paths]

    class FailingRepository:
        def save_analysis(self, *_args, **_kwargs) -> None:
            raise RuntimeError("simulated database failure")

    app.dependency_overrides[get_repository] = lambda: FailingRepository()
    response = post_analysis(client, "S001", image_bytes)

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert [(image_dir / path).read_bytes() for path in sentinel_paths] == sentinel_contents
    remaining_files = {
        path.relative_to(image_dir).as_posix() for path in image_dir.rglob("*") if path.is_file()
    }
    assert remaining_files == set(sentinel_paths)


def test_history_filtering_and_annotated_image_retrieval(
    integrated_api, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repository, _, image_dir, _, _ = integrated_api
    timestamps = iter([datetime(2026, 11, 26, h, 0, tzinfo=UTC) for h in (10, 11, 12)])
    fixed_dt = type(
        "FixedDatetime", (datetime,), {"now": classmethod(lambda _c, _tz=None: next(timestamps))}
    )
    monkeypatch.setattr("shelfmon.pipeline.datetime", fixed_dt)

    png_bytes, _ = encode_image(".png")
    jpg_bytes, _ = encode_image(".jpg")
    r1 = AnalysisResult.model_validate(post_analysis(client, "S001", png_bytes).json())
    r2 = AnalysisResult.model_validate(
        post_analysis(client, "S002", jpg_bytes, filename="s.jpg", content_type="image/jpeg").json()
    )
    r3 = AnalysisResult.model_validate(post_analysis(client, "S001", png_bytes).json())

    all_resp = client.get("/v1/analyses")
    assert all_resp.status_code == 200
    assert [AnalysisResult.model_validate(x) for x in all_resp.json()] == [r3, r2, r1]
    filtered = client.get(
        "/v1/analyses",
        params={
            "store_id": "S001",
            "since": "2026-11-26T10:30:00Z",
            "until": "2026-11-26T12:00:00Z",
            "limit": 1,
        },
    )
    assert filtered.status_code == 200 and [x["analysis_id"] for x in filtered.json()] == [
        r3.analysis_id
    ]
    for bad in (
        {"store_id": "../bad"},
        {"since": "2026-11-26T13:00:00Z", "until": "2026-11-26T12:00:00Z"},
        {"limit": 0},
    ):
        err = client.get("/v1/analyses", params=bad)
        assert err.status_code == 422 and err.json()["error"]["code"] == "VALIDATION_ERROR"

    for res, mime in ((r1, "image/png"), (r2, "image/jpeg")):
        rec = repository.get_analysis(res.analysis_id)
        assert rec is not None
        img = client.get(f"/v1/analyses/{res.analysis_id}/image")
        assert img.status_code == 200 and img.headers["content-type"].startswith(mime)
        assert img.content == (image_dir / rec.annotated_image_path).read_bytes()
        assert (
            cv2.imdecode(np.frombuffer(img.content, dtype=np.uint8), cv2.IMREAD_COLOR) is not None
        )

    assert client.get("/v1/analyses/unknown-id/image").status_code == 404
    r3_rec = repository.get_analysis(r3.analysis_id)
    assert r3_rec is not None
    (image_dir / r3_rec.annotated_image_path).unlink()
    assert client.get(f"/v1/analyses/{r3.analysis_id}/image").status_code == 404

    (image_dir.parent / "outside.png").write_bytes(png_bytes)
    r1_rec = repository.get_analysis(r1.analysis_id)
    assert r1_rec is not None
    r1_rec.annotated_image_path = "../outside.png"
    repository.session.commit()
    traversal = client.get(f"/v1/analyses/{r1.analysis_id}/image")
    assert traversal.status_code == 404 and traversal.json()["error"]["code"] == "NOT_FOUND"


def test_yolo_adapter_preserves_original_coordinates_after_resize(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class TensorLike:
        def __init__(self, data: Any) -> None:
            self._arr = np.asarray(data, dtype=float)

        def detach(self) -> TensorLike:
            return self

        def cpu(self) -> TensorLike:
            return self

        def numpy(self) -> np.ndarray:
            return self._arr

    received_shapes: list[tuple[int, ...]] = []

    class FakeYolo:
        def __init__(self, _weights: str) -> None:
            self.names = {0: "product", 1: "person"}

        def predict(self, image: np.ndarray, **_kwargs: Any) -> list[SimpleNamespace]:
            received_shapes.append(image.shape)
            boxes = SimpleNamespace(
                xyxy=TensorLike([[10.0, 6.0, 30.0, 26.0], [5.0, 5.0, 15.0, 15.0]]),
                conf=TensorLike([0.92, 0.88]),
                cls=TensorLike([0.0, 1.0]),
            )
            return [SimpleNamespace(boxes=boxes, names=self.names)]

    fake_ultralytics = types.ModuleType("ultralytics")
    fake_ultralytics.YOLO = FakeYolo  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "ultralytics", fake_ultralytics)

    model_dir = tmp_path / "models"
    version = "yolo26s-sku110k-stage2-ep20"
    version_dir = model_dir / version
    version_dir.mkdir(parents=True)
    payload = b"dummy-yolo26s"
    (version_dir / "weights.pt").write_bytes(payload)
    (version_dir / "SHA256SUMS").write_text(
        f"{hashlib.sha256(payload).hexdigest()}  weights.pt\n", encoding="utf-8"
    )

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    repository = PersistenceRepository(session)
    image_dir = tmp_path / "images"
    storage = ImageStorage(image_dir)
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        image_dir=image_dir,
        model_dir=model_dir,
        model_version=version,
        device="cpu",
        imgsz=1920,
        yolo_end2end=False,
        yolo_iou=0.6,
        yolo_max_det=1000,
        max_image_side=80,
        conf_threshold=0.3802,
    )

    original = np.full((80, 160, 3), 245, dtype=np.uint8)
    success, encoded = cv2.imencode(".png", original)
    assert success

    app.dependency_overrides.clear()
    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_image_storage] = lambda: storage
    app.dependency_overrides[get_settings] = lambda: settings
    api_main._load_detector.cache_clear()
    try:
        response = post_analysis(TestClient(app), "S001", encoded.tobytes())
        assert response.status_code == 200
        result = AnalysisResult.model_validate(response.json())
        assert received_shapes == [(40, 80, 3)]
        assert result.model_version == version
        assert result.product_count == 1
        assert result.boxes[0].model_dump(exclude={"confidence", "label"}) == {
            "x1": 20.0,
            "y1": 12.0,
            "x2": 60.0,
            "y2": 52.0,
        }

        analysis = repository.get_analysis(result.analysis_id)
        assert analysis is not None
        assert analysis.config_snapshot == {
            "model_version": version,
            "device": "cpu",
            "imgsz": 1920,
            "yolo_end2end": False,
            "yolo_iou": 0.6,
            "yolo_max_det": 1000,
            "conf_threshold": 0.3802,
            "gap_width_multiplier": settings.gap_width_multiplier,
            "fill_rate_alert_threshold": settings.fill_rate_alert_threshold,
            "max_image_side": 80,
        }
        annotated = cv2.imread(str(image_dir / analysis.annotated_image_path), cv2.IMREAD_COLOR)
        assert annotated is not None
        assert annotated.shape == original.shape
    finally:
        api_main._load_detector.cache_clear()
        app.dependency_overrides.clear()
        session.close()
        engine.dispose()
