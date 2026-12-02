# YOLO26s Two-Stage Fine-Tuning Report – `sku110k-shelf-v2` (Issue #137, follow-up to #46)

- **Base model:** `yolo26s.pt` (`9.95M` params, COCO-80 pretrained → single class `0: product`)
- **Dataset:** `sku110k-shelf-v2` (`1000 train / 200 val / 200 held-out test`, `seed=2026`, manifest SHA-256 `c18daf36f20b59c210c5a6265c65f024af26dd80ba80ce8215da01dc80fcf22d` — xem [`sku110k_eda.md`](sku110k_eda.md))
- **Training runtime:** Google Colab NVIDIA L4 (`22.0 GiB` VRAM), Python `3.13.16`, PyTorch `2.14.1+cu130`, Ultralytics `8.4.216`
- **Local eval runtime:** NVIDIA GeForce RTX 3050 Laptop GPU, Ultralytics `8.4.216` (cùng máy đo với [`baseline_yolo26s.md`](baseline_yolo26s.md))
- **GPU budget used:** **`3.77 / 10.0 GPU-hours`** (`6.23 h` còn lại)
- **Test-set isolation:** Tập `test` (200 ảnh) **chưa từng mở hay đánh giá**; giữ nguyên cho Sprint 3 `EVAL_REPORT.md` (NFR-01).
- **Date:** 2026-12-02

---

## 1. Quá trình Fine-Tuning & Ngân sách GPU

Thực thi đúng chiến lược hai giai đoạn progressive unfreezing tại `imgsz=1920`, `max_det=1000`, `AdamW`, `nbs=16`, `warmup_bias_lr=0.0`, `cos_lr=true`, `patience=0`, augmentation bảo toàn biên sản phẩm dày đặc (chi tiết ở `docs/adr/0004-yolo26s-finetuning-strategy.md`, PR `#128`):

| Stage / Run | Config & Init | Freeze / Trainable | Schedule & LR | GPU Time (L4) | Best / Exported Weight (`sha256` 12-hex) |
|---|---|---|---|---:|---|
| Smoke test (`smoke_stage1_f11`) | `stage1_freeze11.yaml` (2 ep, test resume) | `0..10` (`45.3%` mở) | 2 ep, `lr0=1e-3`, `batch=8` | `0.09 h` | Kiểm thử pipeline & resume thành công (không log vào `results.csv`) |
| **Stage 1** (`rsm-stage1-yolo26s-1920-f11`) | `stage1_freeze11.yaml` ← `yolo26s.pt` | `0..10` incl. `C2PSA` (`4.51M` / `45.3%` mở) | 10 ep (`close_mosaic=2`), `lr0=1e-3`, `wd=1e-3`, `batch=8` | `0.37 h` | `best_map50_95.pt` @ **ep 10** (`e65dca129dc8`, stripped EMA) |
| **Stage 2** (`rsm-stage2-yolo26s-1920-f3`) | `stage2_freeze3.yaml` ← Stage 1 stripped EMA (`resume=False`) | `0..2` (`9.90M` / `99.5%` mở, từ `P3/8` đến Head) | 80 ep (`close_mosaic=15`), `lr0=3e-4`, `lrf=0.02`, `wd=5e-3`, `batch=4` | `3.22 h` (`0.84 h` tới ep 20) | `best_map50_95.pt` @ **ep 20** (`2dcbc5cec1e6`); `ep80_ema_stripped.pt` @ **ep 80** (`10858b6b4e9a`) |
| **Tổng cộng** | — | — | — | **`3.77 h`** (gồm overhead/val) | Còn **`6.23 / 10.0 h`** dự phòng |

Xác minh kỹ thuật trong cả hai stage: toàn bộ `BatchNorm2d` ở các lớp đóng băng giữ nguyên `.eval()` (`40/40` ở Stage 1, `6/6` ở Stage 2), Stage 2 khởi tạo sạch (`resume=False`) từ trọng số EMA đã tách optimizer state của Stage 1.

---

## 2. Quy ước So sánh Công bằng với Baseline

