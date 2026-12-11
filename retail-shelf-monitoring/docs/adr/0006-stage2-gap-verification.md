# ADR-0006: Stage 2 Gap Verification — Low-Confidence 2D Suppressor (2A) & Zero-Shot SigLIP2 Context Judge (2B)

**Status:** Proposed · **Date:** 04/12/2026 · **Deciders:** Phạm Minh Phú, Trần Tất Nguyên, Lê Trần Tấn Phát (mentor)

**Extends:** [ADR-0005](0005-two-stage-gap-detection-v2.md) (Stage 1 High-Recall Pure-BBox Proposal)

---

## Context

Stage 1 ([ADR-0005](0005-two-stage-gap-detection-v2.md)) reaches `Recall = 0.8634` (`139/161` TP on `roboflow_v4 valid`) with `10.2` proposals/image, but emits `166` FPs (`Precision = 0.4557`), below **NFR-02** (`P >= 0.70`, `R >= 0.70`). Cross-checking all `166` Stage 1 FPs against SKU-110K product GT and low-confidence `YOLO26s` outputs (`0.05 <= conf < 0.3802`) partitions Stage 1 FPs into four buckets:

| Bucket | Definition (`tau = 0.25`) | `v4` FP (`166`) | Dominant cause |
|---|---|---:|---|
| **B1** | GT product + low-conf YOLO | `51` (`30.7%`) | Real products detected below `0.3802`. |
| **B2** | GT product, no low-conf YOLO | `7` (`4.2%`) | Dark / narrow missed products (`mean gray 92.7`). |
| **B3** | No SKU-110K GT, low-conf YOLO | `53` (`31.9%`) | Unlabeled real packs (`val_120`, `val_169`) + shelf clutter. |
| **B4** | No SKU-110K GT, no low-conf YOLO | `55` (`33.1%`) | Non-shelf regions: posters, walls, cabinets, dividers, bay margins (`val_101`, `val_167`). |

Constraints governing Stage 2 design:
- **Zero gap training split (`0 train / 30 valid / 30 test`):** Requires training-free / zero-shot verification to avoid overfitting on 30 `valid` images while keeping `test` strictly untouched.
- **Runtime budget (NFR-03 & lab hardware):** `p95 <= 2.0 s/img` GPU (`RTX 3050`, `4 GB VRAM` shared with `YOLO26s`) and `p95 <= 5.0 s/img` CPU.

---

## Options considered

### Option A – Zoom-in gap crops + mosaic + second-pass `YOLO26s` detection
- ✅ Reuses existing fine-tuned product detector.
- ❌ Truly detector-blind products (**B2**) account for only `7/166` (`4.2%`) FPs, **B4** (`55/166`, `33.1%`) contains no products for YOLO to detect, and **B1/B3** already carry first-pass low-conf signals at `0 ms`.

### Option B – Open-vocabulary detector (`yoloe-26s-seg`) or intra-image Neighbor Similarity alone
- ✅ Zero-shot; targets missed products (`B1–B3`).
- ❌ Weak at classifying non-shelf scene regions (`B4`, posters/walls/aisles); intra-image gap clustering breaks down when shelves have `0` or `1` true gap (`val_0`, `val_101`, `val_171`).

### Option C – Supervised crop classifier trained on `valid`
- ✅ High in-sample fit.
- ❌ High overfitting risk on 30 images without a dedicated gap training split.

### Option D – Two-step training-free cascade: Stage 2A Low-Conf 2D Suppressor → Stage 2B Zero-Shot `SigLIP2` Visual-Prompt Context Judge
- ✅ Stage 2A eliminates obvious missed-product FPs (`B1/B3`) in `~0.15 ms` CPU (0 GPU cost), cutting Stage 2B crop load from `10.2 → 8.0` crops/img.
- ✅ Stage 2B (`google/siglip2-base-patch16-384`, FP16, `~1.05 GB` peak VRAM) handles both `B4` background/fixtures and residual `B1–B3` missed products zero-shot in one batched vision pass (`~159 ms/img` GPU), with only 1–2 scalar thresholds calibrated by 5-fold image-grouped OOF CV.
- ❌ Adds `transformers` optional dependency for Stage 2B (disabled gracefully via `config.yaml` in pure-bbox mode).

---

## Decision

Adopt **Option D**. Implement Stage 2 as two modular, configurable steps driven by **`shelfmon/postprocess/config.yaml`**:

### 1. Stage 2A — Low-Confidence 2D Union-Area Suppressor (`~0.15 ms` CPU, pure bbox)

