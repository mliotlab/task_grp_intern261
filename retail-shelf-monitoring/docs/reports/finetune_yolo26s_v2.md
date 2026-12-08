# YOLO26s Fine-Tuning v2 Report – `sku110k-shelf-v2` (Issue #207, follow-up to #46 & #137)

- **Base model:** `yolo26s.pt` (`9.95M` params, COCO-80 pretrained → single class `0: product`)
- **Dataset:** `sku110k-shelf-v2` (`1000 train / 200 val / 200 held-out test`, `seed=2026`, manifest SHA-256 `c18daf36f20b59c210c5a6265c65f024af26dd80ba80ce8215da01dc80fcf22d` — xem [`sku110k_eda.md`](sku110k_eda.md))
- **Training runtime:** Google Colab Pro NVIDIA L4 (`22.03 GiB` VRAM), Ultralytics `8.4.216` (`git commit e81405f` trên nhánh runner Colab nội bộ)
- **Local eval runtime:** NVIDIA GeForce RTX 3050 Laptop GPU, Python `3.13.9`, PyTorch `2.15.0+cu132`, Ultralytics `8.4.216` (cùng bộ chấm `common_coco101` với [`baseline_yolo26s.md`](baseline_yolo26s.md) và [`finetune_yolo26s.md`](finetune_yolo26s.md))
- **GPU budget used:** **`+2.20 GPU-hours`** cho v2 (`1.02 h` Stage 1 v2 + `1.18 h` Stage 2 v2) → tích lũy **`5.97 / 10.0 GPU-hours`** (còn **`4.03 h`** dự phòng)
- **Test-set isolation:** Tập `test` (`200` ảnh SKU-110K) và mọi tập `gap_eval/*/test` **chưa từng mở hay đánh giá**; giữ nguyên cho Sprint 3 `EVAL_REPORT.md` (NFR-01 / NFR-02).
- **Related ADR:** [`docs/adr/0007-yolo26s-finetuning-v2-strategy.md`](../adr/0007-yolo26s-finetuning-v2-strategy.md) (bổ sung cho [`ADR-0004`](../adr/0004-yolo26s-finetuning-strategy.md))
- **Date:** 2026-12-08

---

## 1. Động cơ, Thiết kế v2 & Ngân sách GPU

Ở Fine-Tuning v1 ([`finetune_yolo26s.md`](finetune_yolo26s.md)), Stage 2 (`freeze=3`, `80` epochs, `lr0=3e-4`) đạt đỉnh ở `ep20` rồi overfit mạnh từ `ep25 -> ep80` (`train/val` gap phình tới `+0.207 box / +0.209 cls`, `val` `mAP@0.5:0.95` giảm `-0.0096`, `small` Recall@0.001 rớt `70.8% -> 62.0%`). Phân tích mã nguồn Ultralytics `8.4.216` và log huấn luyện v1 chỉ ra 3 nguyên nhân kỹ thuật trực tiếp:

1. **Stage 1 dừng quá sớm (`10` epochs, `lrf=0.1`):** Neck+Head chưa hội tụ hết (`val/cls=0.612`), gây sốc gradient lớn khi mở khóa backbone ở Stage 2.
2. **Mở quá sâu (`freeze=3`, mở cả `P3/8`) với LR đồng nhất & không có neo trọng số:** Phá biên sản phẩm nhỏ và đẩy trọng số backbone trôi mạnh (`P4: 26.1% -> 36.4%`, `P5: 29.4% -> 45.2%`).
3. **`ModelEMA(decay=0.9999, tau=2000)` mặc định gần như bất hoạt trên 1.000 ảnh:** Với `nbs=16` (`62.5` bước/epoch), sau 30 epoch (`1,875` bước) decay thực tế mới đạt `0.6197` (chu kỳ bán rã `~0.03` epoch), không tạo được hiệu ứng làm mượt trọng số.

Fine-Tuning v2 áp dụng **Gói điều chuẩn đầy đủ** ([`ADR-0007`](../adr/0007-yolo26s-finetuning-v2-strategy.md)):

