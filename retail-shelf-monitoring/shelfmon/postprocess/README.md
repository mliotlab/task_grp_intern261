# `shelfmon/postprocess` — Post-Processing v2

## 1. Overview

Post-Processing v2 implements a two-stage cascade over raw detector boxes: **Stage 1** ([ADR-0005](../../docs/adr/0005-two-stage-gap-detection-v2.md)) performs high-recall pure-bbox tier localization (`y2_lines`, `linear_y` perspective slope) or `StoreROI` bypass and local-width gap proposal; **Stage 2** ([ADR-0006](../../docs/adr/0006-stage2-gap-verification.md)) suppresses covered proposals via low-confidence 2D union area (**2A**) and filters residual false positives with a zero-shot SigLIP2 visual-prompt context judge (**2B**). All thresholds and prompts live in [`config.yaml`](config.yaml), while public API schemas (`shelfmon/schemas.py`) and `StoreROI` (`FR-10`) stay unchanged. Pure-bbox runs (Stage 1 / Stage 2A) require no ML weights or network/file I/O.

## 2. Dependency & Data Flow

```mermaid
flowchart LR
    YAML["config.yaml"] --> TYPES["types.py<br/>PostprocessConfig, Geometry"]
    IN["Raw Boxes + Image? + StoreROI?"] --> RUN["runner.py<br/>run_postprocess()"]
    TYPES --> RUN
    RUN --> FILT["filtering.py<br/>conf >= thr, clamp, outliers"]
    FILT --> GEOM{"ROI provided?"}
    GEOM -->|no| ROWS["rows.py<br/>y2_lines + linear_y"]
    GEOM -->|yes| ROI["roi.py<br/>StoreROI tiers"]
    ROWS --> GAPS["gaps.py<br/>find, anchor, mask, dedup"]
    ROI --> GAPS
    GAPS --> S2A["stage2_lowconf.py<br/>2D union coverage"]
    S2A --> S2B["stage2_verifier.py<br/>SigLIP2 visual-prompt"]
    S2B --> FILL["fill_rate.py<br/>row & image fill_rate"]
    FILL --> OUT["PostprocessOutput"]
    OUT --> VIS["visualize.py<br/>draw_annotations()"]
    OUT --> EVAL["evaluate_gaps.py<br/>NFR-02 harness"]
```

## 3. File Map

| File | Responsibility | Spec |
|---|---|---|
| `config.yaml` | Single source of truth for every Stage 1, Stage 2A/2B, fill-rate, and evaluation threshold + 10 SigLIP2 prompts. | ADR-0005, ADR-0006 |
| `types.py` | Strict Pydantic config models (`PostprocessConfig.default` / `from_yaml` / `from_settings`) and internal carriers (`RowRegion`, `ShelfGeometry`, `Stage2BScore`, `PostprocessOutput`). | ADR-0005, ADR-0006 |
| `filtering.py` | Confidence filtering, `[0, W] x [0, H]` clamping, coordinate rescaling, and geometric outlier removal. | ADR-0005 |
| `rows.py` | Rule-based tier discovery (`y2_lines`), `linear_y` perspective fit + `global_median` fallback, framing, and optional empty tiers. | ADR-0005 |
| `roi.py` | Fixed-camera `StoreROI` polygon/divider bypass assigning detections directly to configured tiers. | ADR-0003 §5 (FR-10) |
| `gaps.py` | Local-width gap proposals, baseline plank anchoring, product-coverage masking, and cross-row deduplication. | ADR-0005 |
| `stage2_lowconf.py` | Pure-bbox Stage 2A suppressor using sloped vertical gating and exact 2D `x`-strip union-area coverage. | ADR-0006 §1 |
| `stage2_verifier.py` | Lazy-loaded zero-shot `Siglip2GapVerifier` (`GapVerifier` protocol) with visual-prompt crops and `margin_A_vs_BC_mean` scoring. | ADR-0006 §2 |
| `fill_rate.py` | `row_fill_rate` and arithmetic-mean `image_fill_rate` calculation. | ADR-0002 §3 (FR-04) |
| `runner.py` | Pipeline orchestrator (`run_postprocess`) running Stage 1 -> Stage 2A -> optional Stage 2B -> fill rate & alert policy. | ADR-0005, ADR-0006 |
| `visualize.py` | In-memory annotation renderer (`draw_annotations`) for products, gaps, shelf polygon, and HUD banner. | FR-02 |
| `evaluate_gaps.py` | Offline NFR-02 evaluation CLI producing config-hashed run directories (`report.md`, `results.json`, `config_used.yaml`, `vis/`). | ADR-0002 §4 |