Để tránh so sánh lệch thang đo khi cập nhật [`training/results.csv`](../../training/results.csv), mọi con số chính đều tuân thủ 3 nguyên tắc:

1. **Cùng bộ chấm điểm (`eval=common_coco101`):** Toàn bộ cột `map50`, `map50_95`, `precision`, `recall` trong `training/results.csv` được tính bằng [`training/baseline/common.py`](../../training/baseline/common.py) (`model.predict(conf=0.001)`, COCO 101-point step AP, P/R tại `best_conf_f1` không làm mượt) — đúng công cụ đã tạo mốc baseline `0.3753`. Kết quả `ultralytics_native_val_200` (`model.val()` với `rect=True, pad=0.5`, trapezoidal AP & smoothed F1) thường cao hơn khoảng **`+0.019`–`+0.020` `mAP@0.5`** và **`+0.013`–`+0.015` `mAP@0.5:0.95`**, nên chỉ ghi kèm trong cột `notes` để đối chiếu với log train Colab.
2. **Cùng tập đánh giá (`split`):** Báo cáo **cả `val_spike50`** (50 ảnh phân tầng `Q1`–`Q5`, 7.284 GT — đối chiếu trực tiếp 1:1 với baseline Sprint 1) **lẫn `val` đầy đủ** (200 ảnh, 29.533 GT — cơ sở chốt checkpoint & head). Thực nghiệm cho thấy `val_spike50` khó hơn `val` khoảng `0.7–1.0` điểm `mAP@0.5`.
3. **Minh bạch chế độ suy luận:** Baseline pretrained dùng cấu hình mạnh nhất hợp lệ của nó (`imgsz=1024, tile=1024, end2end=True`). Fine-tune dùng single-pass `imgsz=1920` (thỏa NFR-03 `max_side <= 1920 px`), và báo cáo đầy đủ cả hai chế độ head của Stage 2 `ep20` (`end2end=True` `one2one` lẫn `end2end=False` `one2many + NMS iou=0.6`) cùng `ep80` cuối kỳ.

---

## 3. Kết quả Chính: Baseline vs. Stage 1 vs. Stage 2

### 3.1 Đối chiếu trực tiếp trên `val_spike50` (50 ảnh, 7.284 GT, `eval=common_coco101`)

| Model / Checkpoint | Mode (`imgsz`, head) | `mAP@0.5` (`Δ` vs base) | `mAP@0.5:0.95` | `P` / `R` / `F1` (`@best_conf`) | Best Conf | GPU p95 (RTX 3050) |
|---|---|---:|---:|---|---:|---:|
| Pretrained `yolo26s.pt` (baseline) | `1024`, `tile=1024`, `o2o` | 0.3753 (ref) | 0.1731 | 0.3999 / 0.5361 / 0.4581 | `0.0111` | 1153.6 ms (CPU 4756.2 ms) |
| Stage 1 `ep10` (`freeze=11`) | `1920`, single-pass, `o2o` | 0.9112 (`+0.5359`) | 0.5910 | 0.8933 / 0.8458 / 0.8689 | `0.3697` | 247.0 ms |
| Stage 2 `ep20` (`freeze=3`) | `1920`, single-pass, `o2o` | 0.9150 (`+0.5397`) | 0.5902 | 0.8928 / 0.8748 / 0.8837 | `0.3537` | **139.3 ms** |
| **Stage 2 `ep20` (`freeze=3`, chốt)** | **`1920`, single-pass, `o2m (iou=0.6)`** | **0.9250 (`+0.5497`)** | **0.5976** | **0.9022 / 0.8811 / 0.8915** | **`0.4021`** | **142.2 ms** |
| Stage 2 `ep80` (final EMA) | `1920`, single-pass, `o2o` | 0.9106 (`+0.5353`) | 0.5773 | 0.8985 / 0.8833 / 0.8908 | `0.4353` | 200.6 ms |

### 3.2 Đánh giá toàn tập `val` (200 ảnh, 29.533 GT)

