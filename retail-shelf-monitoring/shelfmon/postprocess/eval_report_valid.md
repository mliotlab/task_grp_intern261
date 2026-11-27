# Post-Processing & Gap Detection Validation Report (`valid` split)

**Generated:** 2026-11-27 06:28 UTC  
**Gap GT annotations:** `data/gap_eval/roboflow_v3/valid/_annotations.coco.json` (Roboflow RSM v3 `valid`, 30 images, 96 GT gaps)  
**Product bbox input:** `data/sku110k_subset/labels/val` (SKU-110K `sku110k-shelf-v2` GT product boxes matched to the annotated `valid` images)  
**Matching protocol:** ADR-0002 §4 Row-Aligned 1D Horizontal IoU (`>= 0.5`) + Vertical Overlap Gate (`>= 0.5`), 1-to-1 greedy matching  
**Test-leakage guard:** The 30-image `test` split (`data/gap_eval/roboflow_v3/test`) was **NOT** touched during development or tuning.

## 1. Headline Metrics (Oracle SKU-110K Product Boxes → Post-Processing)

| Configuration | TP | FP | FN | Precision | Recall | F1 | Mean `IoU_x` | Mean `v_ov` | Avg Latency | p95 Latency | NFR-02 (`P>=0.70, R>=0.70`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| v1 Default (`neighbor_median, k=1.5`) | 40 | 49 | 56 | 0.4494 | 0.4167 | 0.4324 | 0.7661 | 0.9478 | 17.65 ms | 28.21 ms | **FAIL** |
| Best F1 on valid (`v1 row_extent (interior-only), k=1.2`) | 51 | 51 | 45 | 0.5000 | 0.5312 | 0.5152 | 0.7797 | 0.9510 | 17.33 ms | 26.89 ms | **FAIL** |

## 2. Parameter & Ablation Benchmark on `valid` (30 images)

| Variant | Pred Gaps | Empty Tiers | TP | FP | FN | Precision | Recall | F1 | Mean `IoU_x` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive ADR baseline (no stack/mask, k=1.5) | 524 | 31 | 47 | 477 | 49 | 0.0897 | 0.4896 | 0.1516 | 0.7627 |
| v1 default (neighbor_median, k=1.5) | 89 | 2 | 40 | 49 | 56 | 0.4494 | 0.4167 | 0.4324 | 0.7661 |
| v1 neighbor_median, k=1.3 | 110 | 2 | 49 | 61 | 47 | 0.4455 | 0.5104 | 0.4757 | 0.7676 |
| v1 neighbor_median, k=1.2 | 125 | 2 | 54 | 71 | 42 | 0.4320 | 0.5625 | 0.4887 | 0.7748 |
| v1 neighbor_median, k=1.1 | 147 | 2 | 58 | 89 | 38 | 0.3946 | 0.6042 | 0.4774 | 0.7681 |
| v1 neighbor_median, k=1.0 | 168 | 2 | 64 | 104 | 32 | 0.3810 | 0.6667 | 0.4848 | 0.7641 |
| v1 outer_products (ADR parallelogram), k=1.5 | 142 | 2 | 46 | 96 | 50 | 0.3239 | 0.4792 | 0.3866 | 0.7707 |
| v1 outer_products (ADR parallelogram), k=1.2 | 183 | 2 | 60 | 123 | 36 | 0.3279 | 0.6250 | 0.4301 | 0.7817 |
| v1 outer_products (ADR parallelogram), k=1.0 | 235 | 2 | 70 | 165 | 26 | 0.2979 | 0.7292 | 0.4230 | 0.7759 |
| v1 row_extent (interior-only), k=1.5 | 73 | 2 | 39 | 34 | 57 | 0.5342 | 0.4062 | 0.4615 | 0.7681 |
| v1 row_extent (interior-only), k=1.2 | 102 | 2 | 51 | 51 | 45 | 0.5000 | 0.5312 | 0.5152 | 0.7797 |
| v1 row_extent (interior-only), k=1.0 | 139 | 2 | 60 | 79 | 36 | 0.4317 | 0.6250 | 0.5106 | 0.7721 |
| v1 dbscan_1d + neighbor_median, k=1.2 | 119 | 5 | 53 | 66 | 43 | 0.4454 | 0.5521 | 0.4930 | 0.7784 |
| v1 no outlier filter (neighbor_median, k=1.2) | 126 | 3 | 54 | 72 | 42 | 0.4286 | 0.5625 | 0.4865 | 0.7748 |
| v1 no empty-tier inference (k=1.2) | 123 | 0 | 54 | 69 | 42 | 0.4390 | 0.5625 | 0.4932 | 0.7748 |

## 3. Error Breakdown (`v1 row_extent (interior-only), k=1.2`)

### False Positives (FP) by Category

| Category | Count |
|---|---:|
| `near_miss_localization` | 11 |
| `edge_gap_fp` | 4 |
| `inferred_empty_tier_fp` | 2 |
| `interior_unannotated_space` | 34 |

### False Negatives (FN) by Category

| Category | Count |
|---|---:|
| `near_miss_v_overlap` | 2 |
| `near_miss_iou_x` | 3 |
| `edge_gap_missed` | 14 |
| `missed_below_threshold_or_row_split` | 26 |

## 4. Key Engineering Findings & Refinements over Draft ADR-0002 / ADR-0003

1. **Stacked-product & vertical-overlap tier consolidation:** Real retail shelves frequently mix tall bottles with short items on the same plank (`val_104`, `val_169`) or stack flat packs 3–4 layers high (`val_136`, `val_180`, `val_242`). Naive `center_y` clustering split short/stacked boxes into ghost sub-rows, generating 517 FPs (`P = 0.0833`). Aspect-aware stacked-column grouping plus vertical-overlap row merging cut FPs by >85% while keeping ADR-0002's rule that vertically stacked products belong to one physical shelf tier.
2. **Periodic shelf-pitch guard in `Δy` empty-tier inference:** On shelves with tall uniform headroom (`val_217`) or thick price rails (`val_136`, `val_180`), naive `Δy` fallback hallucinated 51 empty tiers. Estimating periodic shelf pitch via the 40th percentile of inter-row pitches and requiring `Δc >= 1.75 × pitch_ref` reduced inferred empty-tier FPs from **51 → 2** while preserving genuine empty middle tiers.
3. **Cross-row occupancy guard & gap deduplication:** Checking candidate gaps against all confidence-passing boxes overlapping vertically prevents ghost gaps across real products, and cross-row deduplication removes duplicate gap emissions.
4. **Local-neighbor shelf framing (`neighbor_median`) vs global `outer_products`:** In no-ROI photos containing side promotional posters (`val_101`), offset adjacent bays (`val_167`, `val_0`), or aisle dividers (`val_315`), global outer-product framing produces ~50 false edge gaps. Local `[r-1, r, r+1]` median bounds preserve genuine single-row edge gaps while removing multi-row poster/bay-edge FPs.
5. **Remaining gap to NFR-02 (`P>=0.70, R>=0.70`) — root causes in `valid`:**
   - *Incomplete SKU-110K oracle product labels:* Several `valid` images leave visible product packs/occluders unlabeled in SKU-110K (`val_102` Diet A&W/7UP, `val_120` Coca-Cola packs, `val_137` Pantyliners, `val_169` hanging loofah strip, `val_104` shopping cart), which inevitably appear empty to box-only geometry rules.
   - *Extreme oblique aisle perspective without ROI:* `val_120` and `val_102` exhibit strong trapezoidal perspective (explicitly listed as an ADR-0003 §6 no-ROI limit requiring Store ROI `FR-10`).
   - *Threshold calibration (`GAP_WIDTH_MULTIPLIER`):* Across the 96 Roboflow v3 `valid` GT gaps, the median `gap_width / local_ref_width` is **`1.17×`** (p25 = `0.93×`), meaning ~61% of annotated gaps represent ~1 missing product facing rather than `> 1.5×`. Tuning `k` from `1.5 → 1.2` lifts Recall by ~15 percentage points (and `k = 1.0` with `outer_products` reaches Recall `0.7292 >= 0.70`).
   - *Recessed-product label conflicts:* 4/96 GT gaps overlap a SKU-110K GT product box by >=30% width (`val_104`, `val_324`, `val_242`).

## 5. Per-Image Results (`v1 row_extent (interior-only), k=1.2`)

| Image | Resolution | Raw / Kept Prods | Rows (Empty) | Tilt (°) | Fill Rate | Alert | GT Gaps | Pred Gaps | TP | FP | FN | Prec | Rec | Latency (ms) |
|---|---|---:|---:|---:|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `val_0.jpg` | 2336×4160 | 157 / 157 | 10 (0) | +0.00 | 91.7% | NO | 0 | 1 | 0 | 1 | 0 | 0.00 | 0.00 | 17.48 |
| `val_10.jpg` | 2340×4160 | 135 / 135 | 7 (0) | -2.71 | 88.1% | NO | 1 | 2 | 1 | 1 | 0 | 0.50 | 1.00 | 29.51 |
| `val_101.jpg` | 2448×3264 | 113 / 113 | 6 (0) | +0.00 | 93.8% | NO | 0 | 0 | 0 | 0 | 0 | 1.00 | 1.00 | 10.47 |
| `val_102.jpg` | 3264×2448 | 205 / 205 | 6 (0) | +0.00 | 80.8% | NO | 1 | 4 | 0 | 4 | 1 | 0.00 | 0.00 | 42.58 |
| `val_104.jpg` | 3024×3024 | 132 / 132 | 7 (0) | +0.00 | 92.1% | NO | 4 | 1 | 1 | 0 | 3 | 1.00 | 0.25 | 18.64 |
| `val_120.jpg` | 3264×2448 | 123 / 123 | 12 (0) | +0.00 | 69.3% | YES | 0 | 6 | 0 | 6 | 0 | 0.00 | 0.00 | 17.32 |
| `val_127.jpg` | 2336×4160 | 139 / 139 | 10 (0) | +0.00 | 88.0% | NO | 4 | 4 | 3 | 1 | 1 | 0.75 | 0.75 | 14.99 |
| `val_136.jpg` | 1920×2560 | 159 / 159 | 7 (0) | +0.00 | 96.1% | NO | 1 | 0 | 0 | 0 | 1 | 0.00 | 0.00 | 12.38 |
| `val_137.jpg` | 2340×4160 | 174 / 174 | 11 (0) | +0.00 | 82.6% | NO | 1 | 3 | 0 | 3 | 1 | 0.00 | 0.00 | 20.26 |
| `val_165.jpg` | 1920×2560 | 129 / 129 | 8 (0) | +0.00 | 94.5% | NO | 1 | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 14.02 |
| `val_167.jpg` | 2340×4160 | 110 / 109 | 11 (0) | +0.00 | 84.9% | NO | 2 | 3 | 1 | 2 | 1 | 0.33 | 0.50 | 12.54 |
| `val_169.jpg` | 2448×3264 | 138 / 138 | 10 (0) | +0.00 | 68.3% | YES | 15 | 17 | 9 | 8 | 6 | 0.53 | 0.60 | 16.38 |
| `val_171.jpg` | 2448×3264 | 138 / 135 | 7 (0) | +0.00 | 86.1% | NO | 1 | 2 | 1 | 1 | 0 | 0.50 | 1.00 | 15.21 |
| `val_180.jpg` | 2340×4160 | 210 / 210 | 11 (1) | +0.00 | 76.5% | YES | 2 | 5 | 1 | 4 | 1 | 0.20 | 0.50 | 19.94 |
| `val_181.jpg` | 2448×3264 | 187 / 187 | 9 (0) | +0.00 | 87.0% | NO | 3 | 4 | 1 | 3 | 2 | 0.25 | 0.33 | 20.06 |
| `val_189.jpg` | 2448×3264 | 148 / 148 | 8 (0) | +0.00 | 95.6% | NO | 1 | 0 | 0 | 0 | 1 | 0.00 | 0.00 | 15.02 |
| `val_19.jpg` | 2160×3840 | 120 / 120 | 7 (0) | +0.00 | 89.1% | NO | 2 | 1 | 1 | 0 | 1 | 1.00 | 0.50 | 11.70 |
| `val_193.jpg` | 2448×3264 | 117 / 117 | 7 (0) | +0.00 | 83.7% | NO | 5 | 5 | 2 | 3 | 3 | 0.40 | 0.40 | 11.70 |
| `val_200.jpg` | 2340×4160 | 204 / 204 | 11 (1) | +0.00 | 73.7% | YES | 7 | 8 | 5 | 3 | 2 | 0.62 | 0.71 | 23.68 |
| `val_21.jpg` | 1920×2560 | 137 / 137 | 7 (0) | +0.00 | 85.5% | NO | 1 | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 14.29 |
| `val_217.jpg` | 1920×2560 | 123 / 123 | 7 (0) | +0.00 | 87.4% | NO | 3 | 2 | 2 | 0 | 1 | 1.00 | 0.67 | 13.01 |
| `val_220.jpg` | 1920×2560 | 150 / 150 | 7 (0) | +0.00 | 93.1% | NO | 0 | 0 | 0 | 0 | 0 | 1.00 | 1.00 | 13.82 |
| `val_233.jpg` | 2340×4160 | 183 / 183 | 10 (0) | +0.00 | 85.6% | NO | 3 | 5 | 2 | 3 | 1 | 0.40 | 0.67 | 20.62 |
| `val_239.jpg` | 2336×4160 | 157 / 157 | 9 (0) | +0.00 | 87.4% | NO | 5 | 2 | 2 | 0 | 3 | 1.00 | 0.40 | 18.39 |
| `val_242.jpg` | 2336×4160 | 142 / 142 | 9 (0) | +0.00 | 64.4% | YES | 14 | 12 | 8 | 4 | 6 | 0.67 | 0.57 | 16.65 |
| `val_269.jpg` | 2592×4608 | 144 / 144 | 10 (0) | +0.00 | 88.9% | NO | 3 | 2 | 2 | 0 | 1 | 1.00 | 0.67 | 14.41 |
| `val_292.jpg` | 2560×1920 | 114 / 114 | 5 (0) | -1.62 | 83.5% | NO | 2 | 2 | 2 | 0 | 0 | 1.00 | 1.00 | 18.88 |
| `val_308.jpg` | 2160×3840 | 105 / 105 | 6 (0) | +0.00 | 89.3% | NO | 3 | 1 | 1 | 0 | 2 | 1.00 | 0.33 | 10.95 |
| `val_315.jpg` | 2340×4160 | 199 / 199 | 9 (0) | +0.00 | 88.2% | NO | 7 | 6 | 3 | 3 | 4 | 0.50 | 0.43 | 20.84 |
| `val_324.jpg` | 2336×4160 | 135 / 135 | 8 (0) | +0.00 | 82.5% | NO | 4 | 2 | 1 | 1 | 3 | 0.50 | 0.25 | 14.07 |

## 6. Configuration Snapshot

```json
{
  "conf_threshold": 0.25,
  "enable_outlier_filter": true,
  "min_box_side_px": 2.0,
  "min_height_ratio": 0.12,
  "max_height_ratio": 8.0,
  "min_area_ratio": 0.02,
  "outlier_min_boxes": 6,
  "clamp_to_image": true,
  "clustering_method": "center_y",
  "row_y_tolerance_ratio": 0.45,
  "use_local_row_height": true,
  "consolidate_stacked_boxes": true,
  "stack_x_overlap_ratio": 0.45,
  "stack_v_gap_ratio": 0.05,
  "flat_stack_aspect_ratio": 1.3,
  "flat_stack_v_gap_ratio": 0.25,
  "row_v_merge_threshold": 0.45,
  "tilt_min_boxes_per_row": 4,
  "tilt_deadband_deg": 1.5,
  "tilt_max_deg": 20.0,
  "row_vertical_bounds": "robust",
  "shelf_bound_mode": "row_extent",
  "edge_min_neighbor_boxes": 3,
  "infer_empty_tiers": true,
  "empty_tier_kv": 1.2,
  "empty_tier_min_pitch_ratio": 1.75,
  "max_empty_tiers_per_gap": 2,
  "gap_width_multiplier": 1.2,
  "neighbor_count": 5,
  "single_box_use_shelf_median": true,
  "use_local_gap_y": true,
  "enable_cross_row_mask": true,
  "cross_row_v_overlap": 0.35,
  "max_gap_product_coverage": 0.3,
  "deduplicate_gaps": true,
  "fill_rate_alert_threshold": 0.8
}
```
