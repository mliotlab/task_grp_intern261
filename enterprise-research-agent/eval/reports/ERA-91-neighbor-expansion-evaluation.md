# Đánh giá 30 câu sau Neighbor Chunk Expansion (ERA-91B)

Báo cáo ghi nhận kết quả đánh giá đủ 30 câu hỏi tiếng Việt `v1` sau khi bổ sung **Neighbor Chunk Expansion (`ordinal + 1`, `ERA-91A`)** trên **cấu hình CUDA có reranker** (`docker-compose.cuda.yml`, RTX 4050 FP16, `RERANKER_ENABLED=true`, `RESEARCH_NEIGHBOR_AFTER=1`, `RESEARCH_MAX_NEIGHBOR_CHUNKS=6`). Lưu ý: cấu hình Compose mặc định (CPU) và `Settings` tắt reranker theo `ADR-0011` (`#223`), chưa đo coverage riêng trên CPU.

## 1. Cấu hình & phạm vi đo

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 2026-12-11 |
| Commit code đã đo & nhánh liên quan | Logic đo khớp `d0ff37b` trên `feat/ERA-91a-neighbor-chunk-expansion` (HEAD `1323e12` chỉ đồng bộ `#224`, bỏ `getattr` và cập nhật `DESIGN.md`, giữ nguyên hành vi runtime khi `RERANKER_ENABLED=true`) |
| Bộ dữ liệu & corpus | `eval/datasets/v1/questions.jsonl` (30 câu, SHA-256 `c02cf6cd...2936e`), 80 NIST PDF trong collection eval (`25,490` chunks; danh sách đầy đủ tại `eval/datasets/v1/corpus_manifest.csv` bổ sung ở PR `#220`) |
| Pipeline & Retrieval | `gemini-3.5-flash-lite` (`temperature=0`), `prompt_version=v2`, `e5-small` + BM25 + RRF → `BAAI/bge-reranker-v2-m3` (CUDA FP16), `RESEARCH_MAX_EVIDENCE=15`, `RESEARCH_NEIGHBOR_AFTER=1`, `RESEARCH_MAX_NEIGHBOR_CHUNKS=6` |
| LLM-as-a-Judge | `gemini-3.6-flash`, `judge_prompt=v1` (cùng model đã kiểm chuẩn mù `16` báo cáo / `12/12` trả lời đạt `43/44 = 97.73%, κ = 0.950` ở `ERA-67` `#220`) |

## 2. So sánh Baseline (`ERA-67`) → `ERA-90` → `ERA-91` (cấu hình CUDA có reranker)

| Chỉ tiêu | Baseline (`ERA-67`, `#220`) | `ERA-90` (`#224`/`#225`) | **`ERA-91` (+ Neighbor `ordinal+1`)** | Đánh giá |
| --- | ---: | ---: | ---: | --- |
| **Job thành công / Lỗi** | `30/30` / `0` | `30/30` / `0` | **`30/30` / `0`** | `0` job lỗi, `0` `unverified_excerpt` |
| **Số câu trả lời được** | `12/30` (`40.0%`) | `27/30` (`90.0%`) | **`25/30` (`83.3%`)** | `5` câu từ chối chuẩn (`q11, q13, q17, q25, q30`) |
| **NFR-02 Key-point Coverage (`≥ 70%`)** | `15.56%` | `44.89%` | **`49.50%`** | **Không đạt `≥ 70%`** (`+4.61 pp` vs `ERA-90`, `3.18×` Baseline; TB `25` câu trả lời: **`59.40%`**, `8` câu đạt `100%`) |
| **NFR-03 Latency `p95` (`server_e2e ≤ 180 s`)** | `166.6 s` | `129.0 s` | **`113.0 s`** | **Đạt `≤ 180 s`** trên CUDA (eval tuần tự 30 job đơn luồng — không thay thế gate load test tải đồng thời `ERA-72`) |
| **NFR-01 Citation Accuracy (`≥ 90%`, Cách 1)** | `42/52` (`80.77%`) | `45/54` (`83.33%`) | **`41/50` (`82.00%`)** | **Không đạt `≥ 90%`** (lấy mẫu ngẫu nhiên đơn `50/297`, `SEED=20261213`; đơn nguồn **`32/33 = 96.97%`**, đa nguồn `9/17 = 52.94%`, `0` lỗi Việt–Anh) |

