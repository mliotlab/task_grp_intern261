# ADR-0011: Bổ sung Cross-Encoder Reranker cho Research Retrieval Pipeline

**Status:** Accepted (12/12/2026) · **Date:** 10/12/2026 · **Owner:** R3 – AI & Evaluation · **Deciders:** Nhóm SE-AI-02 và mentor
**Partially supersedes:** [ADR-0007](0007-base-rag.md) (tầng xếp hạng ứng viên sau Hybrid RRF)
**Related Documents:** Requirement Specification v1.0, DESIGN.md, ADR-0001, ADR-0003, ADR-0004, ADR-0007, ADR-0009, ADR-0010

## Context

Đánh giá Baseline (`ERA-67`, kiến trúc 1-stage Hybrid RRF theo [ADR-0007](0007-base-rag.md)) trên 30 câu hỏi tiếng Việt `v1` và 80 tài liệu chuẩn NIST (`25,490` chunks) cho kết quả:

- **NFR-02 Key-point Coverage:** `15.56%` (`18/30` câu bị từ chối chuẩn `0%`).
- **NFR-01 Citation Accuracy:** `80.77%` (`42/52`).
- **NFR-03 Research Latency p95:** `166.6 s` (`≤ 180 s`).

Phân tích lỗi cho thấy điểm nghẽn chính nằm ở bước truy hồi chéo ngôn ngữ Việt → Anh: Dense Search (`intfloat/multilingual-e5-small`, 384 chiều) + BM25 + RRF thường đưa trang bìa, mục lục, copyright và tài liệu tham khảo vào Top-5 do trùng nhiều mã tài liệu/từ khóa, đẩy các đoạn nội dung chi tiết ra ngoài Top-5.

Các ràng buộc cần giữ:
- Không đổi embedding model hay kích thước `vector(384)` của [ADR-0004](0004-embedding-model.md) (tránh migration DB và re-ingest ~50 phút cho 80 PDF).
- Tuân thủ **NFR-03** (`p95 ≤ 180 s`) trên GPU local (RTX 4050 6 GB).
- Giữ luồng CI/CD (`era-backend-ci.yml`) và môi trường máy chỉ có CPU chạy an toàn, không tải model ~2.2 GB hay gây timeout/OOM.

## Options considered

### Option A – Giữ nguyên 1-stage Hybrid RRF (không Reranker)

- **Ưu điểm:** Tốc độ nhanh (`p95 = 85.7 s` khi kết hợp prompt `v2` và `MAX_EVIDENCE=15`), chạy nhẹ trên cả CPU và CI.
- **Hạn chế:** Tỉ lệ trả lời mới đạt `20/30` (`66.7%`), nhiều câu truy vấn khó vẫn bị trang bìa/mục lục chiếm Top-5 (như `q02`, `q07`, `q16`, `q24`, `q27`, `q30`).

### Option B – Cross-Encoder nhẹ `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (470 MB, 512 tokens)

- **Ưu điểm:** Kích thước nhỏ, thời gian inference nhanh.
- **Hạn chế:** Thử nghiệm thực tế trên câu `q02` cho khả năng đối chiếu ngữ nghĩa Việt → Anh kém, thậm chí xếp hạng trang bìa (`p.1`) và mục References (`p.31`) cao hơn điểm RRF gốc.

### Option C – Cross-Encoder đa ngôn ngữ `BAAI/bge-reranker-v2-m3` (568M XLM-RoBERTa-large, CUDA FP16) [Chọn]

- **Ưu điểm:** Chấm điểm cặp `(query, chunk_text)` sâu theo ngữ nghĩa đa ngôn ngữ (Việt → Anh), đẩy trang bìa/mục lục xuống cuối; giữ nguyên schema `vector(384)` và dữ liệu đã ingest của ADR-0004; cứu hàng loạt câu khó (`q02, q07, q11, q16, q22, q24, q27, q30`); giữ `p95 = 129.0 s ≤ 180 s` trên RTX 4050.
- **Hạn chế:** Kích thước trọng số ~2.2 GB (`hf_cache`) và tiêu thụ ~1.2 GB VRAM (FP16); chậm trên CPU thuần (~3–5 phút/câu).

### Option D – Thay thế Embedding Model (`BAAI/bge-m3` hoặc `multilingual-e5-large`)

- **Ưu điểm:** Nâng chất lượng dense retrieval ngay từ tầng vector.
- **Hạn chế:** Phá vỡ `vector(384)` của ADR-0004, buộc thay đổi DB schema, re-ingest toàn bộ 80 PDF và tăng nguy cơ OOM trên runner CPU của CI. Ghi nhận cho hướng phát triển sau này.

## Decision

Nâng cấp tầng truy xuất của Research Pipeline (`backend/workers/research/hybrid_retrieval.py`, `backend/workers/research/reranker.py`) từ 1-stage lên **2-stage retrieval**:

