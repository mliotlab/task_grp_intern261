# ADR-0005: Post-Processing v2 — Two-Stage Architecture & Stage 1 High-Recall Geometric Proposal

**Status:** Proposed · **Date:** 04/12/2026 · **Deciders:** Phạm Minh Phú, Trần Tất Nguyên, Lê Trần Tấn Phát (mentor)

**Supersedes / Extends:** Replaces the v1 single-stage `center_y`/single-roll rule ([ADR-0002](0002-gap-detection-rule.md) §1–§2, [ADR-0003](0003-post-processing-rule.md) §2–§4) on branch `feat/139-rsm-postprocess-gap-v2`. Retains the fill-rate & Row-Aligned 1D IoU evaluation protocol ([ADR-0002](0002-gap-detection-rule.md) §3–§4) and Store ROI bypass ([ADR-0003](0003-post-processing-rule.md) §5, FR-10). Stage 2 gap verification is specified separately in [ADR-0006](0006-stage2-gap-verification.md).

---

## Context

On `valid` (30 Roboflow images, fine-tuned `YOLO26s ep20_o2m06`), the v1 single-stage rule exposed two structural limits:

1. **Geometric failure under oblique perspective and stacking:** Camera pitch/yaw causes plank slopes to fan across depth (`val_102`: `+5.2°` top to `-26.5°` bottom; `val_120`: `-0.7°` to `+22.4°`), which a single roll angle cannot flatten. Clustering by `center_y` splits tall/short items on the same plank and multi-layer stacks, while endpoint clamping bends border-exiting shelf lines and emits off-canvas floor FPs.
2. **Pure-bbox Precision ceiling:** Because the detector predicts only `product` boxes, box-only geometry cannot distinguish an empty shelf slot from a missed/dark product, poster, divider, cabinet, or off-bay wall. Tuning `k` in v1 only trades Recall for modest Precision, staying below **NFR-02** (`P >= 0.70`, `R >= 0.70`).

---

## Options considered

### Option A – Single-stage pure-bbox + pixel line detectors (LSD / Hough)
- ✅ No extra neural model.
- ❌ Breaks pure-bbox unit testability, sensitive to shelf lighting/clutter, and still cannot reject semantic FPs (missed products, posters, off-bay walls).

### Option B – Dedicated 2-class detector (`product` + `gap`)
- ✅ Single forward pass.
- ❌ Only `30 valid / 30 test` gap-annotated images exist (`0 train`); insufficient data without violating the `test` holdout rule.

### Option C – Two-stage cascade (Stage 1 High-Recall Pure-BBox Proposal → Stage 2 Verification)
- ✅ Keeps Stage 1 fast (`~20 ms` CPU), pure-bbox, and schema-compatible at high Recall (`>= 85%`, `~10.2` proposals/img), while delegating FP rejection to Stage 2 ([ADR-0006](0006-stage2-gap-verification.md)).
- ❌ Standalone Stage 1 Precision is intentionally lower until paired with Stage 2.

---

## Decision

Adopt **Option C**. Split post-processing v2 into two decoupled stages while keeping public API schemas (`BoundingBox`, `Gap`, `ShelfRow`, `AnalysisResult` in `shelfmon/schemas.py`) and Store ROI mode (`FR-10`) unchanged:

```text
Image ─► YOLO26s (raw boxes conf >= 0.12)
               │
               ├──► conf >= 0.3802 ──► Stage 1: High-Recall Geometric Proposal (~20 ms CPU)
               │                        y2_lines tier discovery ─► linear_y plank lines
               │                        ─► analytic canvas clipping ─► k=0.75 local gaps
               │                                        │ Candidate Gaps (~10.2 / img)
               ▼                                        ▼
         0.12 <= conf < 0.3802 ──────► Stage 2: Gap Verification (ADR-0006)
                                        2A Low-Conf 2D Suppressor (~0.15 ms CPU)
                                        2B Zero-Shot SigLIP2 Context Judge (~159 ms GPU)
                                                        │ Verified Gaps
                                                        ▼
                                        Fill Rate, Alert Policy & Visualization
```

