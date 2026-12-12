# Đánh giá chất lượng & kiểm định trích dẫn sau tối ưu RAG (ERA-90C)

Báo cáo ghi nhận kết quả đo kiểm sau tối ưu (**ERA-90A / ERA-90B**: Prompt `v2`, `RESEARCH_MAX_EVIDENCE=15`, load cache cục bộ ưu tiên, và Cross-Encoder `BAAI/bge-reranker-v2-m3` theo ADR-0011 tại PR `#223`) trên **cấu hình CUDA có reranker** (`docker-compose.cuda.yml`, `RERANKER_ENABLED=true`; lưu ý Compose mặc định CPU và `Settings` tắt reranker theo ADR-0011). Phép đo chạy trên cùng tập 30 câu hỏi tiếng Việt `v1` và corpus 80 tài liệu NIST PDF (`25,490` chunks trong collection eval — danh sách đủ 80 file, URL nguồn, license và `sha256` tại `eval/datasets/v1/corpus_manifest.csv`), đối chiếu trực tiếp với Baseline ERA-67 (PR `#220`).

## 1. Cấu hình & phạm vi đo

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 2026-12-10 |
| Commit code đã đo & PR liên quan | Logic đo khớp `89e2359` trên `ERA-90B` (PR `#224`, cập nhật review tới `cf66c1c` giữ nguyên hành vi khi `RERANKER_ENABLED=true`); `ERA-90A` (PR `#223`) |
| Bộ dữ liệu & corpus | `eval/datasets/v1/questions.jsonl` (30 câu, SHA-256 `c02cf6cd...2936e`), 80 NIST PDF trong collection eval (`25,490` chunks; xem `eval/datasets/v1/corpus_manifest.csv` ở PR `#220`). Tổng DB lúc chạy là `25,496` chunks do có `6` chunks thuộc collection thử nghiệm riêng ngoài collection eval (không tham gia truy xuất vì retrieval lọc theo `collection_id` và `owner_id`) |
| Pipeline sinh báo cáo | `gemini-3.5-flash-lite`, `prompt_version=v2`, `RESEARCH_MAX_EVIDENCE=15` |
| Retrieval & Reranker | `intfloat/multilingual-e5-small` + BM25 + RRF → `BAAI/bge-reranker-v2-m3` (**cấu hình CUDA RTX 4050 FP16**, `RERANKER_ENABLED=true`, `TOP_K=5`; Compose mặc định CPU tắt reranker theo ADR-0011) |
| LLM-as-a-Judge | `gemini-3.6-flash`, `judge_prompt=v1` (giữ cùng model đã kiểm chuẩn mù `16` báo cáo / `12/12` trả lời đạt `43/44 = 97.73%, κ = 0.950` ở `ERA-67` PR `#220` theo `ADR-0003` Mục 4 & 6) |
| Kiểm định trích dẫn | `R3-HoangNhan`, `SEED=20261210`, `54/286` citations (lấy mẫu **phân tầng** `2` mẫu/câu trên `27` câu trả lời; khác với lấy mẫu ngẫu nhiên đơn `52/100` ở Baseline `ERA-67`) |

## 2. Tổng hợp so sánh Before (ERA-67) → After (ERA-90, cấu hình CUDA có reranker)

| Chỉ tiêu | Baseline (`ERA-67`) | After (CPU / không Reranker) | After (CUDA + `bge-reranker-v2-m3`) | Đánh giá |
| --- | ---: | ---: | ---: | --- |
| **Số câu trả lời được** | `12/30` (`40.0%`) | `20/30` (`66.7%`) | **`27/30` (`90.0%`)** | Tăng **+15 câu (`+125%`)** |
| **NFR-01** (`≥ 90%`, Cách 1 – Strict 1-chunk theo `DESIGN.md` Mục 8) | `42/52` (`80.77%`) | — | **`45/54` (`83.33%`)** | **Chưa đạt `≥ 90%`** (`+2.56 pp`; nhóm đơn nguồn `45/48 = 93.75%`; lưu ý khác phương pháp lấy mẫu) |
| *Chỉ số phụ — Joint Support (không thay NFR-01)* | `48/52` (`92.31%`) | — | `49/54` (`90.74%`) | Số phụ chẩn đoán chống bịa (`0%` bịa ở `4/6` cụm đa nguồn, còn `5/54` lỗi thật/tự điền; **không dùng để kết luận Đạt NFR-01**) |
| **NFR-02** Key-point Coverage (`≥ 70%`) | `15.56%` | — *(tối ưu trung gian)* | **`44.89%`** | **Chưa đạt `≥ 70%`**, nhưng tăng **`+29.33 pp` (`2.89×`)**; TB trên 27 câu trả lời: **`49.88%`** |
| **NFR-03** Latency `p95` (`server_e2e ≤ 180 s`) | `166.6 s` | `85.7 s` (`-48.6%`) | **`129.0 s`** (`-22.6%`) | **Đạt `≤ 180 s`** trên cấu hình CUDA (eval tuần tự 30 job đơn luồng — không thay thế gate load test tải đồng thời `ERA-72`; `0` job lỗi, `0` unverified excerpt) |

## 3. Kiểm định trích dẫn & chống bịa NFR-01 (54 mẫu phân tầng, SEED=20261210)

Theo định nghĩa tại `DESIGN.md` Mục 8, NFR-01 lấy mẫu theo từng lần xuất hiện marker và yêu cầu từng trích dẫn phải trực tiếp hỗ trợ nhận định đi kèm (**Cách 1**). [era90c-nfr01-citation-audit.csv](era90c-nfr01-citation-audit.csv) ghi nhận **Cách 1 là kết luận chính thức của NFR-01** và bổ sung **Cách 2 làm số phụ chẩn đoán chống bịa**:

- **Cách 1 — Tiêu chí chính thức NFR-01 (`45/54 = 83.33%` — Chưa đạt `≥ 90%`):** Yêu cầu từng chunk đơn lẻ phải chứng minh trọn câu ghép. Tỉ lệ mẫu `single-marker` đạt **`45/48 (93.75%)`**; số mẫu rơi vào cụm `multi-marker` giảm từ `20/52 (38.5%)` xuống **`6/54 (11.1%)`** (chiếm `6/9` ca `no` theo Cách 1). Lưu ý khi đối chiếu với Baseline (`42/52 = 80.77%`): lần này dùng lấy mẫu **phân tầng 2 mẫu/câu trên 27 câu trả lời**, còn Baseline lấy **ngẫu nhiên đơn 52/100**.
- **Cách 2 — Số phụ chẩn đoán Joint Support (`49/54 = 90.74%`, tham khảo — không thay kết luận NFR-01):** Kiểm tra toàn bộ các chunk anh em trong cùng cụm `[a], [b], [c]` để phân biệt lỗi định dạng gộp nguồn với lỗi bịa nội dung:
  - **`4/6` cụm `multi-marker` (`#2 q01 [3]`, `#19 q10 [4]`, `#20 q10 [8]`, `#46 q26 [9]`) được hỗ trợ đầy đủ khi ghép cụm, không bịa ngoài tài liệu.**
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