| Model / Checkpoint | Mode | `mAP@0.5` (`common`) | `mAP@0.5:0.95` (`common`) | `P` / `R` / `F1` (`@best`) | Best Conf | GPU p95 | `ultralytics_val` (`mAP50 / 50-95`) |
|---|---|---:|---:|---|---:|---:|---:|
| Stage 1 `ep10` | `1920`, `o2o` | 0.9184 | 0.5926 | 0.8862 / 0.8617 / 0.8738 | `0.3365` | — *(outlier)* | 0.9370 / 0.6057 |
| Stage 2 `ep20` | `1920`, `o2o` | 0.9245 | 0.5930 | 0.8931 / 0.8828 / 0.8879 | `0.3330` | 142.4 ms | **0.9444 / 0.6084** |
| **Stage 2 `ep20` (chốt)** | **`1920`, `o2m (iou=0.6)`** | **0.9335** | **0.6002** | **0.9042 / 0.8874 / 0.8958** | **`0.3802`** | **145.3 ms** | — *(dùng `predict` + NMS)* |
| Stage 2 `ep80` | `1920`, `o2o` | 0.9150 | 0.5834 | 0.9090 / 0.8783 / 0.8934 | `0.4927` | 212.4 ms | 0.9310 / 0.5957 |

**Nhận xét theo từng giai đoạn:**
- **Stage 1 (`freeze=11`, 10 epochs):** Chỉ mở Neck + Dual-Head trong `0.37 h` đã tạo bước nhảy **`+0.5359` `mAP@0.5`** trên `val_spike50` (`0.3753 → 0.9112`), tăng đều qua 3 epoch cuối (`ep8: 0.9045 → ep9: 0.9097 → ep10: 0.9112`, `mAP50-95: 0.5707 → 0.5816 → 0.5910`), xác nhận giả thuyết ở Sprint 1 rằng nút thắt pretrained nằm ở lệch ngữ nghĩa lớp COCO-80 chứ không phải backbone.
- **Stage 2 `ep20` (`freeze=3`, `o2o`) vs. Stage 1 `ep10` (paired trên 200 ảnh `val`):** Mở thêm `P3/8..C2PSA` cải thiện `F1` trên **139/200 ảnh** (`mean ΔF1 = +0.0142`), `mAP@0.5` trên **117/200 ảnh**, đẩy Recall từ `86.17% → 88.28%` (riêng tầng dày nhất `Q5`: `mAP@0.5` tăng `0.9049 → 0.9210`, Recall `81.6% → 85.7%`), giảm `dup_rate` từ `1.65% → 0.86%`, và hạ `count_mae` từ `14.09 → 11.95` hộp/ảnh.
- **Stage 2 `ep20` `o2m (iou=0.6)` vs. `ep20` `o2o` (paired trên 200 ảnh `val`):** Bật nhánh `one2many` + NMS `iou=0.6` thắng áp đảo trên **164/200 ảnh** về `mAP@0.5` (`+0.0090` tổng thể), **140/200 ảnh** về `mAP@0.5:0.95` (`+0.0072`), **148/200 ảnh** về `F1` (`+0.0079`), triệt tiêu gần như hoàn toàn box trùng (`dup_rate: 0.86% → 0.15%`, chỉ còn 43 box trên 200 ảnh) mà độ trễ GPU p95 chỉ tăng `2.9 ms` (`142.4 → 145.3 ms`).

---

## 4. Phân tích Lỗi TIDE, Tầng Mật độ (`Q1`–`Q5`) & 5 Ảnh Iconic

### 4.1 TIDE Error Breakdown (`@best_conf_f1`, `val` 200 ảnh vs. Baseline `val_spike50`)

