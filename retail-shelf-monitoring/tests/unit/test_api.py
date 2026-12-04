from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

import services.api.main as api_main
from services.api.main import (
    app,
    get_analysis_runner,
    get_image_annotator,
    get_image_storage,
    get_repository,
)
from shelfmon.config import Settings, get_settings
from shelfmon.inference.detector import FakeDetector
from shelfmon.persistence.image_storage import ImageStorage
from shelfmon.persistence.repository import normalize_utc
from shelfmon.schemas import AlertResponse, AnalysisResult, BoundingBox, ShelfRow


def sample_result(
    *, analysis_id: str = "analysis-1", alert: bool = False, product_count: int = 1
) -> AnalysisResult:
    boxes = [BoundingBox(x1=1, y1=1, x2=8, y2=8, confidence=0.9)] if product_count else []
    rows = [ShelfRow(index=0, y1=0, y2=10, boxes=boxes, fill_rate=0.5)] if boxes else []
    return AnalysisResult(
        analysis_id=analysis_id,
        store_id="S001",
        created_at=datetime.now(UTC),
        model_version="fake-0",
        product_count=product_count,
        boxes=boxes,
        rows=rows,
        gaps=[],
        fill_rate=0.5 if alert else 1.0,
        alert=alert,
        timings_ms={"inference": 1.0},
    )


@dataclass
class FakeAlert:
    alert_id: str
    analysis_id: str
    reason: str = "low_fill"
    status: str = "unresolved"
    created_at: datetime = datetime(2026, 1, 1, tzinfo=UTC)
    resolved_at: datetime | None = None


class FakeRepository:
    def __init__(self) -> None:
        self.saved: list[tuple[AnalysisResult, str, str, dict[str, Any]]] = []
        self.analyses: dict[str, SimpleNamespace] = {}
        self.alerts: list[FakeAlert] = []
        self.requested_limits: list[int] = []
        self.analysis_queries: list[dict[str, Any]] = []

    def save_analysis(
        self,
        result: AnalysisResult,
        original_image_path: str,
        annotated_image_path: str,
        config_snapshot: dict[str, Any],
    ) -> None:
        self.saved.append((result, original_image_path, annotated_image_path, config_snapshot))
        self.analyses[result.analysis_id] = SimpleNamespace(
            analysis_id=result.analysis_id,
            store_id=result.store_id,
            created_at=result.created_at,
            result_json=result.model_dump(mode="json"),
            annotated_image_path=annotated_image_path,
        )
        if result.alert:
            reason = "no_detection" if not result.rows else "low_fill"
            self.alerts.append(
                FakeAlert(f"alert-{len(self.alerts) + 1}", result.analysis_id, reason=reason)
            )

    def get_analysis(self, analysis_id: str) -> SimpleNamespace | None:
        return self.analyses.get(analysis_id)

    def list_analyses(
        self,
        store_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
    ) -> list[SimpleNamespace]:
        self.analysis_queries.append(
            {"store_id": store_id, "since": since, "until": until, "limit": limit}
        )
        s_utc, u_utc = normalize_utc(since), normalize_utc(until)
        matches = [
            rec
            for rec in self.analyses.values()
            if (store_id is None or rec.store_id == store_id)
            and (s_utc is None or normalize_utc(rec.created_at) >= s_utc)
            and (u_utc is None or normalize_utc(rec.created_at) <= u_utc)
        ]
        matches.sort(key=lambda r: (normalize_utc(r.created_at), r.analysis_id), reverse=True)
        return matches[:limit]

    def list_unresolved_alerts(self, limit: int = 100) -> list[FakeAlert]:
        self.requested_limits.append(limit)
        return [alert for alert in self.alerts if alert.status == "unresolved"][:limit]

    def resolve_alert(self, alert_id: str) -> FakeAlert | None:
        for alert in self.alerts:
            if alert.alert_id == alert_id:
                alert.status = "resolved"
                alert.resolved_at = datetime.now(UTC)
                return alert
        return None


