# ADR-0004: YOLO26s two-stage fine-tuning strategy on SKU-110K

**Status:** Proposed · **Date:** 01/12/2026 · **Deciders:** Phạm Minh Phú, Trần Tất Nguyên, Lê Trần Tấn Phát (mentor)

> **Status:** Amended by [ADR-0007](0007-yolo26s-finetuning-v2-strategy.md) (Stage 1 `ep30` convergence schedule, Stage 2 `freeze=5` LLRD/L2-SP/EMA regularization, and post-hoc WiSE-FT). Base `imgsz=1920`, `AdamW`, `nbs=16`, and dense-shelf augmentation choices remain in effect.


## Context

The COCO-pretrained `yolo26s.pt` baseline (`ultralytics==8.4.216`) achieved `mAP@0.5 = 0.3753` (`mAP@0.5:0.95 = 0.1731`) on `val_spike50` ([`baseline_yolo26s.md`](../reports/baseline_yolo26s.md)), far below the **NFR-01** target (`mAP@0.5 >= 0.75` on the 200-image `test` split). Fine-tuning on `sku110k-shelf-v2` (1,000 `train` / 200 `val` / 200 held-out `test`, single class `0: product`, avg `145.5` boxes/image) must also satisfy **NFR-03** (`max_side <= 1920 px`, `p95 <= 2 s` GPU / `<= 5 s` CPU) and **NFR-06** (reproducible configs/seeds within the `<= 10 GPU-hours` budget).

Changing `nc: 80 -> 1` on `yolo26s.pt` re-initializes only `774` of `9,948,638` parameters (`0.0078%` — six final `1×1 Conv2d(128 -> 1)` layers across `P3/8`, `P4/16`, `P5/32` for `one2many` and `one2one`), while `99.99%` of weights are pretrained. Unlike YOLOv8 (backbone `0..9`), YOLO26s has an 11-module backbone (`0..10`) due to `10: C2PSA` attention.

## Options considered

1. **Single-stage full unfreezing at `1024`/`1280` (or `6×1024` tiling) with Ultralytics defaults (`optimizer=auto`, `nbs=64`, default augmentations)**
   - *Pros:* Minimal configuration.
   - *Cons:* Immediate full unfreezing causes feature distortion from randomly initialized head layers (LP-FT, Kumar et al., ICLR 2022). At `1024`/`1280`, `21.1%`/`9.1%` of dense `Q5` boxes fall below Ultralytics' `16 px` STAL candidate floor, while `6×1024` tiling is `1.5×–2.5×` slower and adds tile-border fragmentation. `optimizer=auto` silently ignores `lr0` (`<= 10k` iter forces `AdamW(lr0=0.002)`), `nbs=64` yields only `~16` steps/epoch on 1,000 images, and geometric warps (`degrees`/`perspective`/`mixup`) inflate or blur tightly packed shelf boxes.
2. **Two-stage progressive unfreezing (`freeze=11 -> freeze=3`) at single-pass `imgsz=1920` with explicit `AdamW`, `nbs=16`, `warmup_bias_lr=0.0`, `cos_lr`, `patience=0`, and dense-shelf augmentations**
   - *Pros:* Protects pretrained low-level filters while adapting semantic/attention layers (`P3..C2PSA`), cuts `Q5` sub-`16 px` boxes to `2.0%` while staying faster than tiling (`4.4×` CPU / `13×` GPU headroom vs NFR-03), aligns `close_mosaic` with `E2ELoss` `one2one` decay, and preserves tight inter-product boundaries.
   - *Cons:* Requires two sequential runs (Stage 1 warm-up → Stage 2 warm-start from stripped EMA weights) and `batch=4` (`accumulate=4`) in Stage 2 to fit 24 GB VRAM at `1920 px`.

## Decision

Adopt **Option 2** using `ultralytics==8.4.216`, keeping `test` (200 images) strictly isolated until Sprint 3 evaluation. Actual project training runs execute on **Google Colab (NVIDIA L4 24 GB)**; committed configs and the notebook in `training/fine_tuning/` provide clean local reproduction with identical hyperparameters.

### 1. Two-stage progressive unfreezing (`freeze=11 -> freeze=3`)

Receptive fields measured on `yolo26s.pt` vs median `val` box size at `imgsz=1920` (`62.2×106.2 px`; dense `Q5`: `53.5×69.4 px`):

| Layers | Module | Params | TRF / ERF (px) | Stage 1 | Stage 2 | Rationale |
|---|---|---:|---|---|---|---|
| `0–2` | `Conv` + `C3k2` (`P1/2`, `P2/4`) | 45.6K (0.5%) | `<= 23` / `~8–12` | Frozen | Frozen | Universal edge/gradient filters smaller than 1 item |
| `3–4` | `Conv` + `C3k2` (`P3/8`) | 251K (2.5%) | `63` / `~25–35` | Frozen | Open | Matches `Q5` items & adjacent-item borders (skip → `P3`) |
| `5–6` | `Conv` + `C3k2` (`P4/16`) | 936K (9.4%) | `207` / `~70–100` | Frozen | Open | Covers large items & 3–5 item clusters (skip → `P4`) |
| `7–10` | `P5/32`, `SPPF`, `C2PSA` | 4.21M (42.1%) | `495–Global` | Frozen | Open | Removes COCO-80 bias; adapts shelf-wide context |
| `11–23` | Neck (PAN-FPN) + Dual `Detect` | 4.50M (45.0%) | Multi-scale | Open | Open | Aligns 1-class `one2many`/`one2one` heads first |