| Model (Split) | Conf | Pred/img | TP | Loc (`0.1–0.5`) | Dup | BG FP (`<0.1`) | Missed-Loc | Missed-Complete | Mean TP IoU |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline (`val_spike50`, 7.284 GT) | `0.0111` | 195.3 | 3.905 | 28.2% | 0.6% | 31.2% | 17.1% | 29.3% | — |
| Stage 1 `ep10 o2o` (`val`, 29.533 GT) | `0.3365` | 143.6 | 25.449 | 3.9% | 1.65% | 5.8% | 3.7% | 10.1% | 0.8282 |
| Stage 2 `ep20 o2o` (`val`, 29.533 GT) | `0.3330` | 146.0 | 26.072 | 3.8% | 0.86% | 6.0% | 3.8% | 7.9% | 0.8274 |
| **Stage 2 `ep20 o2m0.6` (`val`)** | **`0.3802`** | **144.9** | **26.209** | **3.7%** | **0.15%** | **5.8%** | **3.6%** | **7.6%** | **0.8285** |
| Stage 2 `ep80 o2o` (`val`) | `0.4927` | 142.7 | 25.939 | 3.5% | 0.15% | 5.5% | 3.8% | 8.4% | 0.8250 |

- So với baseline, fine-tune giảm `Loc` từ `28.2% → 3.7%`, `BG FP` từ `31.2% → 5.8%`, `Missed-Complete` từ `29.3% → 7.6%`, và `82.9%` các hộp TP của `ep20 o2m0.6` đạt `IoU >= 0.75` (`median IoU = 0.8445`).
- Trên `ep20 o2m0.6` (`val` 200 ảnh), `178/200` ảnh đạt `mAP@0.5 >= 0.85` và `177/200` ảnh đạt `F1 >= 0.80`. Theo tầng mật độ: `Q1=0.9207`, `Q2=0.9615`, `Q3=0.9405`, `Q4=0.9217`, **`Q5=0.9297`** (`mAP@0.5:0.95` của `Q5` là `0.5869`). Theo kích thước hộp tại `1920`: `large` (`28.0%` GT) Recall `95.2%`, `medium` (`70.1%` GT) Recall `87.8%`, còn `small` (`1.9%` GT, `< 32² px`) mới đạt Recall `30.6%` (`Recall@0.001 = 70.1%`).

### 4.2 Đối chiếu 5 Ảnh Iconic từ `baseline_yolo26s.md` (`@best_conf_f1`)

| Image (`Stratum`, GT) | Baseline (`yolo26s`, `@0.0111`) | Stage 1 `ep10 o2o` (`@0.3365`) | Stage 2 `ep20 o2o` (`@0.3330`) | Stage 2 `ep80 o2o` (`@0.4927`) |
|---|---|---|---|---|
| `val_167.jpg` (`Q1`, 110) | `94 TP`, `148 Loc`, `129 BG`, `16 Miss` | `101 TP`, `6 Loc`, `18 BG`, `9 Miss` (`F1 0.852`) | `104 TP`, `3 Loc`, `25 BG`, `6 Miss` (`F1 0.860`) | `105 TP`, `2 Loc`, `21 BG`, `5 Miss` (`F1 0.882`) |
| `val_63.jpg` (`Q1`, 117) | `22 TP`, `51 Loc`, `31 BG`, `95 Miss` | `102 TP`, `6 Loc`, `3 BG`, `15 Miss` (`F1 0.876`) | `103 TP`, `8 Loc`, `3 BG`, `14 Miss` (`F1 0.880`) | `102 TP`, `3 Loc`, `5 BG`, `15 Miss` (`F1 0.895`) |
| `val_82.jpg` (`Q2`, 127) | `73 TP`, `73 Loc`, `165 BG`, `54 Miss` | `118 TP`, `4 Loc`, `6 BG`, `9 Miss` (`F1 0.915`) | `116 TP`, `1 Loc`, `6 BG`, `11 Miss` (`F1 0.921`) | `115 TP`, `7 Loc`, `7 BG`, `12 Miss` (`F1 0.898`) |
| `val_451.jpg` (`Q5`, 183) | `12 TP`, `77 Loc`, `43 BG`, `171 Miss` | `112 TP`, `4 Loc`, `4 BG`, `71 Miss` (`F1 0.732`) | `115 TP`, `16 Loc`, `6 BG`, `68 Miss` (`F1 0.708`) | `141 TP`, `7 Loc`, `6 BG`, `42 Miss` (`F1 0.834`) |
| `val_504.jpg` (`Q5`, 349) | `78 TP`, `20 Loc`, `26 BG`, `271 Miss` | `272 TP`, `5 Loc`, `1 BG`, `77 Miss` (`F1 0.861`) | `295 TP`, `5 Loc`, `4 BG`, `54 Miss` (`F1 0.891`) | `278 TP`, `5 Loc`, `0 BG`, `71 Miss` (`F1 0.880`) |

