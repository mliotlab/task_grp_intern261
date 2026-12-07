# Model Card – `yolo26s-sku110k-stage2-ep20`

## Model details

- **Architecture / base model:** `yolo26s.pt` (`9.95M` params, COCO-80 pretrained, single class `0: product`)
- **Version:** `yolo26s-sku110k-stage2-ep20` · **Date:** 02/12/2026 · **Owner:** Phạm Minh Phú, Trần Tất Nguyên (Team AIE-01)
- **Provenance:** Stage 2 epoch 20 (`rsm-stage2-yolo26s-1920-f3/best_map50_95.pt`, stripped EMA, run `20261201-134427-247289`, PR `#138` / issue `#137`)
- **Weights:** [Google Drive file](https://drive.google.com/file/d/1FLq5jok2dyV3uDyCWFtu3GIctFTlSy_t/view) ([direct download](https://drive.google.com/uc?export=download&id=1FLq5jok2dyV3uDyCWFtu3GIctFTlSy_t), [Stage 2 folder](https://drive.google.com/drive/folders/1iLtWh-17ek0nITyT9W9-7kbCU-f3y9CM))
- **SHA-256:** `2dcbc5cec1e65d0eb0724ed018250303b54787c22a6bbfa5f5777e01e82a61f5`
- **License:** **AGPL-3.0 — internal educational use only** (Ultralytics YOLO base model and fine-tuned derivative; SKU-110K dataset for academic/research use)

## Intended use

Dense product bounding-box detection on retail shelf photos in the `retail-shelf-monitoring` API (`POST /v1/analyze`) and pipeline (`shelfmon.pipeline`).

- **Confirmed serving profile:** `DEVICE=cpu`, `IMGSZ=1920`, `MAX_IMAGE_SIDE=1920`, `YOLO_END2END=false` (`one2many` head + NMS), `YOLO_IOU=0.6`, `YOLO_MAX_DET=1000`, `CONF_THRESHOLD=0.3802`, `ultralytics==8.4.216`.
- **Out-of-scope uses:** Commercial distribution without AGPL-3.0 compliance, non-retail scenes, or treating validation metrics below as final held-out NFR-01 / NFR-03 compliance.

## Training data

- **Dataset:** `sku110k-shelf-v2` (`1,000` train / `200` val / `200` held-out test, `seed=2026`, manifest SHA-256 `c18daf36f20b59c210c5a6265c65f024af26dd80ba80ce8215da01dc80fcf22d`).
- **Preprocessing & isolation:** `cv2.INTER_AREA` downscale to `max_side=1920`; held-out `test` split (`200` images) remains unopened and un-evaluated.

## Training procedure

- **Configs:** Two-stage progressive unfreezing (`training/fine_tuning/configs/stage1_freeze11.yaml` 10 epochs `freeze=11` → `training/fine_tuning/configs/stage2_freeze3.yaml` warm-started cleanly with `resume=False`, `freeze=3`, `AdamW`, `lr0=3e-4`, `lrf=0.02`, `weight_decay=5e-3`, `batch=4`, `nbs=16`, `cos_lr=true`, `imgsz=1920`, `max_det=1000`).
- **Environment & budget:** Google Colab NVIDIA L4 (`22.0 GiB` VRAM), Python `3.13.16`, PyTorch `2.14.1+cu130`, Ultralytics `8.4.216`. Epoch 20 selected (`0.84 h` into Stage 2; `3.77 / 10.0` total GPU-hours).

## Evaluation

> **Validation-only metrics** (`common_coco101` evaluator, `imgsz=1920`, `end2end=False`, `iou=0.6`, `max_det=1000`). Held-out `test` (200 images) has **not** been evaluated yet (deferred to Sprint 3 `EVAL_REPORT.md`).

| Metric | Split | Value |
|---|---|---|
| `mAP@0.5` | `val` (200 imgs, 29,533 GT) | `0.9335` |
| `mAP@0.5:0.95` | `val` (200 imgs, 29,533 GT) | `0.6002` |
| `P / R / F1` (`@conf=0.3802`) | `val` (200 imgs) | `0.9042 / 0.8874 / 0.8958` |
| `mAP@0.5` | `val_spike50` (50 imgs, 7,284 GT) | `0.9250` |
| `mAP@0.5:0.95` | `val_spike50` (50 imgs, 7,284 GT) | `0.5976` |
| `P / R / F1` (`@conf=0.4021`) | `val_spike50` (50 imgs) | `0.9022 / 0.8811 / 0.8915` |

## Limitations and biases

- **Pipeline resize vs. report evaluation:** The online API pipeline downscales images exceeding `MAX_IMAGE_SIDE=1920` via `cv2.INTER_AREA` before Ultralytics letterboxing, whereas the report primary table evaluated direct Ultralytics letterboxing (`INTER_AREA` was tested only on `val_spike50` with `end2end=True`).
- **Confidence threshold:** `0.3802` is the validation detection max-F1 threshold from `#138`, not tuned for downstream gap detection (NFR-02).
- **Small objects & CPU latency:** Small boxes (`< 32² px` at `1920`) reached `30.6%` recall at `0.3802` on `val`. CPU `p95` latency for this checkpoint has not been benchmarked against NFR-03 (`<= 5000 ms`).

## How to load

```python
from pathlib import Path
from shelfmon.inference import load_detector

detector = load_detector(
    Path("models"),
    version="yolo26s-sku110k-stage2-ep20",
    device="cpu",
    imgsz=1920,
    end2end=False,
    iou=0.6,
    max_det=1000,
)
```