- **Stage 1 (`stage1_freeze11.yaml`):** Initialize from `yolo26s.pt`, `freeze=11` (locks `0..10` incl. `C2PSA`; Ultralytics sets frozen `BatchNorm2d` to `.eval()`), `10` epochs to align Neck/Head.
- **Stage 2 (`stage2_freeze3.yaml`):** Warm-start (`resume=False`) from Stage 1's stripped EMA best checkpoint (`best_map50_95`), `freeze=3` (opens `P3/8..Head`), `80` epochs. Keep 3 heads (`P3/P4/P5`) and `end2end=True` (no extra `P2/4` head) to retain pretrained weights and CPU latency budget.

### 2. Single-pass `imgsz=1920` resolution

Measured on all `29,533` `val` boxes (`Q5`: `8,315` boxes) with `cv2.INTER_AREA` resize (RTX 3050 Laptop GPU / Intel CPU):

| Mode | GPU mean / p95 | CPU mean / p95 | NFR-03 (`<= 2s / 5s`) | Short side p10/med (`val`) | `< 16 px` (`val` / `Q5`) |
|---|---:|---:|---|---:|---:|
| Single-pass `1024` | 51.8 / 64.5 ms | 192.4 / 256.7 ms | Pass | 15.7 / 28.2 px | 10.8% / 21.1% |
| Single-pass `1280` | 62.6 / 81.0 ms | 306.7 / 421.7 ms | Pass | 19.6 / 35.3 px | 4.6% / 9.1% |
| **Single-pass `1920`** | **124.7 / 152.7 ms** | **809.4 / 1146.8 ms** | **Pass (`13×` / `4.4×`)** | **29.4 / 52.9 px** | **1.0% / 2.0%** |
| Tiling `E1` (`6×1024`) | 312.2 / 382.4 ms | 1655.1 / 1747.6 ms | Pass (edge splits) | 29.4 / 52.9 px | 1.0% / 2.0% |

Single-pass `1920` beats `6×1024` tiling on latency (portrait `1440×1920` is `2.76M` px vs `6.29M` px and divisible by stride `32` with zero padding), drops `Q5` sub-`16 px` STAL boxes to `2.0%`, and matches `MAX_IMAGE_SIDE = 1920` (`cv2.INTER_AREA`) in `shelfmon/pipeline.py`.

### 3. Optimizer, schedule, loss gains, and dense-shelf augmentations

- **Explicit `AdamW` & `warmup_bias_lr=0.0`:** Avoids `optimizer=auto` ignoring `lr0` (`<= 10k` iter) and prevents Ultralytics' default `warmup_bias_lr=0.1` (`333×` Stage 2 `lr0=3e-4`) from corrupting Stage 1 biases. `MuSGD` is deferred because Ultralytics targets it at `> 10k` iter runs.
- **`nbs=16` (effective batch 16):** Yields `~62` steps/epoch (`~640` steps S1, `~5,000` steps S2) with `~2,330+` boxes/step (`5×` COCO density) and brings `ModelEMA` decay into `0.85–0.92` by late Stage 2. Stage 2 uses `batch=4` (`accumulate=4`) to fit Colab L4 24 GB VRAM (`~15–16.5 GiB`).
- **`cos_lr=true`, `patience=0`, `close_mosaic=2` (S1) / `15` (S2):** Disables early stopping (which only tracks `mAP@0.5:0.95` and can cut runs before `close_mosaic`) so Mosaic turns off for the final ~19–20% epochs exactly as `E2ELoss` shifts weight to `one2one` (`0.78 -> 0.90`).
- **Loss & augmentations:** Keep `box=7.5`, `cls=0.5`, `dfl=1.5` (YOLO26 `reg_max=1` reuses `dfl` as normalized L1 side loss; `cls` calibrates 1-class `one2one` ranking). Keep `mosaic=1.0`, `fliplr=0.5`, `scale=0.5`, `translate=0.1`, `hsv=0.015/0.6/0.4`. Set `flipud`, `degrees`, `shear`, `perspective` (`100%`-applied and `3×` stronger at `1920`), `mixup`, `cutmix`, `copy_paste`, and `erasing` to `0.0`.

| Key `train:` params | `stage1_freeze11.yaml` | `stage2_freeze3.yaml` |
|---|---|---|
| `imgsz` / `batch` / `nbs` / `max_det` | `1920` / `8` / `16` / `1000` | `1920` / `4` / `16` / `1000` |
| `freeze` / `epochs` / `close_mosaic` / `patience` | `11` / `10` / `2` / `0` | `3` / `80` / `15` / `0` |
| `optimizer` / `lr0` / `lrf` / `weight_decay` | `AdamW` / `1e-3` / `0.1` / `1e-3` | `AdamW` / `3e-4` / `0.02` / `5e-3` |
| `warmup_epochs` / `warmup_bias_lr` / `cos_lr` / `seed` | `1.0` / `0.0` / `true` / `2026` | `3.0` / `0.0` / `true` / `2026` |

## Consequences

- Training hyperparameters and lineage SHA-256 hashes are versioned in `training/fine_tuning/configs/stage1_freeze11.yaml` and `stage2_freeze3.yaml`, reproducible locally via `training/fine_tuning/notebooks/train_yolo26s_local.ipynb` while actual runs use Colab L4.
- Post-training inference choices (testing lower `imgsz` such as `1536`/`1280`, `end2end=True` vs `one2many+NMS`, ONNX/OpenVINO) remain flexible on `val`, while `test` stays locked for Sprint 3 `EVAL_REPORT.md` and `MODEL_CARD.md`.
- Optional ablations (`freeze=5`, `freeze=0`, `MuSGD`) can reuse the exact Stage 1 stripped EMA checkpoint without altering this baseline strategy.