| Stage / Run | Config & Init | Freeze / Cơ chế chính | Schedule & LR | GPU Time (L4) | Weight chính (`sha256` 12-hex) |
|---|---|---|---|---:|---|
| **Stage 1 v2** (`rsm-stage1-v2-yolo26s-1920-f11-ep30`) | `stage1_v2_freeze11_ep30.yaml` ← `yolo26s.pt` | `freeze=11` (`0..10` khóa, `4.51M` mở; `40/40` BN `.eval()`) | `30` ep (`close_mosaic=6`), `AdamW`, `lr0=1e-3`, `lrf=0.02`, `batch=4, nbs=16` | `1.02 h` (`3,669.6 s`) | `best_map50_95.pt` @ **ep 29** (`ff058a4ca329`); `best_map50.pt` @ **ep 30** (`f34bad9130e2`) |
| **Stage 2 v2** (`rsm-stage2-v2-yolo26s-1920-f5-ep30`) | `stage2_v2_freeze5_ep30.yaml` ← Stage 1 v2 `best_map50.pt` ep 30 (`resume=False`) | `freeze=5` (`P1–P3` khóa, `9.65M` mở; `11/11` BN `.eval()`); **LLRD** (`P4=0.5×`, `P5=0.8×`, `Neck+Head=1.0×`, `9` nhóm); **Decoupled L2-SP** (`alpha=1.0` trên `29` tensor `L5..10`); **EMA** (`0.99`, `tau=150`, `1,993` cập nhật) | `30` ep (`close_mosaic=6`), `AdamW`, `lr0=1.5e-4`, `lrf=0.02`, `wd=5e-3`, `warmup=2.0`, `batch=4, nbs=16` | `1.18 h` (`4,246.3 s`) | `best_map50_95.pt` @ **ep 8** (`dc9e36bfc292`); `best_map50.pt` @ **ep 16** (`d8593a1c522d`); milestones `ep10`, `ep20` |
| **Post-hoc WiSE-FT** | `0.50 × Stage1_v2_ep30 + 0.50 × Stage2_v2_ep10` (raw FP64 EMA, không BN recal) | Không train thêm | Offline CPU (`< 2 s`) | `0.00 h` | **`wiseft_s1ep30_s2ep10_a50.pt`** (`16a7fc9f82e1`, **winner theo `Bal`**); á quân `wiseft_s1ep30_s2ep20_a50.pt` (`f490592ba8df`) |
| **Tổng cộng dự án (v1 + v2)** | `3.77 h` (v1) + `2.20 h` (v2) | `0` OOM, `0` allocator retry trên L4 | — | **`5.97 / 10.0 h`** | Còn **`4.03 h`** dự phòng |

---

## 2. Hội tụ & Hiệu quả Triệt tiêu Overfitting (v2 vs. v1)

### 2.1 Đường cong huấn luyện Stage 1 v2 (`30` ep) & Stage 2 v2 (`30` ep, log Ultralytics native `o2o`)

