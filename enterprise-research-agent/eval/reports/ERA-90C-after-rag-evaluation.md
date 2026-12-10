# Đánh giá chất lượng & kiểm định trích dẫn sau tối ưu RAG (ERA-90C)

Báo cáo ghi nhận kết quả đo kiểm sau tối ưu (**ERA-90A / ERA-90B**: Prompt `v2`, `RESEARCH_MAX_EVIDENCE=15`, load cache cục bộ ưu tiên, và Cross-Encoder `BAAI/bge-reranker-v2-m3` theo ADR-0011 tại PR `#223`) trên cùng tập 30 câu hỏi tiếng Việt `v1` và 80 tài liệu NIST PDF (`25,490` chunks gốc đã index; tổng DB `25,496` chunks lúc chạy), đối chiếu trực tiếp với Baseline ERA-67 (PR `#220`).

## 1. Cấu hình & phạm vi đo

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 2026-12-10 |
| Nhánh & commit liên quan | `ERA-90A` (`937dc5d`), `ERA-90B` (`2c07d50`), bản đo từ `98b8c1e` + `reranker.py` |
| Bộ dữ liệu & corpus | `eval/datasets/v1/questions.jsonl` (30 câu, SHA-256 `c02cf6cd...2936e`), 80 NIST PDF (`25,490` chunks gốc; tổng DB `25,496` lúc chạy) |
| Pipeline sinh báo cáo | `gemini-3.5-flash-lite`, `prompt_version=v2`, `RESEARCH_MAX_EVIDENCE=15` |
| Retrieval & Reranker | `intfloat/multilingual-e5-small` + BM25 + RRF → `BAAI/bge-reranker-v2-m3` (CUDA RTX 4050 FP16), `TOP_K=5` |
| LLM-as-a-Judge | `gemini-3.6-flash`, `judge_prompt=v1` (giữ cùng model đã kiểm chuẩn mù `16` báo cáo / `12/12` trả lời đạt `43/44 = 97.73%, κ = 0.950` ở `ERA-67` PR `#220` theo `ADR-0003` Mục 4 & 6) |
| Kiểm định trích dẫn | `R3-HoangNhan`, `SEED=20261210`, `54/286` citations (`2` mẫu/câu trên `27` câu trả lời) |

## 2. Tổng hợp so sánh Before (ERA-67) → After (ERA-90)

| Chỉ tiêu | Baseline (`ERA-67`) | After (không Reranker) | After (+ `bge-reranker-v2-m3`) | Đánh giá |
| --- | ---: | ---: | ---: | --- |
| **Số câu trả lời được** | `12/30` (`40.0%`) | `20/30` (`66.7%`) | **`27/30` (`90.0%`)** | Tăng **+15 câu (`+125%`)** |
| **NFR-01** Strict 1-chunk (`≥ 90%`) | `42/52` (`80.77%`) | — | **`45/54` (`83.33%`)** | Tăng `+2.56 pp`; single-marker **`45/48 (93.75%)`** |
| **NFR-01** Joint Support — 0% bịa (`≥ 90%`) | `48/52` (`92.31%`) | — | **`49/54` (`90.74%`)** | **Đạt `≥ 90%`** khi ghép cụm hợp lệ, vẫn chấm `no` `5/54` ca lỗi thật/tự điền |
| **NFR-02** Key-point Coverage (`≥ 70%`) | `15.56%` | — *(tối ưu trung gian)* | **`44.89%`** | Tăng **`+29.33 pp` (`2.89×`)**; TB trên 27 câu trả lời: **`49.88%`** |
| **NFR-03** Latency `p95` (`server_e2e ≤ 180 s`) | `166.6 s` | `85.7 s` (`-48.6%`) | **`129.0 s`** (`-22.6%`) | **Đạt `≤ 180 s`** (eval tuần tự 30 job đơn luồng — không thay thế gate load test tải đồng thời `ERA-72`; `0` job lỗi, `0` unverified excerpt) |

## 3. Kiểm định trích dẫn & chống bịa NFR-01 (54 mẫu, SEED=20261210)

Để so sánh công bằng với Baseline và đáp ứng yêu cầu kiểm tra chống bịa khi đánh giá cụm `[a], [b]`, [era90c-nfr01-citation-audit.csv](era90c-nfr01-citation-audit.csv) ghi nhận song song cả hai thước đo cho cả Before và After:

