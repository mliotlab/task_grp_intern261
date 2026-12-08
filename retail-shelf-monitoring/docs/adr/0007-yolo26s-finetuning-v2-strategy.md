# ADR-0007: Regularized YOLO26s fine-tuning v2 strategy and post-hoc WiSE-FT

**Status:** Proposed · **Date:** 08/12/2026 · **Deciders:** Phạm Minh Phú, Trần Tất Nguyên, Lê Trần Tấn Phát (mentor)

> Amends [ADR-0004](0004-yolo26s-finetuning-strategy.md) (`freeze=11 -> freeze=3` schedule and Stage 2 regularization/selection) for Issue `#207`. All base choices in ADR-0004 (`ultralytics==8.4.216`, single-pass `imgsz=1920`, `AdamW`, `nbs=16`, `warmup_bias_lr=0.0`, dense-shelf augmentations, `test`-split isolation, and `<= 10 GPU-hours` budget) remain unchanged.

## Context

Under [ADR-0004](0004-yolo26s-finetuning-strategy.md), Fine-Tuning v1 (`stage1_freeze11.yaml` 10 ep → `stage2_freeze3.yaml` 80 ep) lifted `val_spike50` `mAP@0.5` from `0.3753` to `0.9250` (`val`: `0.9335 / 0.6002 / F1=0.8958` at `ep20 o2m iou=0.6`, [`finetune_yolo26s.md`](../reports/finetune_yolo26s.md)). However, two structural failure modes appeared in Stage 2 v1 (`freeze=3`, `9.90M` trainable params on only `1,000` training images):

1. **Under-converged Stage 1 warm-up:** Stopping Stage 1 at 10 epochs (`lrf=0.1`) left Neck+Head validation loss still falling steeply (`val/cls=0.61` vs `0.55` at convergence), forcing Stage 2 to absorb large gradient shocks into freshly unfrozen backbone layers.
2. **Severe Stage 2 overfitting (`ep20 -> ep80`):** Opening `P3/8` (`layers 3–4`) alongside `P4/P5` with uniform `lr0=3e-4` over 80 epochs drove `train/val` loss divergence to `+0.207 box / +0.209 cls` by `ep80`, degraded `val` `mAP@0.5:0.95` by `-0.0096` (`0.5930 -> 0.5834` in `o2o`), collapsed `small`-object Recall@0.001 (`70.8% -> 62.0%`), and caused heavy backbone drift (`P4: 26.1% -> 36.4%`, `P5: 29.4% -> 45.2%`).
3. **Inactive Ultralytics `ModelEMA` on small datasets:** Inspecting Ultralytics `ModelEMA(decay=0.9999, tau=2000)` revealed that on `1,000` images (`nbs=16` → `62.5` optimizer steps/epoch), effective EMA decay is `d(t) = 0.9999 * (1 - exp(-t / 2000))`. Even after 30 epochs (`1,875` steps), `d(t)` only reaches `0.6197` (half-life `~0.03` epochs), leaving EMA essentially turned off.

Issue `#207` investigates whether a principled small-dataset regularization package eliminates Stage 2 overfitting, improves localization (`mAP@0.5:0.95`) within the `10 GPU-hour` budget, and translates to downstream Post-Processing v2 gap detection ([ADR-0005](0005-two-stage-gap-detection-v2.md), [ADR-0006](0006-stage2-gap-verification.md)).

## Options considered

### Option A – Keep Fine-Tuning v1 as-is (`ADR-0004`, `ep20 o2m iou=0.6`)

- ✅ Pros: Zero additional GPU budget spent (`3.77 / 10.0 h`); already exceeds NFR-01 (`>= 0.75`) by a wide margin and passes NFR-02 (`P=0.7727, R=0.7391, F1=0.7556`) with Post-Processing v2 `split` mode on `roboflow_v4/valid`.
- ❌ Cons: Leaves Stage 2 overfitting undiagnosed and unmitigated; does not test whether higher box tightness (`mAP@0.5:0.95`) improves downstream row clustering and gap detection.

### Option B – Longer Stage 1 (`30 ep`) + vanilla Stage 2 (`freeze=5`, lower uniform `lr0`, early stop)