- **Input:** Stage 1 candidate gaps + raw detector predictions in `[conf_min, stage1_conf)` (`0.12 <= conf < 0.3802`, clamped to `[0, W] × [0, H]`). Production `analyze_image` passes `conf = stage2a.low_conf_min` (`0.12`) to the detector so Stage 1 filters `>= 0.3802` while Stage 2A reuses `[0.12, 0.3802)` without a second inference pass.
- **Vertical tier gate (`sloped`):** Matches Stage 1's `_filter_covered_gaps` — a low-conf box `b` overlaps gap `g` on the same tier iff:
  $$\frac{\text{inter}_y(b, g)}{h_b} \ge 0.50 \quad \text{and} \quad \frac{\text{inter}_y(b, g)}{h_g} \ge 0.25$$
- **Exact 2D union-area coverage:** Clip matching boxes to `g` and compute exact 2D union area via `x`-strip coordinate compression (`union_area_cov = union_area / area(g)`).
- **Drop rule (Strategy A):** Drop gap `g` if `union_area_cov >= 0.30` (reusing Stage 1's `0.30` physical coverage constant).
- **Rationale over 1D subtract/trim (Strategy B):**
  - 1D horizontal subtraction projects vertically thin slivers onto `x`, falsely dropping true gaps (`val_324_r5_g0`: `union_area = 16%`, `union_x = 59.4%`) and fragmenting/splitting crops before Stage 2B.
  - 2D `union_area >= 0.30` preserves clean crop geometry and sits on a wide flat Recall plateau (`conf_min ∈ [0.10, 0.25]`), reducing FPs consistently across `24/30` images. Choosing `conf_min = 0.12` leaves a safety margin above the `0.05–0.08` noise cliff (validated by 5-fold image-grouped CV).

---

### 2. Stage 2B — Zero-Shot `SigLIP2` Visual-Prompt Context Judge (`~159 ms` GPU)

- **Model & text caching:** `google/siglip2-base-patch16-384` (`float16` on CUDA, `float32` fallback on CPU). All 10 frozen prompts are lowercased, tokenized with `padding="max_length", max_length=64, truncation=True`, and encoded **once at startup** into L2-normalized `text_embeds (10 × 768)` together with the model's learned `logit_scale` and `logit_bias`. Per-image inference executes only the vision encoder in **one batch** across surviving Stage 2A gaps (`~8.0` crops/img).
- **Visual-prompted context crop (`visual_prompt`):**
  1. Expand `[x1, y1, x2, y2]` by `pad_x = max(0.45·gw, 0.15·max(gw, gh), 24)` and `pad_y = max(0.45·gh, 0.15·max(gw, gh), 24)`, clamped to `[0, W] × [0, H]`.
  2. Draw a thin red RGB `(255, 0, 0)` rectangle (`thickness = max(2, round(max(cw, ch) / 120))`) at the exact original gap coordinates inside the context crop so the encoder attends to the target region while retaining surrounding products, planks, dividers, or walls.
- **Frozen 3-group contrastive prompt set (`shelfmon/postprocess/config.yaml`, general retail English — zero dataset-specific terms):**
  - **Group A — Empty Shelf Gap (4 positive prompts):**
    - `"an empty space between products on a retail store shelf"`
    - `"an empty retail shelf slot showing the back panel or pegboard"`
    - `"a missing product gap on a supermarket shelf"`
    - `"an empty shelf section next to stocked merchandise"`
  - **Group B — Non-Shelf / Background / Fixture (`B4`, 4 negative prompts):**
    - `"a store wall, pillar, or aisle outside the retail shelf"`
    - `"a promotional poster, sign, or advertisement banner"`
    - `"a shelf beam, divider, price tag rail, or metal rack edge"`
    - `"a closed cabinet, drawer, storage box, or floor next to a shelf"`
  - **Group C — Stocked Products (`B1–B3`, 2 negative prompts):**
    - `"retail products, bottles, boxes, or packages stocked on a shelf"`
    - `"merchandise items tightly packed on a supermarket shelf"`
- **Scoring & decision rule (`margin_A_vs_BC_mean`):**
  $$\mathbf{z} = (\mathbf{e}_{\text{img}} \mathbf{e}_{\text{txt}}^\top) \cdot \exp(\text{logit\_scale}) + \text{logit\_bias}, \qquad S(g) = \overline{z}_A - \max(\overline{z}_B,\; \overline{z}_C)$$
  Logit margin avoids sigmoid saturation (`AUROC 0.8113` logit vs. `0.7679` probability). Two threshold modes are supported in `config.yaml`:
  - **`global` (default, High-Recall, 1 DOF):** Keep gap iff `S(g) >= 2.3887` (5-fold CV median; fold range `[2.078, 2.455]`).
  - **`split` (Balanced NFR-02, 2 DOF):** Separate thresholds by gap position (`position_type == "interior"` vs. `left_edge`/`right_edge`): `interior >= 2.209`, `edge >= 4.445`.
- **Graceful pure-bbox mode:** When `stage2b.enabled = False` or `image is None` (e.g., synthetic bbox unit tests), Stage 2B is bypassed cleanly while Stage 1 + Stage 2A remain pure-bbox and deterministic.

---

### 3. Validation Results (`roboflow_v4 valid` — 30 images, 161 GT gaps; `test` untouched)

#### 3.1 Full-flow progression (`YOLO26s ep20_o2m06`, `RTX 3050 4 GB VRAM`)

| Stage | Pred gaps | TP / 161 | FP | FN | Precision | Recall | F1 | Mean `IoU_x` | Mean `v_ov` | Mean Lat | p95 Lat |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Stage 1 (`k=0.75`, `linear_y`) | 305 | 139 | 166 | 22 | 0.4557 | 0.8634 | 0.5966 | 0.8233 | 0.9596 | 22.6 ms | 38.1 ms |
| + Stage 2A (`ua>=0.30, c>=0.12`) | 239 | 136 | 103 | 25 | 0.5690 | 0.8447 | 0.6800 | 0.8244 | 0.9591 | +0.15 ms | +0.45 ms |
| **+ Stage 2B (`global thr=2.3887`)** | **185** | **129** | **56** | **32** | **0.6973** | **0.8012** | **0.7457** | **0.8254** | **0.9578** | **+159.2 ms** | **+420.3 ms** |
| **Total Post-Process (1 → 2A → 2B)** | **185** | **129** | **56** | **32** | **0.6973** | **0.8012** | **0.7457** | **0.8254** | **0.9578** | **182.0 ms** | **441.8 ms** |

- **GPU footprint:** `1050.4 MB` peak VRAM allocated (`1274.0 MB` reserved); startup `6.47 s` (one-time model load + text precompute + warm-up, excluded from per-image latency).
- **Image-Grouped 5-Fold OOF CV (`valid`, 161 GT gaps):**
  - `global` High-Recall (`median 2.389`): `TP=129, FP=58, FN=32`, **`P = 0.6898`, `R = 0.8012`, `F1 = 0.7414`**.
  - `split` Balanced (`median int 2.209 / edge 4.445`): `TP=117, FP=39, FN=44`, **`P = 0.7500`, `R = 0.7267`, `F1 = 0.7382`** — clears **NFR-02 (`P >= 0.70, R >= 0.70`)** zero-shot.

#### 3.2 Crop-mode A/B & threshold-free discrimination (`239` Stage 2A survivors, `margin_A_vs_BC_mean`)

| Crop mode | All AUROC / AP | TP vs B4 AUROC / AP | TP vs B1+B2 AUROC / AP | TP vs B1–B3 AUROC / AP | Interior AUROC | Edge AUROC |
|---|---:|---:|---:|---:|---:|---:|
| `tight` | 0.5900 / 0.6547 | 0.5598 / 0.7707 | 0.6805 / 0.9336 | 0.6247 / 0.8124 | 0.6487 | 0.5369 |
| `context` (`+45%`) | 0.7379 / 0.7584 | 0.6972 / 0.8236 | 0.7985 / 0.9598 | 0.7845 / 0.9019 | 0.7694 | 0.6732 |
| **`visual_prompt`** | **0.8113 / 0.8343** | **0.7517 / 0.8640** | **0.9221 / 0.9874** | **0.8796 / 0.9557** | **0.8279** | **0.6825** |

#### 3.3 Residual errors & optional Phase B2 hook
- At OOF High-Recall (`58` remaining FPs), residuals split into `34 B4` (dominated by top-row ceiling/edge margins such as `val_167_r0_g1` and `val_101`) + `24 B1–B3` (`9 B1`, `1 B2`, `14 B3`), with `7/136` false kills concentrated in very dark cavities (`val_181_r0_g0`, `val_10_r2_g1`).
- Further refinements (e.g., ceiling/edge prompt tuning, `split` thresholding, or tilted 1D Carve-and-Prune on residual `B1/B3`) are deferred as optional follow-ups and are not required to refactor Stage 2 into `shelfmon/postprocess/`.

---

## Consequences

- **Zero-shot NFR-02 viability achieved:** On `roboflow_v4 valid`, Stage 1 → 2A → 2B reaches `P = 0.697, R = 0.801, F1 = 0.746` (`global`) and OOF `P = 0.750, R = 0.727` (`split`) with zero gap training data and `~182 ms` mean (`442 ms` p95) GPU post-process latency.
- **Detector threshold coupling:** `analyze_image` must query the detector at `min(stage1.conf_threshold, stage2a.low_conf_min)` (`0.12`) when Stage 2A is enabled so low-conf boxes reach Stage 2A without double inference.
- **Optional ML dependency:** `transformers`, `sentencepiece`, and `protobuf` are required only when `stage2b.enabled = True`; unit tests and pure-bbox runs continue to execute without model downloads.
- **Holdout isolation:** `data/gap_eval/roboflow_v4/test/` stays untouched until final NFR-02 evaluation in `EVAL_REPORT.md`.