## 3. Phân tích thay đổi từng câu & nguyên nhân NFR-02 vẫn dưới 70%

Toàn bộ điểm từng câu `q01–q30` lưu tại [era91-neighbor-summary.json](era91-neighbor-summary.json):

- **9 câu tăng điểm:** `q02` (`33.3% → 66.7%`), `q03` (`50% → 100%`), `q18` (`75% → 100%`), `q19` (`0% → 25%`), `q21` (`25% → 75%`), `q22` (`0% → 20%`), `q23` (`75% → 100%`), `q24` (`0% → 25%`), `q28` (`0% → 25%`). Đặc biệt **mở khóa 4 câu từng `0%`** do bị cắt cụt danh sách/định nghĩa ở `CHUNK_SIZE=1000` và nâng số câu đạt `100%` từ `6` lên **`8` câu** (`q03, q06, q07, q08, q12, q15, q18, q23`).
- **3 câu giảm điểm (`q11, q14, q16`):** `q11` (`50% → 0%`) chuyển sang từ chối bảo thủ do dao động bước `plan` của `flash-lite` và ngữ cảnh mở rộng dài hơn; `q14` (`100% → 50%`) và `q16` (`80% → 40%`) giảm một phần ý chi tiết. **18 câu giữ nguyên** (trong đó `q30` từng trả lời lệch ý đạt `0%` nay chuyển sang từ chối chuẩn `0%`).
- **Kiểm định trích dẫn NFR-01 (`50/297`, `SEED=20261213`, chi tiết tại [era91-nfr01-citation-audit.csv](era91-nfr01-citation-audit.csv)):** Đạt **`41/50 (82.00%)`** theo tiêu chí chính thức `DESIGN.md` Mục 8 (Cách 1, **Không đạt `≥ 90%`**). Nhóm `single-marker` đạt **`32/33 (96.97%)`** (duy nhất 1 ca bị cắt cụt `#5 q01 [12]`; đáng chú ý ca `q04 PS.1.3` từng bị cắt cụt ở `ERA-90C` nay được neighbor chunk phủ đủ). `8/9` ca `no` còn lại đều rơi vào cụm `multi-marker` (`9/17 = 52.94%`). Lỗi chuyển ngữ Việt–Anh: `0/50`.
- **Nguyên nhân NFR-02 vẫn Không đạt (`49.50% < 70%`) và hướng xử lý sau `v1.0.0`:**
  1. **Truy xuất mù trên 80 PDF (`25,490` chunks) chưa lọc theo tên tài liệu:** Các câu tổng hợp 2–3 chuẩn NIST (`q13, q25, q26, q29, q30`) bị nhiễu bởi hàng chục PDF NIST khác nhắc chéo cùng mã chuẩn → *Việc tiếp theo:* thêm metadata/document routing lọc hoặc tăng trọng số theo tên chuẩn nêu trong câu hỏi.
  2. **Giới hạn biểu diễn của `e5-small` (384d, 512 tokens) và `CHUNK_SIZE=1000`:** Neighbor expansion chỉ vá được chunk đã tìm trúng đoạn cha nhưng bị cắt đuôi, không cứu được ca hụt đoạn cha (`q17` trong PDF `1,122` chunks) → *Việc tiếp theo:* đánh giá nâng embedding dài hơn (`gte-multilingual-base` hoặc `Qwen3-Embedding-0.6B`) kèm tăng `CHUNK_SIZE`.
  3. **Pipeline 1 vòng retrieve duy nhất:** Không tự bổ sung truy vấn khi thiếu từ khóa chuyên sâu (như *media sanitization* ở `q30`) → *Việc tiếp theo:* bổ sung multi-hop / iterative retrieval sau `v1.0.0`.

## 4. Cách tái lập

```bash
python -m eval.run_eval --mode live --skip-judge --max-jobs 30 --collection-id <COLLECTION_ID> --out eval/results/v1-after-improve-chunking --model-version gemini-3.5-flash-lite --prompt-version v2
python -m eval.run_eval --judge-only --resume --out eval/results/v1-after-improve-chunking --max-judges 15 --judge-timeout 120 --judge-model gemini-3.6-flash
```