Toàn bộ 3 nhóm lỗi nặng nhất do lệch domain COCO-80 (`person` trên vỏ hộp thuốc ở `val_167`, hộp kem đánh răng nằm ngang ở `val_63`, lốc 6-pack ở `val_82`) đã được khắc phục triệt để; ảnh dày nhất `val_504` (349 hộp) tăng từ `78 TP → 295 TP` (`F1 0.891`). Các ca khó còn lại chủ yếu là góc chụp xiên/che khuất trong khay (`val_451`) và một vài ảnh ngoại lai có nhãn khó/kệ tối (`val_95`, `val_464`).

---

## 5. Các Thử nghiệm Suy luận & Kiểm thử Downstream Post-Processing

### 5.1 Inference Sweep trên `val_spike50` (Stage 2)

| Variant (`val_spike50`) | `imgsz` / Resize | Head / NMS | `mAP@0.5` | `mAP@0.5:0.95` | `P` / `R` / `F1` (`@best`) | `Q5 mAP@0.5` | GPU p95 |
|---|---|---|---:|---:|---|---:|---:|
| `ep20` `1920_one2one` | `1920` letterbox | `o2o` | 0.9150 | 0.5902 | 0.8928 / 0.8748 / 0.8837 (`0.354`) | 0.9015 | 139.3 ms |
| `ep20` `1920_one2one_inter_area` | `1920` `INTER_AREA` | `o2o` | 0.9180 | 0.5913 | 0.8956 / 0.8788 / 0.8871 (`0.342`) | 0.9021 | 247.6 ms |
| **`ep20` `1920_one2many_iou06`** | **`1920` letterbox** | **`o2m, iou=0.6`** | **0.9250** | **0.5976** | **0.9022 / 0.8811 / 0.8915 (`0.402`)** | **0.9110** | **142.2 ms** |
| `ep20` `1920_one2many_iou07` | `1920` letterbox | `o2m, iou=0.7` | 0.9229 | **0.5993** | 0.9084 / 0.8741 / 0.8909 (`0.429`) | 0.9085 | 199.8 ms |
| `ep20` `1536_one2one` | `1536` letterbox | `o2o` | 0.9103 | 0.5895 | 0.8946 / 0.8694 / 0.8818 (`0.374`) | 0.8883 | 169.5 ms |
| `ep20` `1280_one2one` | `1280` letterbox | `o2o` | 0.9089 | 0.5880 | 0.9073 / 0.8497 / 0.8776 (`0.398`) | 0.8743 | 211.0 ms |
| `ep20` `1024_one2one` | `1024` letterbox | `o2o` | 0.8900 | 0.5687 | 0.8732 / 0.8413 / 0.8569 (`0.312`) | 0.8418 | 140.4 ms |
| `ep80` `1920_one2one` | `1920` letterbox | `o2o` | 0.9106 | 0.5773 | 0.8985 / 0.8833 / 0.8908 (`0.435`) | 0.9019 | 200.6 ms |
| `ep80` `1920_one2many_iou06` | `1920` letterbox | `o2m, iou=0.6` | 0.9155 | 0.5817 | 0.9112 / 0.8850 / 0.8979 (`0.511`) | 0.9002 | 172.4 ms |

*(Nhận xét nhanh: `cv2.INTER_AREA` nhỉnh nhẹ `+0.0030 mAP@0.5` nhưng cần tối ưu đường tiền xử lý; hạ `imgsz` xuống `1536`/`1280` vẫn giữ `mAP@0.5 >= 0.908`, chỉ giảm ở tầng dày `Q5`, là phương án dự phòng tốt nếu cần giảm tải CPU ở Sprint 3).*