class FailingRepository(FakeRepository):
    def save_analysis(
        self,
        result: AnalysisResult,
        original_image_path: str,
        annotated_image_path: str,
        config_snapshot: dict[str, Any],
    ) -> None:
        raise RuntimeError("simulated database failure")


class FakeImageStorage:
    def __init__(self) -> None:
        self.saved: list[tuple[str, str, bytes, str]] = []
        self.removed: list[tuple[str, ...]] = []

    def save(
        self,
        store_id: str,
        analysis_id: str,
        original_bytes: bytes,
        annotated_image: np.ndarray,
        extension: str,
    ) -> tuple[str, str]:
        self.saved.append((store_id, analysis_id, original_bytes, extension))
        return f"{store_id}/{analysis_id}_original{extension}", (
            f"{store_id}/{analysis_id}_annotated{extension}"
        )

    def remove(self, *relative_paths: str) -> None:
        self.removed.append(relative_paths)

    def resolve_path(self, _relative_path: str) -> Path | None:
        return None


@pytest.fixture
def fake_api_dependencies(api_client: TestClient) -> tuple[FakeRepository, FakeImageStorage]:
    repository = FakeRepository()
    image_storage = FakeImageStorage()
    result = sample_result()

    app.dependency_overrides[get_repository] = lambda: repository
    app.dependency_overrides[get_image_storage] = lambda: image_storage

    def fake_runner(_image: np.ndarray, store_id: str) -> AnalysisResult:
        return result.model_copy(update={"store_id": store_id})

    app.dependency_overrides[get_analysis_runner] = lambda: fake_runner
    app.dependency_overrides[get_image_annotator] = lambda: lambda image, _result: image.copy()
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite+pysqlite:///:memory:", image_dir="/tmp/rsm-test-images"
    )
    yield repository, image_storage
    app.dependency_overrides.clear()


def encode_png() -> bytes:
    success, encoded = cv2.imencode(".png", np.zeros((16, 16, 3), dtype=np.uint8))
    assert success
    return encoded.tobytes()


def test_health(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    response = api_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "model_version" in body


def test_analyze_persists_result_handoff(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    repository, image_storage = fake_api_dependencies
    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "S001"},
    )

    assert response.status_code == 200
    assert response.json()["analysis_id"] == "analysis-1"
    assert len(repository.saved) == 1
    assert repository.saved[0][1:3] == (
        "S001/analysis-1_original.png",
        "S001/analysis-1_annotated.png",
    )
    assert image_storage.saved[0][3] == ".png"
    assert AnalysisResult.model_validate(response.json()).analysis_id == "analysis-1"


@pytest.mark.parametrize(
    ("alert", "product_count", "expected_alert_count", "expected_reason"),
    [(True, 1, 1, "low_fill"), (False, 1, 0, None), (True, 0, 1, "no_detection")],
)
def test_analyze_alert_lifecycle_with_fake_pipeline(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    alert: bool,
    product_count: int,
    expected_alert_count: int,
    expected_reason: str | None,
) -> None:
    result = sample_result(alert=alert, product_count=product_count)
    app.dependency_overrides[get_analysis_runner] = lambda: lambda _image, _store_id: result

    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "S001"},
    )

    assert response.status_code == 200
    assert AnalysisResult.model_validate(response.json()).alert is alert
    alerts = api_client.get("/v1/alerts?status=unresolved").json()
    assert len(alerts) == expected_alert_count
    if expected_reason is not None:
        assert AlertResponse.model_validate(alerts[0]).reason == expected_reason
        assert alerts[0]["status"] == "unresolved"
        resolved = api_client.patch(
            f"/v1/alerts/{alerts[0]['alert_id']}", json={"status": "resolved"}
        )
        assert AlertResponse.model_validate(resolved.json()).resolved_at is not None
        assert api_client.get("/v1/alerts?status=unresolved").json() == []


