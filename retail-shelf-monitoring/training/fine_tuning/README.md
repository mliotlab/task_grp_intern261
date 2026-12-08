# YOLO26s Two-Stage Fine-Tuning (Issues #46 & #207)

Reproducible configs and local training notebooks for fine-tuning `yolo26s.pt` (`0: product`) on `sku110k-shelf-v2` at `imgsz=1920`. See [ADR-0004](../../docs/adr/0004-yolo26s-finetuning-strategy.md) (v1 baseline) and [ADR-0007](../../docs/adr/0007-yolo26s-finetuning-v2-strategy.md) (v2 regularized strategy & post-hoc WiSE-FT) for all architecture and hyperparameter decisions, and [`finetune_yolo26s.md`](../../docs/reports/finetune_yolo26s.md) / [`finetune_yolo26s_v2.md`](../../docs/reports/finetune_yolo26s_v2.md) for evaluation results.

> **Local vs. actual training environment:** Files in this folder are packaged for **local reproduction** without Google Colab/Drive orchestration dependencies. Actual project training runs were executed on **Google Colab Pro with an NVIDIA L4 (24 GB) GPU** using the exact same stage hyperparameters, seed (`2026`), `ultralytics==8.4.216`, `train`/`val`-only split isolation, freeze/`BatchNorm2d.eval()` checks, and stripped EMA Stage 2 warm-start (`resume=False`).

## Files

### Fine-Tuning v1 (Issue #46 — ADR-0004)
- `configs/stage1_freeze11.yaml` — Stage 1 (`yolo26s.pt`, `freeze=11`, 10 epochs, `AdamW`, `lr0=1e-3`).
- `configs/stage2_freeze3.yaml` — Stage 2 warm-start from Stage 1 stripped EMA weights (`freeze=3`, 80 epochs, `AdamW`, `lr0=3e-4`, `batch=4`, `nbs=16`).
- `notebooks/train_yolo26s_local.ipynb` — Clean local reproduction notebook for v1.

### Fine-Tuning v2 (Issue #207 — ADR-0007)
- `configs/stage1_v2_freeze11_ep30.yaml` — Stage 1 v2 (`yolo26s.pt`, `freeze=11`, 30 epochs, `close_mosaic=6`, `lrf=0.02`, `batch=4`, `nbs=16`).
- `configs/stage2_v2_freeze5_ep30.yaml` — Stage 2 v2 warm-start from Stage 1 v2 `best_map50` (ep 30, `resume=False`), `freeze=5` (`P1–P3` frozen), 30 epochs, `lr0=1.5e-4`, LLRD (`P4=0.5x`, `P5=0.8x`, `Neck+Head=1.0x`), Decoupled L2-SP (`alpha=1.0`, `layers=5..10`), calibrated `ModelEMA` (`decay=0.99, tau=150`), and `wise_ft` metadata (`0.50 * Stage1_v2_ep30 + 0.50 * Stage2_v2_ep10`).
- `notebooks/train_yolo26s_v2_local.ipynb` — Standalone local reproduction notebook for v2 (LLRD + Decoupled L2-SP + EMA patch + raw FP64 EMA WiSE-FT cell; zero Colab/Drive dependencies).

## Local reproduction steps

1. Prepare `data/sku110k_subset/` via `python training/scripts/prepare_subset.py --config training/configs/data_subset.yaml` (from `retail-shelf-monitoring/`).
2. Install ML dependencies (`pip install -e ".[ml]"` with `ultralytics==8.4.216`).
3. **For v1:** Open `notebooks/train_yolo26s_local.ipynb`, run Stage 1 (`stage1_freeze11.yaml`), then Stage 2 (`stage2_freeze3.yaml`).
4. **For v2:** Open `notebooks/train_yolo26s_v2_local.ipynb`:
   - Run Stage 1 v2 (`CONFIG_NAME = "stage1_v2_freeze11_ep30.yaml"`, set `RUN_TRAIN = True`) to export stripped EMA `best_map50_ema.pt`.
   - Switch to `CONFIG_NAME = "stage2_v2_freeze5_ep30.yaml"` (`MILESTONE_EPOCHS = (10, 20)`) to run regularized Stage 2 v2 and export `epoch_10_ema.pt`.
   - Set `RUN_WISE_FT = True` in the final cell to produce `wiseft_s1ep30_s2ep10_a50.pt` (raw FP64 EMA interpolation without single-image BN recalibration).
5. Set `BATCH_OVERRIDE` if your local GPU has `< 24 GB` VRAM (keeping `nbs=16`). Local run outputs write to `training/fine_tuning/artifacts/` (git-ignored). Never expose the held-out `test` split (200 images) during fine-tuning.
