from __future__ import annotations

import hashlib
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from shelfmon.inference.detector import YoloDetector, load_detector, verify_weights_checksum
from shelfmon.schemas import BoundingBox

_DEFAULT = object()


class _T:
    def __init__(self, data: Any) -> None:
        self._arr = np.asarray(data, dtype=float)

    def detach(self) -> _T:
        return self

    def cpu(self) -> _T:
        return self

    def numpy(self) -> np.ndarray:
        return self._arr


def _res(
    xyxy: Any = None, conf: Any = None, cls: Any = None, names: Any = _DEFAULT
) -> list[SimpleNamespace]:
    boxes = SimpleNamespace(
        xyxy=_T(np.zeros((0, 4)) if xyxy is None else xyxy),
        conf=_T([] if conf is None else conf),
        cls=_T([] if cls is None else cls),
    )
    return [SimpleNamespace(boxes=boxes, names={0: "product"} if names is _DEFAULT else names)]


def _stub_yolo(
    monkeypatch: pytest.MonkeyPatch, predict_fn: Any, names: Any = _DEFAULT
) -> list[str]:
    constructed: list[str] = []

    class FakeModel:
        def __init__(self, weights_path: str) -> None:
            constructed.append(weights_path)
            self.names = {0: "product"} if names is _DEFAULT else names

        def predict(self, image: np.ndarray, **kwargs: Any) -> Any:
            return predict_fn(image, **kwargs)

    module = types.ModuleType("ultralytics")
    module.YOLO = FakeModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "ultralytics", module)
    return constructed


def test_detect_passes_prediction_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[np.ndarray, dict[str, Any]]] = []
    _stub_yolo(monkeypatch, lambda img, **kw: calls.append((img, kw)) or _res())
    prof = dict(device="cpu", imgsz=1920, end2end=False, iou=0.6, max_det=1000)
    det = YoloDetector(tmp_path / "weights.pt", "yolo26s-sku110k-stage2-ep20", **prof)
    img = np.zeros((32, 48, 3), dtype=np.uint8)
    assert det.detect(img, conf=0.3802) == []
    assert len(calls) == 1 and calls[0][0] is img
    assert calls[0][1] == {"conf": 0.3802, "verbose": False, **prof}


def test_detect_maps_product_boxes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    res = _res([[10.5, 20.0, 50.5, 80.0], [60.0, 10.0, 90.0, 40.0]], [0.92, 0.55], [0, 0], None)
    _stub_yolo(monkeypatch, lambda _img, **_kw: res, names=["product"])
    boxes = YoloDetector(tmp_path / "weights.pt", "v1").detect(np.zeros((100, 100, 3), np.uint8))
    assert boxes == [
        BoundingBox(x1=10.5, y1=20.0, x2=50.5, y2=80.0, confidence=0.92, label="product"),
        BoundingBox(x1=60.0, y1=10.0, x2=90.0, y2=40.0, confidence=0.55, label="product"),
    ]


def test_detect_empty_boxes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _stub_yolo(monkeypatch, lambda _img, **_kw: _res())
    assert YoloDetector(tmp_path / "weights.pt", "v1").detect(np.zeros((20, 20, 3), np.uint8)) == []


def test_detect_rejects_invalid_boxes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    b = [1.0, 1.0, 10.0, 10.0]
    xyxy = [[10.0, 12.0, 30.0, 42.0], [np.nan, 1, 10, 10], [1, 1, np.inf, 10], b, b, b]
    xyxy += [[5, 5, 5, 15], [20, 5, 10, 15], b, b, b]
    confs = [0.85, 0.9, 0.9, np.nan, 1.2, -0.1, 0.9, 0.9, 0.9, 0.9, 0.9]
    classes = [0, 0, 0, 0, 0, 0, 0, 0, 1, 99, 0.5]
    res = _res(xyxy, confs, classes, {0: "product", 1: "person"})
    _stub_yolo(monkeypatch, lambda _img, **_kw: res)
    assert YoloDetector(tmp_path / "weights.pt", "v1").detect(np.zeros((50, 50, 3), np.uint8)) == [
        BoundingBox(x1=10.0, y1=12.0, x2=30.0, y2=42.0, confidence=0.85)
    ]


