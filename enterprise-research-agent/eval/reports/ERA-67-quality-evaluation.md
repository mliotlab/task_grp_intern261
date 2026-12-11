# Đánh giá chất lượng & kiểm định trích dẫn Baseline (ERA-67)

Báo cáo ghi nhận kết quả đánh giá Baseline Full 5-step Research Pipeline trên bộ 30 câu hỏi tiếng Việt `v1` và tập dữ liệu 80 tài liệu NIST PDF (`25,490` chunks). Kết quả được lưu trung thực theo đúng thực tế đo đạc, kể cả các mục tiêu NFR chưa đạt để làm căn cứ cho phân tích lỗi (`ERA-74`) và tối ưu ở Sprint 4 (`ERA-90`).

## 1. Cấu hình & phạm vi đo

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 2026-12-09 |
| Mã nguồn đánh giá | `5604508` (+ fix harness Judge `4a6b08c`: timeout 120s, xử lý `httpx2`) |
| Bộ dữ liệu | `eval/datasets/v1/questions.jsonl` (30 câu, SHA-256 `c02cf6cd...2936e`) |
| Corpus thực nghiệm | 80 file PDF chuẩn NIST (`25,490` chunks đã index, 0 lỗi) |
| Pipeline sinh báo cáo | `LLM_PROVIDER=gemini`, `gemini-3.5-flash-lite`, `prompt_version=v1` |
| Retrieval & Embedding | `intfloat/multilingual-e5-small` (CUDA RTX 4050), `TOP_K=5`, `MAX_EVIDENCE=10` |
| LLM-as-a-Judge | `gemini-3.6-flash`, `judge_prompt=v1` (`ADR-0003` Mục 6; model dự phòng sau khi `gemini-3.8-flash` gặp HTTP 504 vượt 45s và cạn 20/20 RPD) |
| Chấm tay & lấy mẫu | `R3-HoangNhan`, seed tái lập `20261209` (`52/100` citations, `16/30` báo cáo: `12/12` báo cáo trả lời + `4` báo cáo từ chối, đạt `≥ 15` mẫu theo `ADR-0003` Mục 4) |

## 2. Tổng hợp kết quả theo NFR

| Chỉ tiêu | Ngưỡng mục tiêu | Kết quả đo | Đạt? | Ghi chú chính |
| --- | --- | --- | --- | --- |
| **NFR-01** Citation Accuracy | ≥ 90% | **42/52 (80.77%)** | **Chưa đạt** | `0/52` lỗi dịch Việt–Anh; đơn nguồn `31/32 (96.88%)`, đa nguồn `11/20 (55.00%)` |
| **NFR-02** Key-point Coverage | ≥ 70% | **15.56%** | **Chưa đạt** | `18/30` từ chối chuẩn (`0%`); `12/30` có báo cáo đạt TB `38.89%`; `0` unverified excerpt |
| **NFR-02** Đối chiếu mù 16 mẫu | Kiểm chứng Judge (≥ 15 mẫu) | **43/44 (97.73%), κ = 0.950** *(12/12 trả lời)* | **Khớp cao** | Số chính tính trên 12/12 báo cáo có gọi Judge (loại `rule_scored`); tổng 16 mẫu đạt `58/59 (98.31%), κ = 0.956` |
| **NFR-03** Research Latency p95 | ≤ 180 s | **166.6 s** (`server_e2e`) | **Đạt** | Đo trên eval tuần tự 30 job đơn luồng (không thay thế gate load test `ERA-72`); `client_e2e` 169.0 s, `queue_wait` 10.0 s, `server_run` 161.8 s, `processing` 154.2 s |

## 3. Kiểm định trích dẫn đa ngôn ngữ (NFR-01)

Từ `100` dòng trích dẫn xuất bởi `eval.export` trên 12 báo cáo trả lời, hệ thống bốc ngẫu nhiên `52` mẫu (`SEED=20261209`) để đối chiếu từng cặp `(claim_context tiếng Việt, chunk_text tiếng Anh)` trong [era67-nfr01-citation-audit.csv](era67-nfr01-citation-audit.csv).