| Giai đoạn / Epoch | `train/box` | `val/box` | `gap box` (`val−train`) | `train/cls` | `val/cls` | `gap cls` (`val−train`) | Native `mAP@0.5` / `mAP@0.5:0.95` |
|---|---:|---:|---:|---:|---:|---:|---|
| **Stage 1 v2** · Ep 10 | 1.3936 | 1.3188 | `-0.0748` | 0.6840 | 0.6121 | `-0.0719` | `0.9333 / 0.5908` |
| Stage 1 v2 · Ep 20 | 1.3223 | 1.2860 | `-0.0363` | 0.5867 | 0.5630 | `-0.0237` | `0.9409 / 0.6055` |
| Stage 1 v2 · Ep 29 (`best_map50_95`) | 1.2846 | **1.2763** | `-0.0083` | 0.5279 | 0.5482 | `+0.0203` | `0.9436 / 0.6119` |
| **Stage 1 v2 · Ep 30 (`best_map50`)** | 1.2817 | 1.2780 | `-0.0037` | 0.5246 | **0.5461** | `+0.0215` | **`0.9441 / 0.6119`** |
| **Stage 2 v2** · Ep 1 | 1.3396 | 1.2885 | `-0.0511` | 0.6578 | 0.5896 | `-0.0682` | `0.9330 / 0.6016` |
| **Stage 2 v2 · Ep 8 (`best_map50_95`)** | 1.2921 | **1.2708** | **`-0.0214`** | 0.5570 | 0.5382 | **`-0.0188`** | `0.9447 / 0.61374` |
| Stage 2 v2 · Ep 10 (milestone WiSE-FT) | 1.2954 | 1.2717 | `-0.0237` | 0.5486 | 0.5358 | `-0.0128` | `0.9450 / 0.61359` |
| **Stage 2 v2 · Ep 16 (`best_map50`)** | 1.2792 | 1.2739 | **`-0.0053`** | 0.5189 | **0.5315** | **`+0.0125`** | **`0.94549 / 0.61365`** |
| Stage 2 v2 · Ep 20 | 1.2646 | 1.2760 | `+0.0114` | 0.5010 | 0.5356 | `+0.0346` | `0.9443 / 0.6125` |
| Stage 2 v2 · Ep 30 (cuối kỳ) | 1.2543 | 1.2811 | **`+0.0269`** | 0.4751 | 0.5372 | **`+0.0621`** | `0.9429 / 0.6106` |
| *Đối chiếu Stage 2 v1 · Ep 80 (cuối kỳ)* | *1.1215* | *1.3281* | ***`+0.2066`*** | *0.3553* | *0.5641* | ***`+0.2088`*** | *`0.9316 / 0.5941`* |

**Nhận xét chính:**
- **Stage 1 v2 `ep30` một mình đã vượt Stage 2 v1 về độ khít hộp:** Đạt `val` `0.9323 / 0.6043 / F1=0.8957` (`o2m 0.60`, `common_coco101`), tăng **`+0.0041 mAP@0.5:0.95`** so với Stage 2 v1 `ep20` (`0.6002`) mà chưa cần mở khóa bất kỳ lớp backbone nào.
- **Stage 2 v2 triệt tiêu hiện tượng sập overfit của v1:** Chênh lệch `val − train` cuối kỳ giảm từ `+0.207 / +0.209` (v1) xuống còn `+0.027 / +0.062` (giảm `~5×–8×`), `val/cls` lập kỷ lục thấp mới (`0.5315` @ ep16), và `val/box` lập đáy `1.2702–1.2708` (@ ep8–9).
- **Độ trôi trọng số backbone được kiểm soát chặt bằng L2-SP + LLRD:** So với anchor Stage 1 v2 `ep30`, độ lệch chuẩn tương đối trên `P1–P3` là `0.0%`, `P4` chỉ `5.1% -> 6.6% -> 7.1%` (so với v1 `26.1% -> 36.4%`), và `P5` chỉ `7.5% -> 9.9% -> 10.9%` (so với v1 `29.4% -> 45.2%`).

---

## 3. Khám phá Cấu hình Suy luận v2-native & Ablation WiSE-FT / SWA (`val_spike50`)

Thay vì áp đặt cố định cấu hình `o2m iou=0.60` của v1, toàn bộ quá trình tìm cấu hình tối ưu cho v2 được chạy độc lập trên `val_spike50` (`50` ảnh, `7,284` GT, `eval=common_coco101`) trước khi kiểm chứng trên toàn bộ `val` (`200` ảnh):

### 3.1 Quét NMS IoU trên Stage 2 v2 (`ep16`)

| Mode (`imgsz=1920`, `max_det=1000`) | `mAP@0.5` | `mAP@0.5:0.95` | `F1` | `dup` | `loc` | `bg` |
|---|---:|---:|---:|---:|---:|---:|
| `o2o` (`end2end=True`) | 0.9213 | 0.6000 | 0.8847 | 33 | 204 | 443 |
| `o2m iou=0.50` | 0.9233 | 0.5975 | **0.8918** | 1 | 250 | 482 |
| `o2m iou=0.55` | **0.9240** | 0.5986 | 0.8917 | 4 | 252 | 482 |
| `o2m iou=0.60` | 0.9238 | 0.6000 | 0.8912 | 11 | 252 | 483 |
| `o2m iou=0.65` | 0.9232 | 0.6009 | 0.8909 | 14 | 252 | 485 |
| `o2m iou=0.70` | 0.9223 | 0.6014 | 0.8906 | 19 | 253 | 486 |
| `o2m iou=0.75` | 0.9212 | **0.6022** | 0.8900 | 9 | 189 | 390 |