1. **Stage 1 (Candidate Retrieval — giữ nguyên ADR-0004 & ADR-0007):** Dense Search (`e5-small`, `top 20`) + BM25 (`top 20`) → RRF (`rrf_k=60`) tạo tối đa ~40 ứng viên.
2. **Stage 2 (Cross-Encoder Reranking — mới):** Dùng `BAAI/bge-reranker-v2-m3` chấm lại toàn bộ `fused_results` theo từng cặp `(sub_question, chunk_text)`, giữ `top_k=5` đoạn có điểm cao nhất trước khi gộp Global Evidence (`RESEARCH_MAX_EVIDENCE=15`).
3. **Cấu hình & an toàn hạ tầng:**
   - **Mặc định tắt trong `Settings` (`reranker_enabled: bool = False` tại `backend/app/core/config.py`)** và Compose CPU mặc định (`docker-compose.yml`), bảo đảm tiêu chí khởi động hệ thống theo README trong 15 phút trên máy không có GPU (không tải ~2.2 GB model và không làm chậm mỗi câu lên 3–5 phút) và giữ CI/CD (`era-backend-ci.yml`) chạy nhẹ.
   - **Chỉ bật mặc định trên stack GPU (`docker-compose.cuda.yml`)** qua `RERANKER_ENABLED: ${RERANKER_ENABLED:-true}` (hoặc bật tường minh qua `.env`). Khi bật, worker ưu tiên đọc từ cache cục bộ (`local_files_only=True`) trước khi tải từ HuggingFace Hub và tự động chuyển `model.half()` (FP16) trên `cuda`.

## Consequences

Mọi số đo trong bảng dưới đây được đo trên **cấu hình CUDA (RTX 4050, FP16)**, cùng tập 30 câu `v1` và cùng Judge `gemini-3.6-flash` (`eval/results/v1-after-add-reranker`). Compose mặc định (CPU) chạy Prompt `v2` + `RESEARCH_MAX_EVIDENCE=15` **không bật reranker** (`reranker_enabled = False`).

| Phiên bản pipeline (`ERA-67` → `ERA-90`, đo trên CUDA RTX 4050 FP16) | Câu trả lời được | NFR-02 Coverage (30q) | NFR-03 Latency `p95` | Tỉ lệ trích dẫn dạng đơn `[n]` |
| --- | ---: | ---: | ---: | ---: |
| Baseline (`ERA-67`, Prompt `v1`, RRF only) | `12/30` (`40.0%`) | `15.56%` | `166.6 s` | `61.5%` (`32/52`) |
| `ERA-90` (Prompt `v2`, `MAX_EVIDENCE=15`, `RERANKER_ENABLED=false`) | `20/30` (`66.7%`) | — *(tối ưu trung gian)* | `85.7 s` (`-48.6%`) | `78.4%` |
| **`ERA-90` (Prompt `v2`, `MAX_EVIDENCE=15`, `BAAI/bge-reranker-v2-m3`)** | **`27/30` (`90.0%`)** | **`44.89%` (`+29.33 pp`, `2.89×`)** | **`129.0 s` (`-22.6%`, PASS)** | **`82.9%` (`237/286`)** |

*Ghi chú:* Cột **Tỉ lệ trích dẫn dạng đơn `[n]`** phản ánh tỉ lệ xuất hiện trích dẫn đơn lẻ trong tổng số trích dẫn của báo cáo (ví dụ `32/52 = 61.5%` ở mẫu Baseline), **không phải** độ chính xác trích dẫn NFR-01 (`96.88%` trên nhóm đơn nguồn tại `EVAL_REPORT.md`).

**Lợi ích**
- Nâng tỉ lệ trả lời được từ `40.0%` lên `90.0%` và tăng NFR-02 Coverage gấp `2.89×` mà vẫn giữ `p95` dưới ngưỡng `180 s` (`129.0 s`).
- Giữ nguyên DB schema `vector(384)`, không phải re-ingest corpus.

**Đánh đổi & Hướng tiếp theo**
- Khi bật Reranker trên stack CUDA (`docker-compose.cuda.yml` đặt `RERANKER_ENABLED=true`), worker cần tải ~2.2 GB model lần đầu vào `hf_cache` và khuyến nghị GPU CUDA (≥ 2 GB VRAM trống).
- Môi trường mặc định (`Settings`, Compose CPU, CI) giữ `reranker_enabled = False`, chỉ chạy Prompt `v2` + `RESEARCH_MAX_EVIDENCE=15`.
- Với các câu tổng hợp sâu nhiều tài liệu (`q19, q22, q24, q26, q28–q30`), chunk dài 1,000 ký tự đôi khi kéo trúng đoạn giới thiệu danh sách mà thiếu chunk giải thích liền sau (`ordinal + 1`). Hướng mở rộng tiếp theo là bổ sung **Adjacent/Neighbor Chunk Expansion** sau Stage 2.
