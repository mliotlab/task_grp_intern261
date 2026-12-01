# YOLO26s Two-Stage Fine-Tuning (Issue #46)

Reproducible configs and local training notebook for fine-tuning `yolo26s.pt` (`0: product`) on `sku110k-shelf-v2` at `imgsz=1920`. See [ADR-0004](../../docs/adr/0004-yolo26s-finetuning-strategy.md) for all architecture and hyperparameter decisions.

> **Local vs. actual training environment:** Files in this folder are packaged for **local reproduction** without Google Colab/Drive orchestration dependencies. Actual project training runs were executed on **Google Colab Pro with an NVIDIA L4 (24 GB) GPU** using the exact same stage hyperparameters, seed (`2026`), `ultralytics==8.4.216`, `train`/`val`-only split isolation, freeze/`BatchNorm2d.eval()` checks, and stripped EMA Stage 2 warm-start (`resume=False`).

## Files

- `configs/stage1_freeze11.yaml` — Stage 1 (`yolo26s.pt`, `freeze=11`, 10 epochs, `AdamW`, `lr0=1e-3`).
- `configs/stage2_freeze3.yaml` — Stage 2 warm-start from Stage 1 stripped EMA weights (`freeze=3`, 80 epochs, `AdamW`, `lr0=3e-4`, `batch=4`, `nbs=16` for L4 24 GB).
- `notebooks/train_yolo26s_local.ipynb` — Clean local reproduction notebook reading the YAML configs directly (no Colab/Drive workflow code).

## Local reproduction steps

1. Prepare `data/sku110k_subset/` via `python training/scripts/prepare_subset.py --config training/configs/data_subset.yaml` (from `retail-shelf-monitoring/`).
2. Install ML dependencies (`pip install -e ".[ml]"` with `ultralytics==8.4.216`).
3. Open `notebooks/train_yolo26s_local.ipynb`: run Stage 1 (`CONFIG_NAME = "stage1_freeze11.yaml"`, set `RUN_TRAIN = True`), then switch to `CONFIG_NAME = "stage2_freeze3.yaml"` to warm-start from Stage 1's exported `best_ema.pt`. Set `BATCH_OVERRIDE` if your local GPU has `< 24 GB` VRAM (keeping `nbs=16`).
4. Local run outputs write to `training/fine_tuning/artifacts/` (git-ignored). Never expose the held-out `test` split (200 images) during fine-tuning.