### 5.2 Kiểm thử Downstream `gap_eval_valid_30` (30 ảnh `valid`, 96 GT gaps — chưa chạm `test`)

| Detector Input | `default_neighbor_median_k15` (`P / R / F1`) | `row_extent_k12` (`P / R / F1`, `fill_rate_mae`) |
|---|---|---|
| `oracle_gt` (hộp sản phẩm GT hoàn hảo) | `0.4494 / 0.4167 / 0.4324` | **`0.5000 / 0.5312 / 0.5152`** (`—`) |
| Stage 1 `ep10 o2o @0.25` | `0.3015 / 0.4271 / 0.3534` | `0.3768 / 0.5417 / 0.4444` (`0.0481`) |
| Stage 2 `ep20 o2o @0.25` / `@0.35` | `0.2649 / 0.4167 / 0.3239` · `0.2733 / 0.4271 / 0.3333` | `0.3224 / 0.5104 / 0.3952` (`0.0494`) · `0.2963 / 0.5000 / 0.3721` (`0.0370`) |
| **Stage 2 `ep20 o2m0.6 @0.25` / `@0.35`** | **`0.2848 / 0.4688 / 0.3543`** · `0.2830 / 0.4688 / 0.3529` | **`0.3649 / 0.5625 / 0.4426`** (`0.0565`) · `0.3553 / 0.5625 / 0.4355` (`0.0490`) |
| Stage 2 `ep80 o2o @0.25` / `@0.35` | `0.3358 / 0.4792 / 0.3948` · `0.3237 / 0.4688 / 0.3830` | `0.3759 / 0.5521 / 0.4473` (`0.0485`) · `0.3649 / 0.5625 / 0.4426` (`0.0407`) |

Kết quả này chỉ rõ: **nút thắt để đạt NFR-02 (`gap P >= 0.70, R >= 0.70`) hiện nằm ở thuật toán hậu xử lý (`ADR-0002` / `ADR-0003`) chứ không còn nằm ở detector**, vì ngay cả khi cấp hộp GT hoàn hảo (`oracle_gt`), post-processing v1 mới đạt `F1 = 0.5152` (chủ yếu do `edge_gap_fp` và `interior_unannotated_space`).

---

## 6. Phân tích Vấn đề Overfitting ở Stage 2 (`ep20` → `ep80`)

Theo dõi log huấn luyện Stage 2 (`80` epochs, mở `99.5%` tham số trên `1.000` ảnh `train`):

| Mốc Stage 2 | `train/box_loss` | `val/box_loss` | `train/cls_loss` | `val/cls_loss` | `ultralytics mAP50 / 50-95` | `common val mAP50 / 50-95` | `common val F1` (`@conf`) |
|---|---:|---:|---:|---:|---:|---:|---|
| Ep 1 | 1.3753 | 1.3093 | 0.7542 | 0.6508 | 0.9185 / 0.5829 | — | — |
| **Ep 20 (đỉnh)** | **1.2929** | **1.2939** | **0.5338** | **0.5486** | **0.9437 / 0.6070** | **0.9245 / 0.5930** | 0.8879 (`0.3330`) |
| Ep 50 | 1.1892 | 1.3093 | 0.4193 | 0.5599 | 0.9343 / 0.5995 | — | — |
| Ep 66 (`close_mosaic`) | 1.1516 | 1.3213 | 0.3763 | 0.5588 | 0.9322 / 0.5957 | — | — |
| Ep 80 (cuối kỳ) | 1.1215 | 1.3281 | 0.3553 | 0.5641 | 0.9316 / 0.5941 | 0.9150 / 0.5834 | 0.8934 (`0.4927`) |