Nhánh `one2many + NMS` tiếp tục vượt `one2one` rõ rệt; tăng `iou` từ `0.55 -> 0.70` đánh đổi nhẹ `mAP@0.5` để lấy `mAP@0.5:0.95` cao hơn, tạo vùng cân bằng quanh `iou = 0.60–0.65`.

### 3.2 WiSE-FT & SWA: Raw EMA vs. BN Recalibration (`batch=1` trên `200` ảnh `train`)

| Ứng viên post-hoc (`val_spike50`, `o2m`) | `mAP@0.5` | `mAP@0.5:0.95` | `P` / `R` / `F1` | `Δ mAP50-95` do BN recal |
|---|---:|---:|---|---:|
| `wiseft_s1ep30_s2ep20_a50` (**raw EMA**) | **0.9237** | **0.6039** | `0.9112 / 0.8745 / 0.8925` | — |
| `wiseft_s1ep30_s2ep20_a50` (**BN recal**) | 0.9181 | 0.5941 | `0.9120 / 0.8611 / 0.8858` | **`-0.0098`** |
| `swa_peak_ep8_10_16` (**raw EMA**) | 0.9233 | **0.6039** | `0.8988 / 0.8801 / 0.8894` | — |
| `swa_peak_ep8_10_16` (**BN recal**) | 0.9194 | 0.5962 | `0.8995 / 0.8729 / 0.8860` | **`-0.0077`** |
| `swa_tail_ep26_to_30` (**raw EMA**) | 0.9210 | 0.5993 | `0.9120 / 0.8699 / 0.8905` | — |
| `swa_tail_ep26_to_30` (**BN recal**) | 0.9163 | 0.5950 | `0.9139 / 0.8690 / 0.8909` | **`-0.0043`** |

**Phát hiện quan trọng:** Chạy lại BN recalibration với `batch=1` phá vỡ thống kê running mean/var đã được làm mượt qua `1,993` bước EMA, làm tụt **`-0.0043` tới `-0.0098 mAP@0.5:0.95`**. Ngược lại, trộn trực tiếp **raw FP64 EMA** giữa đỉnh Stage 1 v2 (`ep30`) và giai đoạn hội tụ sạch của Stage 2 v2 (`ep10` / `ep20`) tăng đều cả `mAP@0.5` lẫn `mAP@0.5:0.95`. Đồng thời **SWA-Peak (`ep8+10+16`)** thắng rõ **SWA-Tail (`ep26..30`)** (`0.6039` vs `0.5993`).

---

## 4. Kết quả Chính trên `val_spike50` (50 ảnh) & `val` Đầy đủ (200 ảnh)

### 4.1 Bảng xếp hạng tổng hợp (`eval=common_coco101`, `imgsz=1920`, `max_det=1000`)

Tiêu chí chọn mô hình cân bằng: `Bal = 0.45·mAP@0.5 + 0.45·mAP@0.5:0.95 + 0.10·F1`.