### 1. Configuration & v2 Code Distillation
- All post-processing parameters, thresholds, and classifier/filter rules are centralized in **`shelfmon/postprocess/config.yaml`** ordered top-to-bottom by pipeline execution stage, loaded by `PostprocessConfig` (with optional app-level environment overrides in `shelfmon/config.py`). No magic thresholds are hardcoded across modules.
- Legacy v1 rule paths (`center_y`, `dbscan_1d`, single-roll deskew clustering, v1 `_infer_empty_tiers`) are pruned from `shelfmon/postprocess/rows.py` so Stage 1 retains only the v2 `y2_lines` algorithm and the `StoreROI` bypass.

---

### 2. Stage 1 Algorithm — High-Recall Pure-BBox Proposal

**Goal:** Maximize Recall (`>= 85%`) as the ceiling for Stage 2, align gap boxes tightly to physical shelf planks (`MeanVov >= 0.95`) for clean verifier crops, and stay within `~20 ms` CPU latency.

#### 2.1 Pre-filtering & atomic vertical stack consolidation (`filtering.py`, `rows.py`)
1. **Confidence & outlier filter:** Keep detections with `conf >= 0.3802`, clamp to `[0, W] × [0, H]`, drop boxes with `side < 2.0 px`. Once `>= 6` boxes exist, drop extreme slivers outside `height ∈ [0.12, 8.0] × med_h` or `area < 0.02 × med_area` (never enforces a hard `min_boxes_per_row` cutoff).
2. **Same-column stack units (`_build_stack_units`):** Group directly stacked boxes via Union-Find when horizontal overlap `x_ov >= 0.45` and vertical separation `-0.5·min_h <= lower.y1 - upper.y2 <= max_sep`, with aspect-aware `max_sep`:
   - Flat pairs (`w/h >= 1.3` on both): `0.25·min_h`.
   - Near-square same-column pairs (`x_ov >= 0.65`, `min_w/max_w >= 0.72`, `w/h >= 0.80`): `0.16·min_h`.
   - Default tall/narrow items: `0.05·min_h`.

#### 2.2 Tier-count ($K$) discovery on product bottom edges (`_estimate_shelf_rows_y2_lines`)
Physical tiers are discovered directly from plank-resting bottom edges `y2` before global framing:

1. **Left-to-right `y2` multi-track chaining:** Sort stack units by `(cx, y2)` and greedily extend active tracks (rejecting same-column overlap `x_ov >= 0.45` and horizontal jumps `dx > max(4.5·local_w, 0.22·shelf_span)`). Tracks with `1–2` units allow an initialization cone up to `min(26°, tilt_max_deg)` (`max_cone = 0.48·h_ref` for immediate neighbors `dx <= 1.8·local_w`, `0.28·h_ref` otherwise); tracks with `>= 3` units update slope via Theil-Sen.
2. **Two-pass collinear segment merge:** Fit the cross-tier slope prior and iteratively merge fragments whose median vertical residual to the other's line is `<= 0.28·h_ref` (if `x_ov >= 0.30`) or `<= 0.36·h_ref` (disjoint across wide gaps).
3. **Sub-tier collapse (Step 3a):** Sort clusters top-to-bottom by baseline at `x_mid` and merge pairs that are physically too close (`dy_base < 0.72·n_h`, or `dy_base < 0.88·h_pair` with `v_ov >= 0.42`, or `v_ov >= 0.50` with `dy_base < 0.95·max(c_h, n_h)`).
4. **Sandwiched ghost-fragment filter (Step 3b):** Estimate periodic shelf pitch `pitch_ref = P45` across strong clusters (`>= 3` units). Drop weak fragments (`< 3` units, or `<= 6` spanning `< 45%` of shelf width) sandwiched between two strong tiers separated by `< 1.55·pitch_ref` (or `< 0.65·cl_h` from either neighbor), while preserving legitimate sparse tiers.
5. **Frontier-based multi-column stack merge (Step 3c):** Extract bottom frontier (`_extract_plank_anchors`) of upper cluster and top frontier (`_extract_top_frontier`) of lower cluster via sweep-line, and compute clearances $r = (y_{1,\text{low}} - y_{2,\text{up}}) / \min(h_{\text{up}}, h_{\text{low}})$ across pairs with `x_ov >= 0.20`. Merge only on multi-column consensus (`>= 3` columns, `>= 45%` touching in `[-0.60, 0.15]`, `med(r) <= 0.16`) with a sub-pitch safety guard (`dy_base < 0.78·P75_pitch` or `med(r) <= 0.06`, or tight `dy_base < 0.58·pitch_ref` with `med(r) <= 0.38`) — consolidates 4-high pallet stacks without merging thin-plank tiers or clip-strip bridges.