def test_unavailable_model_returns_503_without_side_effects(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, image_storage = fake_api_dependencies
    real_storage = ImageStorage(tmp_path / "images")
    app.dependency_overrides[get_image_storage] = lambda: real_storage

    def unavailable_model(*_args: object) -> None:
        raise FileNotFoundError("weights unavailable")

    monkeypatch.setattr(api_main, "_load_detector", unavailable_model)
    app.dependency_overrides.pop(get_analysis_runner)

    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "S001"},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ANALYSIS_NOT_READY"
    assert repository.saved == []
    assert image_storage.saved == []
    assert not (tmp_path / "images").exists()


def test_duplicate_analysis_id_returns_conflict_without_changing_existing_images(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    tmp_path: Path,
) -> None:
    repository, _ = fake_api_dependencies
    storage = ImageStorage(tmp_path / "images")
    original_path, annotated_path = storage.save(
        "S001", "analysis-1", b"existing-original", np.zeros((4, 4, 3)), ".png"
    )
    app.dependency_overrides[get_image_storage] = lambda: storage

    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "S001"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ANALYSIS_ID_COLLISION"
    assert (tmp_path / "images" / original_path).read_bytes() == b"existing-original"
    assert (tmp_path / "images" / annotated_path).exists()
    assert repository.saved == []