- **Nguyên nhân:** Với `freeze=3` (`9.90M` tham số mở) trên tập `train` chỉ 1.000 ảnh, mô hình hội tụ rất nhanh sau khi đã warm-start từ Stage 1 và đạt đỉnh tổng quát hóa ngay ở **epoch 20** (`val/box_loss` và `val/cls_loss` tạo đáy quanh ep 17–24). Từ ep 25 đến 80, loss tập `train` tiếp tục giảm sâu nhưng loss tập `val` tăng đều — ngay cả khi tắt Mosaic ở ep 66 cũng không đảo chiều được xu hướng overfit nhẹ này.
- **Tác động hai mặt (`ep80` vs. `ep20`):** Overfitting làm suy giảm chất lượng xếp hạng tổng thể (`mAP@0.5` giảm `-0.0095`, `mAP@0.5:0.95` giảm `-0.0096`, `121/200` ảnh giảm `mAP@0.5:0.95`, `small` Recall@0.001 rớt `70.8% → 62.0%`), nhưng do điểm tự tin bị đẩy sắc hơn (`best_conf_f1` tăng `0.333 → 0.493`), tại một ngưỡng đơn lẻ `ep80` giảm được `dup_rate` (`0.86% → 0.15%`) nên `F1` nhỉnh nhẹ (`0.8934` vs `0.8879` của `ep20 o2o`).
- **Lý do chọn `ep20 o2m (iou=0.6)` thay vì `ep80`:** Dùng nhánh `one2many + NMS (iou=0.6)` trên chính trọng số chưa overfit **`ep20`** vừa triệt tiêu trùng lặp ngang `ep80` (`dup_rate = 0.15%`), vừa vượt `ep80` trên mọi chỉ số chính (`mAP@0.5: 0.9335 vs 0.9150`, `mAP@0.5:0.95: 0.6002 vs 0.5834`, `F1: 0.8958 vs 0.8934`, `Q5 mAP@0.5: 0.9297 vs 0.9087`) và giữ độ trễ GPU tốt hơn (`145.3 ms` vs `212.4 ms`).

---

## 7. Quyết định Hiện tại & Hướng Tiếp theo

1. **Chấp nhận kết quả fine-tune hiện tại (không train thêm ngay):** Với `mAP@0.5 = 0.9250` (`val_spike50`) / `0.9335` (`val`), mô hình vượt xa mục tiêu **NFR-01 (`>= 0.75`)** và tăng **`+0.5497`** so với baseline (`0.3753`), trong khi vẫn giữ lại **`6.23 / 10.0 GPU-hours`** dự phòng. Việc chạy thêm các ablation (`freeze=5`, `freeze=0`, `MuSGD`, regularization mạnh hơn) có lợi ích biên thấp và không phải ưu tiên hiện tại.
2. **Chốt detector làm việc cho giai đoạn cải thiện post-processing:** Sử dụng **`rsm-stage2-yolo26s-1920-f3/best_map50_95.pt`** (`ep20`, SHA-256 `2dcbc5cec1e65d0eb0724ed018250303b54787c22a6bbfa5f5777e01e82a61f5`) với cấu hình **`imgsz=1920`, `end2end=False` (`one2many`), `iou=0.6`, `max_det=1000`, ngưỡng `@best_conf_f1`** (`0.3802` trên `val` / `0.4021` trên `val_spike50`) làm đầu vào cố định để tập trung nâng cấp thuật toán gom hàng & phát hiện khoảng trống ([`ADR-0002`](../adr/0002-gap-detection-rule.md), [`ADR-0003`](../adr/0003-post-processing-rule.md)) hướng tới **NFR-02 (`P/R >= 0.70`)**.
3. **Hạng mục còn lại cho Sprint 3:**
   - Đo bổ sung **CPU `p95` latency** trên trọng số fine-tuned (khớp chuẩn NFR-03 `<= 5000 ms`, cùng protocol `warmup=5, n=50` như baseline).
   - Chạy đánh giá **một lần duy nhất trên tập `test` 200 ảnh** cho cả pretrained baseline lẫn model fine-tune chốt (cùng `common_coco101` evaluator) và tổng hợp vào `docs/EVAL_REPORT.md`.
   - Xuất model vào registry `models/<version>/` kèm `SHA256SUMS`, link tải Google Drive và `MODEL_CARD.md` (NFR-06).