#### 2.3 Perspective slope model $a(y) = m y + c$ & post-fit verification
1. **Bottom-clipped anchor exclusion:** Exclude anchors touching the bottom border (`y2 >= H - border_eps`, `border_eps = max(3.0, 0.002·H)`) before slope and intercept fitting so cropped foreground items do not flatten steep bottom tiers.
2. **Cross-tier slope fit (`_fit_cross_tier_slope_model`):** Fit per-tier Theil-Sen slope $a_k$ on tiers with `>= 4` unclipped anchors, horizontal span `>= 2.0·med_w`, and `|atan(a_k)| <= 28.0°`. When `tilt_mode = linear_y` and `>= 4` valid tiers exist, fit $a(y) = m y + c$ via Theil-Sen. Automatically fall back to `global_median` (with `1.5°` deadband) if valid tiers `< 4`, angle spread `< 2.5°`, or MAE reduction vs. `global_median` `< 30%`. In `linear_y`, blend local $a_{\text{raw}}$ with prior $a_{\text{ref}}$ (`w = min(0.6, span_ratio)`) only if `|Δθ| <= 3.0°` and `span_ratio >= 0.35`; otherwise snap to $a_{\text{ref}}$.
3. **Monotonicity, non-crossing & post-fit merge (Steps 4–4b):** Snap tiers violating slope monotonicity or crossing neighbors in `[0, W]` back to prior; absorb predominantly bottom-clipped clusters (`>= 80%` clipped) sitting in an unclipped tier's off-canvas exit zone; merge adjacent pairs only on crossing or `dy_mid < 0.50·med_pitch` paired with wrong-side slope convergence or touching frontiers (`x_ov >= 0.35`, `>= 3` pairs, `P25(r) <= 0.25`, `med(r) <= 0.38`), protecting staggered multi-bay shelves.

#### 2.4 Gravity assignment, shelf framing & analytic border clipping
1. **Gravity tilted-band assignment (Steps 5–5b):** Assign every stack unit to the highest tier `k` with `u.y2 <= L_k(cx) + min(0.35·h_k, 0.40·pitch_below)` (or straddling `L_k`), dissolve remaining `<= 2`-box ghost tiers inside `< 1.55·pitch_ref`, polish $b_k$ on inliers (`<= 0.40·max(h_k, med_h)`), and set `row_height = P75` of effective stack heights above $L_k$.
2. **Optional empty-tier inference (Step 6):** Disabled by default (`infer_empty_tiers = False`, opt-in via `config.yaml` using `delta_y > 1.2·h_ref` and `delta_c >= 1.75·P40_pitch`).
3. **Perspective frame & analytic clipping (Step 7):**
   - In `linear_y`: fit left/right shelf posts $x_L(y), x_R(y)$ via Theil-Sen clamped to `|θ| <= 5.0°` (excluding off-canvas baseline exits) and top envelope from the pencil $y_{0,i} = (y_{1,i} - c(x_i - x_{\text{mid}})) / (1 + m(x_i - x_{\text{mid}}))$ (`P10` over unclipped `R0` boxes, guarding `1 + m·dx > 0.15`). In `global_median`: use deskewed outer parallelogram.
   - Apply the Never-Clip Invariant on in-canvas products (`shelf_bound_mode = outer_products`), then analytically clip each tier's gap-search span `[reg.x1, reg.x2]` to where `0 <= L_k(x) <= H` so off-canvas floor exits never generate phantom gaps. Clip `shelf_polygon` via Sutherland-Hodgman while retaining unclipped `raw_shelf_quad`.
4. **Store ROI bypass (`roi.py`, FR-10):** When a `StoreROI` is provided, skip Steps 2.2–2.4 and assign filtered boxes directly to the configured ROI tiers.