def test_init_requires_product_class(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bad = [({0: "person", 1: "bicycle"}, "product"), (["person", "bicycle"], "product")]
    bad += [({}, "product"), ((), "product"), (None, "class name mapping"), ("product", "mapping")]
    for bad_names, pattern in bad:
        _stub_yolo(monkeypatch, lambda _img, **_kw: _res(), names=bad_names)
        with pytest.raises(ValueError, match=pattern):
            YoloDetector(tmp_path / "weights.pt", "v1")


def test_detect_invalid_output_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    no_cls = SimpleNamespace(xyxy=_T([[0, 0, 1, 1]]), conf=_T([0.9]))
    bad = [None, [], [SimpleNamespace(), SimpleNamespace()], [SimpleNamespace(boxes=None)]]
    bad += [[SimpleNamespace(boxes=no_cls, names={0: "product"})], _res([[0, 0, 1]], [0.9], [0])]
    bad += [_res([[0, 0, 1, 1]], [0.9, 0.8], [0]), _res(names="invalid"), _res(names={0: "person"})]
    current: list[Any] = [None]
    _stub_yolo(monkeypatch, lambda _img, **_kw: current[0])
    det = YoloDetector(tmp_path / "weights.pt", "v1")
    for raw_results in bad:
        current[0] = raw_results
        with pytest.raises(ValueError):
            det.detect(np.zeros((20, 20, 3), np.uint8))
    det.model.names = None
    current[0] = _res(names=None)
    with pytest.raises(ValueError):
        det.detect(np.zeros((20, 20, 3), np.uint8))


def test_predict_is_serialized(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    state = {"in_flight": 0, "max": 0, "calls": 0}
    lock, entered = threading.Lock(), threading.Event()

    def slow_predict(_img: np.ndarray, **_kw: Any) -> list[SimpleNamespace]:
        with lock:
            state["calls"] += 1
            state["in_flight"] += 1
            state["max"] = max(state["max"], state["in_flight"])
            first = state["calls"] == 1
        if first:
            entered.set()
            threading.Event().wait(0.05)
        with lock:
            state["in_flight"] -= 1
        return _res()

    _stub_yolo(monkeypatch, slow_predict)
    det = YoloDetector(tmp_path / "weights.pt", "v1")
    img, errors = np.zeros((20, 20, 3), np.uint8), []

    def worker(wait: bool) -> None:
        try:
            if wait:
                assert entered.wait(timeout=2.0)
            assert det.detect(img) == []
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(w,)) for w in (False, True)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=2.0)
    assert not errors and state["calls"] == 2 and state["max"] == 1


def test_load_checks_hash_before_yolo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    yolo_calls = _stub_yolo(monkeypatch, lambda _img, **_kw: [])
    vdir = tmp_path / "v1"
    vdir.mkdir()
    weights, manifest, payload = vdir / "weights.pt", vdir / "SHA256SUMS", b"verified-weights"
    h = hashlib.sha256(payload).hexdigest()
    manifest.write_text(f"{h}  weights.pt\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        load_detector(tmp_path, "v1")
    weights.write_bytes(payload)
    manifest.unlink()
    with pytest.raises(FileNotFoundError):
        load_detector(tmp_path, "v1")
    bad = ["\n", f"{h}  weights.pt\n{h}  extra.pt\n", "not-a-sha256  weights.pt\n"]
    bad += [f"{h}  other.pt\n", f"{h}  ./weights.pt\n", f"{'0' * 64}  weights.pt\n"]
    for txt in bad:
        manifest.write_text(txt, encoding="utf-8")
        with pytest.raises(ValueError):
            load_detector(tmp_path, "v1")
    with pytest.raises(ValueError):
        verify_weights_checksum(weights, manifest)
    assert yolo_calls == []


def test_load_verified_weights(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    constructed = _stub_yolo(monkeypatch, lambda _img, **_kw: [])
    ver = "yolo26s-sku110k-stage2-ep20"
    vdir = tmp_path / ver
    vdir.mkdir()
    weights, payload = vdir / "weights.pt", b"weights"
    weights.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (vdir / "SHA256SUMS").write_text(f"{digest}  weights.pt\n", encoding="utf-8")
    prof = dict(device="cpu", imgsz=1920, end2end=False, iou=0.6, max_det=1000)
    det = load_detector(tmp_path, ver, **prof)
    assert constructed == [str(weights)] and isinstance(det, YoloDetector)
    assert (det.version, det.device, det.imgsz) == (ver, "cpu", 1920)
    assert (det.end2end, det.iou, det.max_det) == (False, 0.6, 1000)