- **Cách 1 — Strict 1-chunk (`45/54 = 83.33%`, Baseline `80.77%`):** Yêu cầu từng chunk đơn lẻ phải chứng minh trọn câu ghép. Tỉ lệ mẫu `single-marker` đạt **`45/48 (93.75%)`**; số lượng mẫu rơi vào cụm `multi-marker` giảm mạnh từ `20/52 (38.5%)` xuống **`6/54 (11.1%)`** (chiếm `6/9` ca `no` theo Cách 1).
- **Cách 2 — Joint Support không bịa (`49/54 = 90.74%`, Baseline `92.31%`):** Kiểm tra toàn bộ các chunk anh em trong cùng cụm `[a], [b], [c]`:
  - **`4/6` cụm `multi-marker` (`#2 q01 [3]`, `#19 q10 [4]`, `#20 q10 [8]`, `#46 q26 [9]`) là hợp nhất chuẩn, 0% bịa.**
  - **`5/54` mẫu vẫn chấm không đạt (`no`):** **`3` ca điền nốt từ trí nhớ ngoài** khi chunk 1,000 ký tự bị cắt cụt (`#8 q04 [9]` thiếu *verification information*, `#26 q14 [9]` thiếu *PDP/PE*, `#30 q16 [12]` thiếu bước *Authorize*) và **`2` ca nói quá khi dính trang mục lục** (`#13`, `#14` ở `q07` dẫn trang mục lục `[9]` p.10 cho ví dụ *Host OS*).
- **Lỗi chuyển ngữ Việt–Anh:** `0/54` (`0%`).

## 4. Phân tích NFR-02 Coverage (15.56% → 44.89%)

- **Phân bố `30/30` câu (`ERA-90` + Reranker):** `14` câu tăng điểm, `3` câu giảm nhẹ (`q11, q21, q26`), `13` câu giữ nguyên. Trong đó **6 câu đạt `100%`** (`q06, q07, q08, q12, q14, q15`), `1` câu `80%` (`q16`), `4` câu `75%` (`q05, q18, q20, q23`). Toàn bộ phân rã từng câu lưu tại [era90c-after-summary.json](era90c-after-summary.json).
- **3 câu từ chối chuẩn (`abstained`, 0%):** `q13` (so sánh SP 800-190 vs SP 800-204), `q25` (tích hợp SP 800-86 vs SP 800-61r3) là câu suy diễn cầu nối chéo 2 tài liệu; `q17` là *needle-in-a-haystack* trong PDF `1,122` chunks (`SP 800-161r1`).
- **7 câu có báo cáo nhưng `0%` (`q19, q22, q24, q26, q28–q30`):** Soi từng báo cáo và nhận xét của Judge cho thấy nút thắt chính là **`chunk_size = 1000` ký tự**: truy hồi kéo trúng đoạn giới thiệu/liệt kê (ví dụ `q22` p.9 & p.11, `q19` p.52) nhưng lọt **chunk giải thích chi tiết liền sau (`ordinal + 1`)**, khiến LLM nhẹ (`flash-lite`) thiếu dữ kiện chi tiết cho thang chấm nhị phân từng `key_point`.

## 5. Lộ trình cải thiện tiếp theo

1. **Ưu tiên — Neighbor Chunk Expansion (`ordinal + 1`):** Truy vấn bổ sung chunk liền sau cho mỗi top-1 hit thành evidence độc lập (1 câu SQL `< 15 ms`, không đổi DB/`ADR-0004`) để vá trực tiếp lỗi cắt cụt danh sách/định nghĩa (`q19, q22, q26, q28–q30` và 3 ca `#8, #26, #30`).
2. **Cải tiến Chunking và Embedding:** Nâng `CHUNK_SIZE` (`1000 → 1800`) + Embedding `BAAI/bge-m3` (`1024` chiều) + pgvector HNSW, và cache BM25 index theo `collection_id` để hạ thêm độ trễ `p95`.

## 6. Cách tái lập

```bash
python -m eval.run_eval --mode live --skip-judge --collection-id <COLLECTION_ID> --out eval/results/v1-after-add-reranker --model-version gemini-3.5-flash-lite --prompt-version v2
python -m eval.run_eval --judge-only --resume --out eval/results/v1-after-add-reranker --max-judges 20 --judge-timeout 120 --judge-model gemini-3.6-flash
python -m eval.export --out eval/results/v1-after-add-reranker
```