| Model / Checkpoint | Mode | Split | `mAP@0.5` | `mAP@0.5:0.95` | `P` / `R` / `F1` | Best Conf | **`Bal`** | GPU p95 (RTX 3050) |
|---|---|---|---:|---:|---|---:|---:|---:|
| *Pretrained `yolo26s.pt` (baseline)* | *tile `1024`, `o2o`* | *`val_spike50`* | *0.3753* | *0.1731* | *`0.3999 / 0.5361 / 0.4581`* | *0.0111* | *0.29259* | *1153.6 ms* |
| *Stage 2 v1 `ep20` (đã lưu)* | *`o2m iou=0.60`* | *`val_spike50`* | *0.9250* | *0.5976* | *`0.9022 / 0.8811 / 0.8915`* | *0.4021* | *0.77432* | *142.2 ms* |
| Stage 1 v2 `ep30` (`best_map50`) | `o2m iou=0.60` | `val_spike50` | 0.9238 | 0.6011 | `0.8994 / 0.8777 / 0.8884` | 0.3818 | 0.77504 | — |
| **Stage 2 v2 `wiseft_s1ep30_s2ep10_a50`** | **`o2m iou=0.65`** | **`val_spike50`** | **0.9259** | **0.6051** | `0.8995 / 0.8823 / 0.8908` | 0.4181 | **0.77803** | **139.8 ms** |
| — | — | — | — | — | — | — | — | — |
| *Stage 2 v1 `ep20` (đã lưu)* | *`o2m iou=0.60`* | *`val` (200)* | ***0.9335*** | *0.6002* | *`0.9042 / 0.8874 / 0.8958`* | *0.3802* | *0.77975* | *145.3 ms* |
| Stage 1 v2 `ep30` (`best_map50`) | `o2o` | `val` (200) | 0.9274 | 0.6012 | `0.8954 / 0.8787 / 0.8870` | 0.3446 | 0.77657 | 139.1 ms |
| Stage 1 v2 `ep30` (`best_map50`) | `o2m iou=0.60` | `val` (200) | 0.9323 | 0.6043 | `0.9062 / 0.8855 / 0.8957` | 0.3818 | 0.78104 | 158.4 ms |
| Stage 2 v2 `ep8` (`best_map50_95`) | `o2o` | `val` (200) | 0.9255 | 0.6021 | `0.9028 / 0.8727 / 0.8875` | 0.3830 | 0.77617 | 186.8 ms |
| Stage 2 v2 `ep16` (`best_map50`) | `o2o` | `val` (200) | 0.9260 | 0.6011 | `0.8980 / 0.8831 / 0.8905` | 0.3686 | 0.77624 | 208.2 ms |
| Stage 2 v2 `ep16` (`best_map50`) | `o2m iou=0.60` | `val` (200) | 0.9295 | 0.6030 | `0.9039 / 0.8910 / 0.8974` | 0.3983 | 0.77936 | 144.1 ms |
| Stage 2 v2 `swa_peak_ep8_10_16` | `o2m iou=0.60` | `val` (200) | 0.9309 | 0.6047 | `0.9112 / 0.8816 / 0.8961` | 0.4307 | 0.78063 | 145.0 ms |
| Stage 2 v2 `wiseft_s1ep30_s2ep20_a50` | `o2m iou=0.60` | `val` (200) | 0.9316 | 0.6052 | `0.9037 / 0.8910 / 0.8973` | 0.3965 | 0.78129 | 159.8 ms |
| Stage 2 v2 `wiseft_s1ep30_s2ep20_a50` | `o2m iou=0.65` | `val` (200) | 0.9310 | 0.6065 | **`0.9114 / 0.8829 / 0.8969`** | 0.4299 | 0.78157 | 143.7 ms |
| Stage 2 v2 `wiseft_s1ep30_s2ep20_a50` | `o2m iou=0.70` | `val` (200) | 0.9298 | **0.6071** | `0.9105 / 0.8829 / 0.8965` | 0.4299 | 0.78126 | 186.9 ms |
| **Stage 2 v2 `wiseft_s1ep30_s2ep10_a50` (Winner)** | **`o2m iou=0.65`** | **`val` (200)** | **0.9314** | **0.6067** | `0.9074 / 0.8836 / 0.8953` | **0.4181** | **0.78168** | **143.9 ms** *(sweep: 139.8 ms)* |

### 4.2 Phân tích sâu Winner (`wiseft_s1ep30_s2ep10_a50`, `o2m 0.65`) vs. Stage 2 v1 (`ep20`, `o2m 0.60`) trên `val` (200 ảnh)