## 4. Running `evaluate_gaps.py` (`valid` / Non-`test` Splits Only)

Run all commands from inside `retail-shelf-monitoring/` (`cd retail-shelf-monitoring` first if your shell is at the outer workspace root). Every run writes to `<out_dir>/<run_name_or_cfg_stem>_<dataset_tag>_<cfg_hash>/` containing `report.md`, `results.json`, `config_used.yaml`, and `vis/<stem>_eval.jpg` (when `--save-vis` is passed). Paths targeting a `test` split are rejected automatically.

| Argument | Default | Description |
|---|---|---|
| `--config` | `shelfmon/postprocess/config.yaml` | YAML parameter file (see [`config.yaml`](config.yaml) for all keys). |
| `--coco-json` | `data/gap_eval/roboflow_v4/valid/_annotations.coco.json` | COCO gap ground-truth annotations (non-`test` split only). |
| `--labels-dir` | `data/gap_eval/preds_yolo26s_ep20_o2m06_val30` | 5-column GT or 6-column detector YOLO `.txt` predictions. |
| `--images-dir` | `None` *(auto on default v4 valid)* | Full-frame images (required when Stage 2B is enabled or `--save-vis` is set). |
| `--out-dir` | `var/eval_runs` | Parent directory for isolated config-hashed run folders. |
| `--run-name` | `None` *(uses `--config` stem)* | Optional prefix for the run directory name. |
| `--stage1-only` | `False` | Disable both Stage 2A and Stage 2B (Stage 1 pure-bbox only). |
| `--no-stage2b` | `False` | Disable Stage 2B SigLIP2 (pure-CPU Stage 1 -> Stage 2A). |
| `--save-vis` | `False` | Save per-image diagnostic overlays to `<run_dir>/vis/`. |
| `--no-dropped-overlay` | `False` | Hide Stage 2A / Stage 2B dropped dashed boxes in `--save-vis` overlays. |
| `--device` | `None` *(from YAML)* | Override Stage 2B device (`auto`, `cuda`, `cpu`). |
| `--siglip-threshold` | `None` *(from YAML)* | Override `threshold_global` for Stage 2B. |
| `--threshold-mode` | `None` *(from YAML)* | Override Stage 2B threshold mode (`global` or `split`). |

```powershell
# From the outer workspace root (task_grp_intern261/), enter the project directory first:
cd retail-shelf-monitoring
# If .venv is NOT activated yet, activate it once (or replace `python` below with `.\.venv\Scripts\python.exe`):
.\.venv\Scripts\Activate.ps1

# 1. Full v2 (Stage 1 -> Stage 2A -> Stage 2B)
python -m shelfmon.postprocess.evaluate_gaps `
  --coco-json data/gap_eval/roboflow_v5/valid/_annotations.coco.json `
  --labels-dir data/gap_eval/preds_yolo26s_ep20_o2m06_val30 `
  --images-dir data/sku110k_subset/images/val `
  --run-name v2_default --save-vis

# 2. Pure-CPU (Stage 1 -> Stage 2A, no SigLIP2)
python -m shelfmon.postprocess.evaluate_gaps `
  --coco-json data/gap_eval/roboflow_v4/valid/_annotations.coco.json `
  --labels-dir data/gap_eval/preds_yolo26s_ep20_o2m06_val30 `
  --no-stage2b --run-name cpu_2a

# 3. Custom config.yaml
python -m shelfmon.postprocess.evaluate_gaps `
  --config path/to/custom_config.yaml `
  --images-dir data/sku110k_subset/images/val --run-name custom_exp
```