#### 2.5 Local-width gap proposals, sloped projection & fill rate (`gaps.py`, `runner.py`, `fill_rate.py`)
1. Merge occupied `x`-intervals per tier within `[reg.x1, reg.x2]` and flag every free span wider than `k × median_width(5 nearest unmerged boxes)` (`k = 0.75`; single-box rows average box width with shelf median).
2. Anchor each gap onto its tier baseline: `y2 = L_k(x_mid)`, `y1 = max(L_{k-1}(x_mid), y2 - loc_h)` where `loc_h = max(median_5_nbr_stack_h, 0.55·h_k)`.
3. Suppress candidates covered `>= 30%` horizontally by confidence-passing boxes (`inter_y / box_h >= 0.50` and `inter_y / gap_h >= 0.25` in sloped mode) and deduplicate overlapping cross-row gaps (`v_ov >= 0.5` and `IoU_x >= 0.5`).
4. Compute `row_fill_rate = union_occupied_x / (row_x2 - row_x1)`, `image_fill_rate = mean(row_fill_rate)`, and trigger alert when `fill_rate < 0.80` or `rows == 0`.

#### Locked Stage 1 defaults (`shelfmon/postprocess/config.yaml`)

| Parameter | Locked value | Rationale |
|---|---|---|
| `conf_threshold` | `0.3802` | Optimal `YOLO26s ep20_o2m06` F1 operating point; beats `0.25` on both R and P. |
| `tilt_mode` | `"linear_y"` | Perspective fan $a(y) = m y + c$ with automatic fallback to `global_median`. |
| `tilt_max_deg` | `28.0` | Covers steep oblique bottom tiers (`val_102`: `-26.5°`). |
| `shelf_bound_mode` | `"outer_products"` | Preserves edge-gap recall (`neighbor_median` drops Recall by ~7 pts). |
| `gap_width_multiplier` (`k`) | `0.75` | Peak Stage 1 Recall (`~86.3%`) with compact proposal count (`10.2` crops/img). |
| `infer_empty_tiers` | `False` | Opt-in; avoids false empty middle tiers on `valid`. |

---

### 3. Stage 1 Validation Results (`valid` Only — 30 images, `test` untouched)

Evaluated with Row-Aligned 1D Horizontal IoU (`IoU_x >= 0.5`, `v_ov >= 0.5`, ADR-0002 §4) on `YOLO26s ep20_o2m06 @ conf=0.3802`:

| GT Annotation Set | Stage 1 Variant | Pred / img | TP / GT | FP | FN | Precision | Recall | F1 | Mean `IoU_x` | Mean `v_ov` | Avg CPU Lat |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Roboflow `v3` (`96` GT) | Naive ADR baseline (`k=1.5`) | 19.2 | 55 / 96 | 520 | 41 | 0.0957 | 0.5729 | 0.1639 | — | — | — |
| Roboflow `v3` (`96` GT) | v1 `center_y` (`outer, k=0.8`) | 11.8 | 80 / 96 | 275 | 16 | 0.2254 | 0.8333 | 0.3548 | — | — | — |
| Roboflow `v3` (`96` GT) | **v2 Stage 1 (`linear_y, k=0.75`)** | **10.2** | **83 / 96** | **222** | **13** | **0.2721** | **0.8646** | **0.4140** | **0.756** | **0.957** | **19.3 ms** |
| **Roboflow `v4` (`161` GT)** | **v2 Stage 1 (`linear_y, k=0.75`)** | **10.2** | **139 / 161** | **166** | **22** | **0.4557** | **0.8634** | **0.5966** | **0.823** | **0.960** | **22.6 ms** |

*(Visual inspection of Stage 2B high-score FPs on `v3` identified 65 unannotated true empty gaps; re-annotation produced `roboflow_v4` with 161 GT gaps on the exact same 30 images and dimensions.)*

---

## Consequences

- **High-Recall proposal ceiling established:** Stage 1 delivers `Recall = 0.8634` (`139/161`), `MeanVov = 0.960`, and `~22.6 ms` CPU latency with only `10.2` crops/image handed off to Stage 2 ([ADR-0006](0006-stage2-gap-verification.md)).
- **Cleaner v2 codebase:** Removing v1 `center_y`/`dbscan_1d` branches from `rows.py` and externalizing all thresholds into `shelfmon/postprocess/config.yaml` eliminates hardcoded drift and simplifies maintenance.
- **Backward-compatible contracts:** `ShelfRow`, `Gap`, `AnalysisResult`, and `StoreROI` stay unchanged; pure-bbox Stage 1 remains fast and deterministically unit-testable.
- **Holdout integrity:** `roboflow_v4/test/` remains untouched until final NFR-02 reporting in `EVAL_REPORT.md`.