def test_analyze_requires_image_and_store_id(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    response = api_client.post("/v1/analyze")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    ("filename", "content", "content_type", "expected", "code"),
    [
        ("a.gif", b"GIF89a", "image/gif", 415, "UNSUPPORTED_FORMAT"),
        ("a.jpg", b"not an image", "image/jpeg", 422, "INVALID_IMAGE"),
        ("a.jpg", b"", "image/jpeg", 422, "INVALID_IMAGE"),
        (
            "a.jpg",
            b"0" * (10 * 1024 * 1024 + 1),
            "image/jpeg",
            413,
            "IMAGE_TOO_LARGE",
        ),
    ],
)
def test_bad_inputs_return_standard_4xx(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    filename: str,
    content: bytes,
    content_type: str,
    expected: int,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, image_storage = fake_api_dependencies
    runner = Mock()
    decode = Mock()
    app.dependency_overrides[get_analysis_runner] = lambda: runner
    monkeypatch.setattr(cv2, "imdecode", decode)
    response = api_client.post(
        "/v1/analyze",
        files={"image": (filename, content, content_type)},
        data={"store_id": "S001"},
    )
    assert response.status_code == expected
    assert response.json()["error"]["code"] == code
    decode.assert_not_called()
    runner.assert_not_called()
    assert not image_storage.saved
    assert not repository.saved


@pytest.mark.parametrize("decode_error", [False, True])
def test_analyze_rejects_failed_decode(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    monkeypatch: pytest.MonkeyPatch,
    decode_error: bool,
) -> None:
    repository, image_storage = fake_api_dependencies
    runner = Mock()
    decode = Mock(
        return_value=None, side_effect=cv2.error("decode failed") if decode_error else None
    )
    app.dependency_overrides[get_analysis_runner] = lambda: runner
    monkeypatch.setattr(cv2, "imdecode", decode)

    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "S001"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_IMAGE"
    decode.assert_called_once()
    runner.assert_not_called()
    assert not image_storage.saved
    assert not repository.saved


@pytest.mark.parametrize(("suffix", "mime"), [(".jpg", "image/jpeg"), (".png", "image/png")])
@pytest.mark.parametrize("max_pixels", [255, 256])
def test_analyze_checks_pixel_limit_before_decode(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
    mime: str,
    max_pixels: int,
) -> None:
    repository, image_storage = fake_api_dependencies
    app.dependency_overrides[get_settings] = lambda: Settings(max_image_pixels=max_pixels)
    runner = Mock(wraps=app.dependency_overrides[get_analysis_runner]())
    decode = Mock(wraps=cv2.imdecode)
    app.dependency_overrides[get_analysis_runner] = lambda: runner
    monkeypatch.setattr(cv2, "imdecode", decode)
    success, encoded = cv2.imencode(suffix, np.zeros((16, 16, 3), dtype=np.uint8))
    assert success

    response = api_client.post(
        "/v1/analyze",
        files={"image": (f"shelf{suffix}", encoded.tobytes(), mime)},
        data={"store_id": "S001"},
    )

    if max_pixels == 256:
        assert response.status_code == 200
        decode.assert_called_once()
        runner.assert_called_once()
        assert len(image_storage.saved) == len(repository.saved) == 1
    else:
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "IMAGE_TOO_LARGE"
        decode.assert_not_called()
        runner.assert_not_called()
        assert not image_storage.saved
        assert not repository.saved


@pytest.mark.parametrize("pillow_limit", [100, 200])
def test_analyze_rejects_unsafe_pillow_dimensions(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    monkeypatch: pytest.MonkeyPatch,
    pillow_limit: int,
) -> None:
    repository, image_storage = fake_api_dependencies
    decode = Mock()
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", pillow_limit)
    monkeypatch.setattr(cv2, "imdecode", decode)

    def upload() -> int:
        response = api_client.post(
            "/v1/analyze",
            files={"image": ("shelf.png", encode_png(), "image/png")},
            data={"store_id": "S001"},
        )
        assert response.json()["error"]["code"] == "IMAGE_TOO_LARGE"
        return response.status_code

    if pillow_limit == 200:
        with pytest.warns(Image.DecompressionBombWarning):
            assert upload() == 413
    else:
        assert upload() == 413
    decode.assert_not_called()
    assert not image_storage.saved
    assert not repository.saved


def test_invalid_store_id_is_rejected(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "../outside"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_persistence_failure_removes_saved_images(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    _, image_storage = fake_api_dependencies
    app.dependency_overrides[get_repository] = lambda: FailingRepository()

    response = api_client.post(
        "/v1/analyze",
        files={"image": ("shelf.png", encode_png(), "image/png")},
        data={"store_id": "S001"},
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert len(image_storage.removed) == 1


def test_alert_lifecycle_http_contract(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    repository, _ = fake_api_dependencies
    repository.alerts.append(FakeAlert("alert-1", "analysis-1"))
    alerts_response = api_client.get("/v1/alerts?status=unresolved")
    assert alerts_response.status_code == 200
    assert alerts_response.json()[0]["status"] == "unresolved"

    resolve_response = api_client.patch("/v1/alerts/alert-1", json={"status": "resolved"})
    assert resolve_response.status_code == 200
    assert resolve_response.json()["status"] == "resolved"
    resolved_at = datetime.fromisoformat(
        resolve_response.json()["resolved_at"].replace("Z", "+00:00")
    )
    assert resolved_at.utcoffset() == UTC.utcoffset(resolved_at)
    assert api_client.get("/v1/alerts?status=unresolved").json() == []


def test_unresolved_alert_limit_is_bounded_and_validated(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    repository, _ = fake_api_dependencies
    for index in range(3):
        repository.alerts.append(FakeAlert(f"alert-{index}", f"analysis-{index}"))

    default_response = api_client.get("/v1/alerts")
    limited_response = api_client.get("/v1/alerts?limit=2")
    invalid_response = api_client.get("/v1/alerts?limit=0")
    excessive_response = api_client.get("/v1/alerts?limit=501")

    assert default_response.status_code == 200
    assert len(default_response.json()) == 3
    assert repository.requested_limits[-2:] == [100, 2]
    assert limited_response.status_code == 200
    assert len(limited_response.json()) == 2
    for response in (invalid_response, excessive_response):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_resolve_unknown_alert_returns_404(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
) -> None:
    response = api_client.patch("/v1/alerts/missing", json={"status": "resolved"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_list_analyses_filters_orders_and_limits(
    api_client: TestClient, fake_api_dependencies: tuple[FakeRepository, FakeImageStorage]
) -> None:
    repository, _ = fake_api_dependencies
    for aid, sid, hour in [
        ("a-1", "S001", 10),
        ("a-2", "S002", 11),
        ("a-3", "S001", 12),
        ("a-4", "S001", 13),
    ]:
        dt = datetime(2026, 11, 26, hour, tzinfo=UTC)
        res = sample_result(analysis_id=aid).model_copy(update={"store_id": sid, "created_at": dt})
        repository.save_analysis(res, f"{sid}/{aid}_orig.png", "ann.png", {})

    all_resp = api_client.get("/v1/analyses")
    assert all_resp.status_code == 200
    assert [item["analysis_id"] for item in all_resp.json()] == ["a-4", "a-3", "a-2", "a-1"]
    assert repository.analysis_queries[-1]["limit"] == 100

    filtered = api_client.get(
        "/v1/analyses",
        params={"store_id": "S001", "since": "2026-11-26T10:30:00Z", "limit": 1},
    )
    assert filtered.status_code == 200
    assert [item["analysis_id"] for item in filtered.json()] == ["a-4"]

    exact = api_client.get(
        "/v1/analyses", params={"since": "2026-11-26T12:00:00Z", "until": "2026-11-26T12:00:00Z"}
    )
    assert exact.status_code == 200 and [item["analysis_id"] for item in exact.json()] == ["a-3"]
    assert api_client.get("/v1/analyses", params={"store_id": "UNKNOWN"}).json() == []


def test_list_analyses_rejects_invalid_filters(
    api_client: TestClient, fake_api_dependencies: tuple[FakeRepository, FakeImageStorage]
) -> None:
    bad_range = "since=2026-11-26T13:00:00Z&until=2026-11-26T12:00:00Z"
    bad_mixed = "since=2026-11-26T13:00:00&until=2026-11-26T12:00:00Z"
    queries = ("store_id=../outside", "store_id=", f"store_id={'a' * 65}", "since=not-a-timestamp")
    queries += ("until=2026-13-45T00:00:00Z", bad_range, bad_mixed, "limit=0", "limit=501")
    for query in queries:
        response = api_client.get(f"/v1/analyses?{query}")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_get_annotated_image_returns_stored_jpeg_and_png(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    tmp_path: Path,
) -> None:
    repository, _ = fake_api_dependencies
    image_dir = tmp_path / "images"
    storage = ImageStorage(image_dir)
    app.dependency_overrides[get_image_storage] = lambda: storage
    for idx, (suffix, expected_mime) in enumerate([(".jpg", "image/jpeg"), (".png", "image/png")]):
        aid = f"a-img-{idx}"
        orig_path, ann_path = storage.save(
            "S001", aid, b"orig", np.zeros((8, 8, 3), dtype=np.uint8), suffix
        )
        repository.save_analysis(sample_result(analysis_id=aid), orig_path, ann_path, {})
        response = api_client.get(f"/v1/analyses/{aid}/image")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(expected_mime)
        assert response.content == (image_dir / ann_path).read_bytes()


def test_get_annotated_image_missing_or_traversal_returns_404(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    tmp_path: Path,
) -> None:
    repository, _ = fake_api_dependencies
    image_dir = tmp_path / "images"
    (image_dir / "S001").mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"secret")
    (image_dir / "S001" / "escape.png").symlink_to(outside)
    app.dependency_overrides[get_image_storage] = lambda: ImageStorage(image_dir)

    bad_paths = ("S001/missing.png", "../outside.png", str(outside), "S001/escape.png")
    for idx, bad_path in enumerate(bad_paths):
        repository.save_analysis(
            sample_result(analysis_id=f"bad-{idx}"), "S001/o.png", bad_path, {}
        )

    for target in ("unknown", *(f"bad-{i}" for i in range(len(bad_paths)))):
        response = api_client.get(f"/v1/analyses/{target}/image")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"
        assert str(tmp_path) not in response.text and "outside" not in response.text


@pytest.mark.parametrize(
    "kwargs",
    [
        {"yolo_max_det": 0},
        {"yolo_max_det": -5},
        {"yolo_iou": 0.0},
        {"yolo_iou": -0.1},
        {"yolo_iou": 1.1},
    ],
)
def test_settings_rejects_invalid_yolo_profile(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Settings(**kwargs)


def test_get_analysis_runner_forwards_profile_and_distinct_cache_keys(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_load(model_dir: Path, **kwargs: Any) -> FakeDetector:
        calls.append(((model_dir,), kwargs))
        return FakeDetector(version=f"{kwargs['version']}-{len(calls)}")

    monkeypatch.setattr(api_main, "load_detector", fake_load)
    api_main._load_detector.cache_clear()
    try:
        base = Settings(
            model_dir=tmp_path,
            model_version="yolo26s-sku110k-stage2-ep20",
            device="cpu",
            imgsz=1920,
            yolo_end2end=False,
            yolo_iou=0.6,
            yolo_max_det=1000,
        )
        api_main.get_analysis_runner(base)
        api_main.get_analysis_runner(base)
        assert len(calls) == 1
        assert calls[0] == (
            (tmp_path,),
            {
                "version": "yolo26s-sku110k-stage2-ep20",
                "device": "cpu",
                "imgsz": 1920,
                "end2end": False,
                "iou": 0.6,
                "max_det": 1000,
            },
        )

        for field_update in (
            {"yolo_end2end": True},
            {"yolo_iou": 0.5},
            {"yolo_max_det": 500},
        ):
            api_main.get_analysis_runner(base.model_copy(update=field_update))
        assert len(calls) == 4
    finally:
        api_main._load_detector.cache_clear()


def test_concurrent_first_detector_load_initializes_once(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls = 0

    def slow_load(model_dir: Path, **kwargs: Any) -> FakeDetector:
        nonlocal calls
        calls += 1
        threading.Event().wait(0.05)
        return FakeDetector(version=f"{kwargs['version']}-{model_dir.name}")

    monkeypatch.setattr(api_main, "load_detector", slow_load)
    api_main._load_detector.cache_clear()
    barrier = threading.Barrier(2)
    results: list[Any] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            barrier.wait(timeout=2.0)
            results.append(
                api_main._load_detector(
                    tmp_path, "yolo26s-sku110k-stage2-ep20", "cpu", 1920, False, 0.6, 1000
                )
            )
        except BaseException as exc:  # pragma: no cover - surfaced by assert below
            errors.append(exc)

    try:
        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=2.0)
        t2.join(timeout=2.0)
        assert not errors
        assert calls == 1
        assert len(results) == 2
        assert results[0] is results[1]
    finally:
        api_main._load_detector.cache_clear()


def test_missing_weights_returns_503_without_side_effects(
    api_client: TestClient,
    fake_api_dependencies: tuple[FakeRepository, FakeImageStorage],
    tmp_path: Path,
) -> None:
    repository, image_storage = fake_api_dependencies
    app.dependency_overrides.pop(get_analysis_runner)
    app.dependency_overrides[get_image_storage] = lambda: ImageStorage(tmp_path / "images")
    app.dependency_overrides[get_settings] = lambda: Settings(
        database_url="sqlite+pysqlite:///:memory:",
        image_dir=tmp_path / "images",
        model_dir=tmp_path / "missing-models",
        model_version="yolo26s-sku110k-stage2-ep20",
    )
    api_main._load_detector.cache_clear()
    try:
        response = api_client.post(
            "/v1/analyze",
            files={"image": ("shelf.png", encode_png(), "image/png")},
            data={"store_id": "S001"},
        )
    finally:
        api_main._load_detector.cache_clear()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ANALYSIS_NOT_READY"
    assert repository.saved == []
    assert image_storage.saved == []
    assert not (tmp_path / "images").exists()