- **Bứt phá ở định vị chặt (`AP@0.75..0.95` & độ khít box):**
  - `AP@0.75`: `0.7049` vs `0.6937` (**`+0.0112`**); `AP@0.80`: `0.5329` vs `0.5175` (**`+0.0154`**); `AP@0.85`: `0.2993` vs `0.2799` (**`+0.0194`**); `AP@0.90`: `0.0882` vs `0.0755` (**`+0.0127`**).
  - Độ khít TP: `Mean IoU = 0.8307` (vs `0.8285`), `% TP IoU >= 0.85 = 48.65%` (vs `47.21%`), `% TP IoU >= 0.90 = 22.76%` (vs `21.52%`).
- **Phân tích lỗi TIDE (`@best_conf_f1`):**
  - Winner v2 giảm lỗi định vị `Loc: 992 vs 1,063` (`-71`) và giảm nhiễu nền `BG: 1,618 vs 1,671` (`-53`), giúp `Precision` nhỉnh hơn (`0.9074 vs 0.9042`).
  - Đổi lại, ở ngưỡng tối ưu `0.4181`, `Missed` tăng nhẹ (`3,440 vs 3,324`, `Recall: 0.8836 vs 0.8874`) và `Dup` tăng nhẹ (`54 vs 43` do `iou=0.65`).
- **Theo phân tầng mật độ `Q1`–`Q5` và kích thước đối tượng (`val` 200):**
  - Winner v2 thắng `mAP@0.5:0.95` trên **4/5 phân tầng** (`Q2: 0.6592 vs 0.6486`, `Q3: 0.6313 vs 0.6176`, `Q4: 0.5774 vs 0.5678`, `Q5: 0.5900 vs 0.5869`), chỉ thấp hơn nhẹ ở `Q1` (`0.5949 vs 0.5972`; `mAP@0.5: 0.9022 vs 0.9207`).
  - **Bảo vệ vượt trội khả năng phát hiện đối tượng nhỏ (`small`, 568 GT):** `Recall@0.001 = 75.00%` (v1 `70.07%`, **`+4.93%`**), `Recall@0.05 = 59.33%` (v1 `55.28%`, **`+4.05%`**) — xác nhận việc khóa `P3/8` (`freeze=5`) bảo toàn thành công đặc trưng vật nhỏ. Tuy nhiên ở ngưỡng đơn cao `best_conf=0.4181`, `small Recall` giảm còn `27.11%` (v1 `30.63%` ở `0.3802`).
- **Kiểm tra độ phân giải & độ trễ GPU (RTX 3050, `val_spike50`, NFR-03 `<= 2000 ms`):**
  - `1920`: `mAP50=0.9259, mAP50-95=0.6051, F1=0.8908` · `p50=116.0 ms / p95=139.8 ms` (**Pass `14.3×` headroom**).
  - `1536`: `mAP50=0.9185, mAP50-95=0.5968, F1=0.8852` · `p50=83.8 ms / p95=104.0 ms`.
  - `1280`: `mAP50=0.9128, mAP50-95=0.5907, F1=0.8850` · `p50=67.6 ms / p95=91.1 ms`.

---

## 5. Kiểm thử Nối Downstream: Post-Processing v2 Gap Detection (`roboflow_v4/valid`)

Để kiểm chứng giá trị thực tế lên bài toán phát hiện khoảng trống (NFR-02: `P >= 0.70, R >= 0.70`), trọng số winner `wiseft_s1ep30_s2ep10_a50.pt` (`imgsz=1920, o2m iou=0.65`) được xuất nhãn qua `export_gap_eval_preds.py` (`6,266` box `@conf >= 0.05` trên 30 ảnh `roboflow_v4/valid`, 161 GT gaps) và đưa nguyên bản vào pipeline **Post-Processing v2** (`Stage 1 -> Stage 2A -> Stage 2B SigLIP2`, nhánh `feat/139-rsm-postprocess-gap-v2`), đối chiếu trực tiếp với kết quả Stage 2 v1 (`ep20_o2m06`) đã lưu sẵn:

| Detector & Mode | `conf` | Stage cuối | Pred | TP / FP / FN | **P** | **R** | **F1** | Mean `IoU_x` | Lat mean / p95 | NFR-02 |
|---|---:|---|---:|:---:|---:|---:|---:|---:|---:|:---:|
| *v1 `ep20_o2m06` (global `2.3887`)* | *`0.3802`* | *`+ Stage 2B`* | *185* | *129 / 56 / 32* | *0.6973* | *0.8012* | *0.7457* | *0.8254* | *195.0 / 436.8 ms* | *FAIL* |
| ***v1 `ep20_o2m06` (split `2.209/4.445`)*** | ***`0.3802`*** | ***`+ Stage 2B`*** | ***154*** | ***119 / 35 / 42*** | ***0.7727*** | ***0.7391*** | ***0.7556*** | *0.8316* | *209.9 / 492.5 ms* | ***PASS*** |
| v2 `wise10_o2m65` (global) | `0.3802` | `+ Stage 2B` | 182 | 115 / 67 / 46 | 0.6319 | 0.7143 | 0.6706 | 0.8363 | 222.9 / 459.0 ms | FAIL |
| v2 `wise10_o2m65` (split) | `0.3802` | `+ Stage 2B` | 161 | 110 / 51 / 51 | 0.6832 | 0.6832 | 0.6832 | 0.8354 | 209.7 / 472.9 ms | FAIL |
| v2 `wise10_o2m65` (global, `best_conf_f1`) | `0.4181` | `+ Stage 2B` | 178 | 116 / 62 / 45 | 0.6517 | 0.7205 | 0.6844 | **0.8376** | 208.2 / 450.4 ms | FAIL |
| **v2 `wise10_o2m65` (split, `best_conf_f1`)** | **`0.4181`** | **`+ Stage 2B`** | **157** | **112 / 45 / 49** | **0.7134** | **0.6957** | **0.7044** | **0.8362** | **201.2 / 470.2 ms** | **FAIL\*** |
| v2 `wise10_o2m65` (CPU `1->2A` only) | `0.3802` | `+ Stage 2A` | 246 | 124 / 122 / 37 | 0.5041 | 0.7702 | 0.6093 | 0.8362 | 19.7 / 28.5 ms | FAIL |
| v2 `wise10_o2m65` (CPU `1->2A` only) | `0.4181` | `+ Stage 2A` | 241 | 124 / 117 / 37 | 0.5145 | 0.7702 | 0.6169 | **0.8390** | 17.9 / 26.6 ms | FAIL |

*\*Thiếu đúng **1 TP** (`112/161 = 0.6957` so với `113/161 = 0.7019`) để đạt NFR-02, trong khi `Precision = 0.7134` đã đạt.*

### Phân tích 3 nguyên nhân khiến Gap F1 giảm `-0.0512` dù Detector có `Bal` và `mAP@0.5:0.95` cao hơn

Mặc dù chất lượng biên gap tăng rõ (`Mean IoU_x = 0.8362–0.8376` vs `0.8254–0.8316`) và **Stage 2B SigLIP2 hoạt động tốt hơn trên crop của v2** (ở `split @0.4181`, Stage 2B loại `72 FP / 12 TP` so với v1 `68 FP / 17 TP`), toàn bộ phần tụt điểm nằm ở **Stage 1 (`-6 TP, +27 FP`)** và **Stage 2A (`-6 TP` thêm nữa)**:

1. **Hiệu ứng gộp gap khi hụt Product Recall cục bộ (`-2 TP, +1 FP` từ 1 sản phẩm bị sót):** Trên đúng 30 ảnh `val30` (`4,427` product GT), v2 `@0.4181` có `P=0.9073` ngang v1 (`0.9078`), `loc=146 < 152` tốt hơn v1, nhưng `Recall = 0.8974` vs `0.9094` (sót thêm `53` sản phẩm). Chỉ cần sót 1 hộp tối màu nằm giữa 2 khoảng trống (thấy trực tiếp ở `val_200.jpg` Row `R2`, `val_242.jpg` GT 1 & 12, `val_233.jpg` GT 1, `val_315.jpg` GT 3), Stage 1 lập tức gộp 2 gap thành 1 box dài có `IoU_x < 0.50`, biến 2 TP thành 2 FN + 1 FP.
2. **Hàng "ma" (`phantom rows` 1–3 box) ở Stage 1 do rule-base dựng hàng quá nhạy:** Tổng số hàng gom tăng từ `224` (v1) lên `233` (`@0.3802`) / `231` (`@0.4181`). Các box đơn lẻ ở viền trên hoặc lớp hộp xếp chồng tạo ra hàng chỉ có `1–3` sản phẩm (`val_242`: `R0(n=1), R2(n=3)`; `val_180`: `n=1, n=3`; `val_171`: `n=2`; `val_104`: `n=3`; `val_220`: `n=1`), từ đó sinh hàng loạt FP kéo ngang toàn kệ và làm `Fill Rate` rớt `-10%` tới `-15%`.
3. **Stage 2A (`low_conf_min = 0.12`, calibrate theo v1) xóa oan `9 TP` trên v2 (gấp 3 lần v1: `3 TP`):** Toàn bộ **3/3 GT gap mới** mà detector v2 phát hiện tốt hơn v1 ở Stage 1 (`val_169`, `val_193`, `val_324`) đều bị Stage 2A xóa sạch vì v2 hạ confidence các box ảo đó vào đúng vùng `[0.124, 0.360]` của Stage 2A; `4/9` TP bị xóa chỉ có `low_conf <= 0.152`. Thử độ nhạy nhanh trên CPU cho thấy nâng `low_conf_min` lên `0.20 / 0.25` cứu ngay `+4` tới `+5 TP` ở Stage 2A.

**Kết luận kiến trúc quan trọng:** Sự sụt giảm này không xuất phát từ lỗi của detector v2 (ngược lại v2 có `mAP@0.5:0.95` và `IoU_x` cao nhất dự án), mà chứng minh **Stage 1 dựng hàng theo rule-base nhiều ngưỡng cùng Stage 2A hiện tại bị overfit khá nặng theo phân bố bbox/confidence của model v1 (`ep20_o2m06`)**.

---

## 6. Quyết định & Hướng Tiếp theo

1. **Chốt kết quả Fine-Tuning v2 (Issue `#207`) — dừng train thêm cho detector 1-class:**
   - **Product Detector cân bằng tốt nhất (`Bal = 0.78168`, `mAP@0.5:0.95 = 0.6067`):** `wiseft_s1ep30_s2ep10_a50.pt` (SHA-256 `16a7fc9f82e17b4317055a5698f3ed1f248a86155ddde9a511ea5e22d6aba376`) tại `imgsz=1920, end2end=False (o2m), iou=0.65, max_det=1000, conf=0.4181`.
   - **Á quân thiên về Recall/F1 (`F1 = 0.8973, R = 0.8910`):** `wiseft_s1ep30_s2ep20_a50.pt` (SHA-256 `f490592ba8df...`) tại `o2m iou=0.60`, lưu dự phòng cho các đánh giá ưu tiên độ phủ.
   - **Working detector cho Post-Processing v2 chưa chỉnh ngưỡng:** Giữ nguyên v1 `ep20_o2m06` (đã PASS NFR-02 `F1=0.7556` trên `roboflow_v4/valid`) để tránh tune đè ngưỡng rule-base trên 30 ảnh `valid`.
2. **Hướng kiến trúc tiếp theo (Sprint 3):** Thay vì tiếp tục tối ưu biên nhỏ cho detector 1-class hay tinh chỉnh thủ công hàng chục ngưỡng Stage 1, tập trung vào **phân đoạn vùng kệ (Shelf Segmentation ROI)** và/hoặc nghiên cứu phát hiện trực tiếp để loại bỏ hoàn toàn hàng ma ở mép kệ và giảm phụ thuộc vào rule-base dựng hàng.
3. **Ngân sách & Cách ly tập `test`:** Còn **`4.03 / 10.0 GPU-hours`** cho bước triển khai tiếp theo; tập `test` (`200` ảnh SKU-110K và `gap_eval/*/test`) tiếp tục giữ kín cho đến khi chốt `docs/EVAL_REPORT.md` và `MODEL_CARD.md`.