- ✅ Pros: Zero custom trainer code; freezes `P3/8` (`0..4`) to protect small-object boundaries.
- ❌ Cons: Uniform `lr0` across `P4`, `P5`, and Neck+Head still risks oscillating converged Stage 1 Neck+Head weights (or starving semantic `P5/C2PSA` adaptation); standard L2 weight decay shrinks backbone weights toward `0` rather than pretrained anchors; Ultralytics `ModelEMA(tau=2000)` remains ineffective over 30 epochs.

### Option C – Two-stage v2 with full Stage 1 convergence (`30 ep`), surgical Stage 2 (`freeze=5`) + LLRD + Decoupled L2-SP + calibrated EMA, and post-hoc WiSE-FT

- ✅ Pros: Grounded in small-dataset transfer-learning literature — LP-FT (Kumar et al., ICLR 2022, https://arxiv.org/abs/2202.10054, accessed 2026-12-07), Surgical Fine-Tuning (Lee et al., ICLR 2023, https://arxiv.org/abs/2210.11466, accessed 2026-12-07), L2-SP (Li et al., ICML 2018, https://arxiv.org/abs/1802.01483, accessed 2026-12-07), SWA Object Detection (Zhang et al., CVPR 2021, https://arxiv.org/abs/2012.12645, accessed 2026-12-07), and WiSE-FT (Wortsman et al., CVPR 2022, https://arxiv.org/abs/2109.01903, accessed 2026-12-07). Strictly separates Stage 1 convergence from anchored Stage 2 adaptation, activates real multi-epoch EMA smoothing, and enables zero-cost weight-space ensembling (WiSE-FT / SWA) across milestones.
- ❌ Cons: Requires custom `DetectionTrainer` overrides (`build_rsm_optimizer`, decoupled `lerp_` L2-SP step, EMA patch inside `_setup_train()`) and `+2.20 GPU-hours` (`5.97 / 10.0 h` cumulative).

## Decision

Adopt **Option C** for YOLO26s Fine-Tuning v2 (Issue `#207`), using **raw FP64 EMA WiSE-FT** as the best-balanced product detector, while **explicitly decoupling product-detector ranking from downstream Post-Processing v2 working-detector selection**.

### 1. Stage 1 v2 (`stage1_v2_freeze11_ep30.yaml`) — Full Neck+Head convergence

- Keep `freeze=11` (`0..10` incl. `C2PSA` locked; `40/40` frozen `BatchNorm2d` verified `.eval()`), `AdamW`, `lr0=1e-3`, `weight_decay=1e-3`, `nbs=16`.
- Extend `epochs: 10 -> 30`, `close_mosaic: 2 -> 6`, `lrf: 0.1 -> 0.02`, and set `batch=4` (`accumulate=4`) to eliminate L4 24 GB TAL allocator OOM stalls.
- Export stripped EMA `best_map50.pt` (`ep30`, SHA-256 `f34bad9130e2...`) as the clean Stage 2 warm-start anchor (`resume=False`).

### 2. Stage 2 v2 (`stage2_v2_freeze5_ep30.yaml`) — Surgical `freeze=5` + LLRD + Decoupled L2-SP + Calibrated EMA

- **Surgical unfreeze (`freeze=5`):** Lock `P1–P3` (`layers 0..4`, `296,640` params, `11/11` frozen `BatchNorm2d` verified `.eval()`) to preserve fine-grained small-item borders; unfreeze `P4` (`5..6`), `P5/SPPF/C2PSA` (`7..10`), and Neck+Head (`11..23`) (`9,651,998` trainable params) for `30` epochs (`close_mosaic=6`, `lr0=1.5e-4`, `lrf=0.02`, `warmup_epochs=2.0`, `weight_decay=5e-3`).
- **Layer-wise Learning Rate Decay (LLRD):** 9 deterministic parameter groups (keeping `pg0` as base weights `lr_mult=1.0` so Ultralytics scheduler/logging contracts remain intact): `P4 (L5–6) = 0.5×`, `P5/SPPF/C2PSA (L7–10) = 0.8×`, `Neck+Head (L11–23) = 1.0×`.
- **Decoupled L2-SP (`alpha=1.0`, `layers=[5..10]`):** Anchor `29` backbone weight tensors (`5,130,496` params) to Stage 1 v2 `ep30` (`θ₀`) via decoupled update `param.data.lerp_(anchor, lr * alpha)` after each optimizer step, constraining relative backbone drift to `P4: 5.1%–7.1%` and `P5: 7.5%–10.9%` (vs. v1's `26%–45%`).
- **Calibrated `ModelEMA` (`ema_decay=0.99`, `ema_tau=150`):** Patched inside `RsmDetectionTrainer._setup_train()` *after* `super()._setup_train()` (preventing Ultralytics' `_load_checkpoint_state()` from resetting EMA on resume), giving a `~1.1`-epoch smoothing half-life across `1,993` EMA updates.

### 3. Post-hoc WiSE-FT & inference selection (no single-image BN recalibration)

- **Raw FP64 EMA averaging wins over BN recalibration:** Repo ablations on `val_spike50` proved that single-image (`batch=1`) train-only BN recalibration degrades `mAP@0.5:0.95` by `-0.0077` to `-0.0098` (destroying smooth 1,993-step EMA running stats). Therefore, WiSE-FT merges stripped EMA checkpoints directly in FP64 without BN recalibration and saves FP16 inference weights (`ema=None, optimizer=None`).
- **v2-native inference optimization (by balanced score `Bal = 0.45·mAP@0.5 + 0.45·mAP@0.5:0.95 + 0.10·F1`):** Instead of inheriting v1's `o2m iou=0.60`, Stage 2 v2 ran a v2-native NMS IoU (`0.50–0.75`) and WiSE-FT/SWA grid on `val_spike50` verified on full `val` (200 images). The top product detector is **`wiseft_s1ep30_s2ep10_a50.pt`** (`0.50 × Stage1_v2_ep30 + 0.50 × Stage2_v2_ep10`, SHA-256 `16a7fc9f82e1...`) at **`imgsz=1920, end2end=False (o2m), iou=0.65, max_det=1000`** (`val` 200: `Bal = 0.78168`, `mAP@0.5 = 0.9314`, `mAP@0.5:0.95 = 0.6067` [`+0.0065` vs v1], `F1 = 0.8953`, `best_conf_f1 = 0.4181`, RTX 3050 GPU `p95 = 139.8 ms`).

### 4. Separation between product-detector winner and rule-based gap pipeline

- Plugging `wiseft_s1ep30_s2ep10_a50.pt` (`o2m iou=0.65`) directly into unmodified Post-Processing v2 (`roboflow_v4/valid`, 30 images, 161 GT gaps) improved gap box alignment (`Mean IoU_x: 0.8362 vs 0.8316`) and Stage 2B SigLIP2 precision, yet lowered overall gap `F1` (`0.7044` vs v1's `0.7556` in `split` mode; `P=0.7134, R=0.6957`, 1 TP shy of NFR-02).
- Root-cause diagnostics confirmed that Stage 1's multi-threshold row-clustering heuristics (`rows.py`) and Stage 2A's low-confidence suppressor (`low_conf_min=0.12`) are tightly overfitted to v1's bbox/confidence profile (phantom 1–3 box rows from edge/stack detections and 9 TP drops in Stage 2A vs 3 on v1).
- **Operational decision:** Record `wiseft_s1ep30_s2ep10_a50.pt` (`o2m iou=0.65`) as the **highest-balanced 1-class product detector** (for NFR-01 & future learned/shelf-segmented pipelines), while retaining v1 `ep20 o2m iou=0.60` as the frozen calibration baseline for unmodified Post-Processing v2 until gap/shelf post-processing is decoupled from brittle Stage 1 thresholds.

## Consequences

- **Positive:** Stage 2 overfitting is structurally resolved (`train/val` gap reduced by `~5×–8×`), `val` `mAP@0.5:0.95` reaches a new project high (`0.6067`, with runner-up `wiseft_s1ep30_s2ep20_a50` `o2m iou=0.70` reaching `0.6071` and `iou=0.60` reaching `F1=0.8973`), and `4.03 / 10.0 GPU-hours` remain available (`5.97 h` cumulative).
- **Positive:** Exposes an actionable architectural insight — optimizing 1-class product `mAP@0.5:0.95` alone does not guarantee higher downstream gap `F1` when geometry post-processing relies on detector-specific thresholds; motivates shelf-ROI segmentation or joint detection research rather than chasing further 1-class mAP gains.
- **Trade-off / Follow-up:** Local reproduction for v2 requires `training/fine_tuning/notebooks/train_yolo26s_v2_local.ipynb` (standalone `RsmDetectionTrainer` + WiSE-FT cell, preserving v1's `train_yolo26s_local.ipynb`). Held-out `test` (200 images) and `gap_eval/*/test` splits remain untouched until Sprint 3 `EVAL_REPORT.md`.