- **Độ chính xác trích dẫn:** `42/52 = 80.77%` (thấp hơn ngưỡng `90%` là `9.23` điểm phần trăm).
- **Lỗi chuyển ngữ Việt–Anh (`cross_lingual_issue`):** `0/52` (`0%`) — mô hình giữ đúng thuật ngữ chuẩn NIST (PDP, PEP, SSDF, ABAC, overlays).
- **Phân rã `single-marker` vs `multi-marker` (tiêu chí nghiêm ngặt từng chunk):**
  - Câu gắn **1 marker đơn** (`32` mẫu): đạt **`31/32 (96.88%)`** (chỉ 1 ca thiếu vế ở `q14 [2]`).
  - Câu ghép **nhiều marker** cuối câu như `[1], [4], [6]` (`20` mẫu): chỉ đạt **`11/20 (55.00%)`**, chiếm **`9/10` ca `no`** vì một chunk đơn lẻ không đủ chứng minh toàn bộ câu tổng hợp nhiều vế (cộng 1 ca chọn nhầm đoạn định nghĩa IDS/IPS ở `q21 [4]`).

| Mẫu | Câu / Marker | Loại câu | Tài liệu (trang) | Lý do `unsupported` chính |
| --- | --- | --- | --- | --- |
| `#6` | `q01 [6]` | `multi` | `NIST-SP-800-207.pdf` (31) | Chỉ hỗ trợ vế PEP quản lý đường truyền, thiếu phần PDP/ngắt kết nối |
| `#14` | `q08 [2]` | `multi` | `NIST-SP-800-122.pdf` (5) | Chỉ nêu tiêu chí phân mức PII, chưa chứng minh 3 mức & safeguard |
| `#21`, `#23` | `q09 [9]`, `[6]` | `multi` | `NIST-SP-800-204B.pdf` (24, 16) | Mỗi đoạn chỉ chứng minh một phần tính năng, thiếu vế không sửa mã nguồn |
| `#29` | `q14 [2]` | `single` | `NIST-SP-800-207A.pdf` (9) | Nêu microservices liên kết lỏng lẻo, thiếu vế cơ chế bảo mật chuyên biệt |
| `#40` | `q21 [4]` | `multi` | `NIST-SP-800-94.pdf` (15) | Chứa định nghĩa IDS/IPS, không nói về anomaly-based & false positives |
| `#44`, `#47`, `#48` | `q26 [5]`, `[6]`, `[10]` | `multi` | `SP-800-204B` (6, 35), `207A` (11) | Câu tổng hợp gộp nhiều vế, từng chunk thiếu ý control/data plane hoặc cập nhật độc lập |
| `#52` | `q28 [8]` | `multi` | `NIST-SP-800-213.pdf` (16) | Chỉ nhắc SP 800-53B làm điểm khởi đầu IoT, thiếu quy trình tailoring/overlays |

## 4. Key-point Coverage & đối chiếu mù 16 báo cáo (NFR-02)

### 4.1 Kết quả tự động trên 30 câu (`gemini-3.6-flash`)
- **`30/30` jobs `succeeded`**, `0` unknown, `0` `unverified_excerpt`, `end_to_end_coverage = verified_end_to_end_coverage = 15.56%`.
- **Phân bố:** `1` câu `100%` (`q08`), `2` câu `75%` (`q11`, `q18`), `2` câu `50%` (`q09`, `q21`), `2` câu `33.3%` (`q01`, `q15`), `2` câu `25%` (`q05`, `q26`), `3` câu có báo cáo nhưng `0%` (`q14`, `q24`, `q28`), và **`18` câu (60%) trả mẫu từ chối chuẩn (`rule_scored`, `0%`)**.

### 4.2 Đối chiếu mù 16 báo cáo (59 key points; 12/12 báo cáo trả lời làm số chính)
Do phải dùng model dự phòng `gemini-3.6-flash`, nhóm mở rộng mẫu đối chiếu thủ công từ `10` lên `16` báo cáo (`≥ 15` mẫu theo `ADR-0003` Mục 4): toàn bộ `12/12` báo cáo có trả lời thực sự gọi Judge và `4` báo cáo từ chối từ hạt giống `SEED=20261209`. Người chấm không xem `judge_covered` trước khi hoàn tất ([era67-nfr02-manual-vs-judge.csv](era67-nfr02-manual-vs-judge.csv), [era67-baseline-summary.json](era67-baseline-summary.json)). Để tránh 15 ý của nhóm từ chối (`rule_scored`, tự động chấm `0` không gọi Judge) làm tăng giả tạo độ đồng thuận, **nhóm `12/12` báo cáo có trả lời là số đo chính**:

| Nhóm mẫu (`SEED=20261209` + toàn bộ nhóm trả lời) | Số báo cáo | Số key points | Người chấm | Judge (`3.6-flash`) | Đồng thuận |
| --- | --- | --- | --- | --- | --- |
| **Số chính — Báo cáo trả lời (`12/12`)** | **12** | **44** | **15/44 (Macro 36.11%)** | **16/44 (Macro 38.89%)** | **43/44 (97.73%), κ = 0.950** |
| Số phụ — Báo cáo từ chối (`rule_scored`: `q02, q13, q19, q23`) | 4 | 15 | 0/15 | 0/15 *(tự động)* | 15/15 (100.00%) |
| Số phụ — Tổng hợp cả 16 mẫu | 16 | 59 | 15/59 (Macro 27.08%) | 16/59 (Macro 29.17%) | 58/59 (98.31%), κ = 0.956 |

- **Điểm bất đồng duy nhất (`1/44` trên nhóm trả lời — `q15 kp#1`):** Người chấm đánh `no` vì báo cáo thiếu ý *dữ liệu alignment*, trong khi Judge đánh `yes` do đã nêu đủ *training, testing và fine-tuning provenance*.

## 5. Nguyên nhân gốc & hướng xử lý cho Sprint 4 (`ERA-74`, `ERA-90`)

1. **Truy hồi chéo ngôn ngữ Việt → Anh chưa hiệu quả:** Câu hỏi con tiếng Việt truy vấn bằng BM25 + `multilingual-e5-small` (384 chiều) trên `25,490` chunks hay kéo trang bìa, mục lục hoặc header lặp lại thay vì đoạn nội dung định nghĩa.
2. **Prompt `write` quá bảo thủ & thói quen dồn marker:** Quy tắc *"từ chối khi thiếu chứng cứ"* khiến model bỏ cả câu trả lời dù đã có một phần ý (`60%` câu bị từ chối — `18/30`; số ca từ chối oan cụ thể sẽ được phân loại chi tiết trong `ERA-74`), đồng thời hay dồn chùm `[a], [b], [c]` cuối câu tổng hợp làm giảm NFR-01 theo tiêu chí từng nguồn.
3. **Độ trễ sát ngưỡng (`166.6 s` / `180 s`, đo tuần tự 30 job — không thay thế gate load test tải đồng thời của `ERA-72`) và giới hạn `MAX_EVIDENCE=10`:** Bước `retrieve` chiếm phần lớn thời gian xử lý (giả thuyết kỹ thuật về chi phí khởi tạo/kiểm tra cache model khi RQ fork tiến trình con chưa kèm log benchmark riêng trong `ERA-67`, sẽ đo kiểm cụ thể ở `ERA-90`), cộng với trần `10` evidence khiến câu hỏi đa tài liệu dễ thiếu ý.
4. **Hướng triển khai tiếp theo (`ERA-90`):** Tách nhánh riêng để bổ sung từ khóa tiếng Anh song song trong `plan`, cho phép tổng hợp bán phần có ghi rõ khía cạnh thiếu trong `write`, nâng `RESEARCH_MAX_EVIDENCE` (`10 → 15`), ưu tiên load model `local_files_only=True`, và đo lại đầy đủ Trước → Sau trên cùng tập 30 câu.

## 6. Cách tái lập

```bash
# Chạy trong enterprise-research-agent/; artifacts raw lưu ở eval/results/ (gitignored)
python -m eval.run_eval --dataset eval/datasets/v1/questions.jsonl --mode live --skip-judge \
  --collection-id <COLLECTION_ID> --out eval/results/v1-official --model-version gemini-3.5-flash-lite --prompt-version v1
python -m eval.export --out eval/results/v1-official
python -m eval.run_eval --judge-only --resume --out eval/results/v1-official-judge36 --max-judges 15 --judge-model gemini-3.6-flash
```
