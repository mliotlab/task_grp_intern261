# Prompt Card – Enterprise Research Agent (ERA)

**Status:** In Review — Prompt `v2` (đang review tại PR `#224`, kèm `ADR-0011` tại `#223` và báo cáo `#225`) · **Date:** 10/12/2026 · **Owner:** Nguyễn Hoàng Nhân
**Related Documents:** [DESIGN.md](DESIGN.md), [ADR-0003](adr/0003-llm-provider.md), [ADR-0004](adr/0004-embedding-model.md), [ADR-0007](adr/0007-base-rag.md), [ADR-0010](adr/0010-agent-design.md), ADR-0011 (`#223`) · **Related PRs:** `#220` (`ERA-67`), `#223` (`ERA-90A`), `#224` (`ERA-90B`), `#225` (`ERA-90C`)

---

## 1. Active prompt versions

Pipeline nghiên cứu chạy cố định 5 bước (`plan → retrieve → extract → write → verify_citations` theo ADR-0010), trong đó 3 bước gọi LLM sinh nội dung và 1 prompt phục vụ đánh giá tự động:

| Bước / Vai trò | Biến & File | Phiên bản | Hợp đồng I/O & Ràng buộc | Thay đổi ở PR |
| --- | --- | --- | --- | --- |
| **Plan** | `PLAN_SYSTEM_INSTRUCTION`<br>`backend/workers/llm/prompts.py` | `v2` | Input: JSON `{"question"}`.<br>Output: `PlanOutput` (`sub_questions`: 3–5 câu độc lập, `≤ 500` ký tự/câu, chuẩn hóa NFC, khử trùng lặp, `extra="forbid"`). | `#145` → `#224` |
| **Extract** | `EXTRACT_SYSTEM_INSTRUCTION`<br>`backend/workers/llm/prompts.py` | `v1` | Input: JSON `{"question", "sub_questions", "evidence"}`.<br>Output: `ExtractOutput` (`findings`: tối đa 12 cặp `{claim ≤ 600 ký tự, source_index ≥ 1}`, khử trùng lặp theo `(claim, source_index)`). | `#153` |
| **Write** | `SYSTEM_INSTRUCTION` + `build_prompt()`<br>`backend/workers/llm/prompts.py` | `v2` | Input: JSON `{"question", "evidence", "findings?"}` (`evidence`: `{marker, filename, page, section, text}`; `findings`: `{marker, claim}`).<br>Output: Markdown tiếng Việt 3 mục (`## Tóm tắt`, `## Các phát hiện`, `## Kết luận`) kèm `[n]` hoặc đúng chuỗi `NO_EVIDENCE`. | `#82`, `#153` → `#224` |
| **Eval Judge** | `JUDGE_SYSTEM_INSTRUCTION`<br>`eval/prompts.py` | `v1` | Input: JSON `{"question", "key_points", "report_markdown"}`.<br>Output: `JudgeOutput` chấm từng `key_point_index` kèm trích dẫn nguyên văn `report_excerpt` (`SHA-256: 938f6534...bc40b`). | `#169` |

**Quy tắc thiết kế & cơ chế fallback ở từng bước:**
- **Plan (`v2`):** Tách câu hỏi đa tài liệu theo từng tài liệu hoặc tiêu chí, đồng thời bổ sung cụm từ khóa tiếng Anh tương đương trong ngoặc khi gặp chuẩn/thuật ngữ kỹ thuật tiếng Anh để hỗ trợ truy hồi chéo ngôn ngữ Việt → Anh; với câu hỏi hẹp vẫn phân tách đủ 3–5 khía cạnh trực tiếp giúp trả lời. Nếu `PlanOutput` sai schema hoặc số câu ngoài `[3, 5]` (`plan_invalid_count`), worker loại bỏ toàn bộ plan lỗi và fallback về `[question.strip()]`.
- **Extract (`v1`):** Chỉ rút các phát hiện được `evidence` chứng minh trực tiếp và gắn đúng `source_index` 1-based. Nếu vi phạm schema (`LLMOutputValidationError`), fallback về `findings = []` để bước `write` tổng hợp trực tiếp từ `evidence` gốc.
- **Write (`v2`):** Khi `evidence` đáp ứng toàn bộ hoặc một phần cốt lõi câu hỏi, tổng hợp đầy đủ các ý có nguồn kèm trích dẫn đơn `[n]` đặt ngay sau vế được nguồn `[n]` chứng minh và ghi ngắn gọn khía cạnh còn thiếu; chỉ trả `NO_EVIDENCE` khi hoàn toàn không có thông tin lõi (hoặc chỉ truy xuất được tựa đề, bìa, mục lục, lời giới thiệu chung). Sau `write`, `verify_citations` phân tích cây Markdown kiểm tra đủ 3 tiêu đề và tính hợp lệ của mọi marker.

---

## 2. Model and parameters

| Tham số | Giá trị thực tế | Ghi chú kỹ thuật |
| --- | --- | --- |
| **Provider / model** | `LLM_PROVIDER=gemini` · `gemini-3.5-flash-lite` | CI và unit/integration tests sử dụng `LLM_PROVIDER=mock` (ADR-0003). |
| **Temperature / Sampling** | `temperature=0` *(đặt tường minh tại `backend/workers/llm/gemini.py`)* | Code truyền `temperature=0`, nhưng `gemini-3.5-flash-lite` có thể bỏ qua hoặc không đảm bảo tất định tuyệt đối, nên vẫn có dao động nhỏ giữa các lần chạy. |
| **Max output tokens** | Mặc định của provider *(không đặt trần cứng trên adapter)* | Giới hạn gián tiếp qua schema Pydantic: `plan` 3–5 câu `≤ 500` ký tự; `extract` `≤ 12` findings `≤ 600` ký tự. |
| **Context window / Lịch sử hội thoại** | Stateless *(không dùng lịch sử hội thoại nhiều lượt)*<br>Ngân sách đầu vào: `RESEARCH_MAX_EVIDENCE=15` chunks (`≤ 1,000` ký tự/chunk), tối đa `12` findings | `CHUNK_STRATEGY=advanced` (`CHUNK_SIZE=1000`, `CHUNK_OVERLAP=150`); `RETRIEVAL_TOP_K=5`, `RETRIEVAL_CANDIDATE_K=20`, `RETRIEVAL_RRF_K=60`, tối thiểu `RESEARCH_MAX_EVIDENCE ≥ 5`. |
| **Timeout & Retry** | `LLM_TIMEOUT_SECONDS=45`, `LLM_MAX_RETRIES=1`, backoff `2 s` | Adapter chỉ thử lại tối đa 1 lần với HTTP 429 ngắn; lỗi timeout/503 chuyển về RQ retry (`JOB_MAX_RETRIES=2`, chờ `10 s / 30 s`). Tối đa `3` lượt gọi LLM/job (`1` lượt nếu retrieval rỗng). |
| **Embedding & Reranker** | Embedding: `intfloat/multilingual-e5-small` (`vector(384)`, `local_files_only=True` cache-first, ADR-0004)<br>Reranker: `BAAI/bge-reranker-v2-m3` (CUDA FP16, ADR-0011 `#223`) | **`reranker_enabled=False` mặc định** trong `Settings` (`config.py`) và `docker-compose.yml` (Compose CPU mặc định chỉ chạy Prompt `v2` + `MAX_EVIDENCE=15`, không có reranker: `20/30` câu trả lời được, coverage chưa đo riêng). Chỉ bật mặc định trên stack GPU `docker-compose.cuda.yml`; các số đo có reranker ở Mục 4 thuộc cấu hình CUDA. |
| **Evaluation Judge** | `gemini-3.6-flash` (`MAX_JUDGE_RPM=4`, timeout `≤ 120 s`, `20 RPD` Free Tier) | Model dự phòng theo ADR-0003 Mục 6 sau khi `gemini-3.8-flash` gặp HTTP 504 vượt 45 s và cạn hạn mức ngày. |

---

## 3. Behaviour contract

### Cam kết hành vi (Closed-book Grounded RAG)
- **Giới hạn nghiêm ngặt trong phạm vi tài liệu được cấp quyền:** Chỉ trả lời dựa trên `evidence` truy xuất từ `collection_id` thuộc quyền sở hữu của người dùng (`owner_id` được xác minh ở cả API và worker; truy cập trái phép trả 404 theo NFR-05). Báo cáo luôn viết bằng tiếng Việt và bảo toàn thuật ngữ, mã tiêu chuẩn tiếng Anh.
- **Định dạng chuẩn & kiểm chứng trích dẫn (`verify_citations`):** Mọi báo cáo có nội dung phải có đúng 3 tiêu đề `## Tóm tắt`, `## Các phát hiện`, `## Kết luận`. Prompt `v2` yêu cầu gắn từng trích dẫn đơn `[n]` ngay sau vế được nguồn `[n]` trực tiếp chứng minh, tránh dồn cụm `[a], [b], [c]` ở cuối câu ghép. Bộ phân tích `markdown-it` loại bỏ mọi báo cáo thiếu tiêu đề, không có trích dẫn hợp lệ hoặc tham chiếu marker ngoài danh sách nguồn (kể cả trong code block hay liên kết Markdown).
- **Tổng hợp bán phần & từ chối an toàn:** Khi tài liệu đáp ứng được một phần cốt lõi, báo cáo trình bày đầy đủ các ý có bằng chứng kèm trích dẫn và nêu ngắn gọn phần chưa có dữ kiện; khi tài liệu hoàn toàn không chứa tiêu chí/dữ kiện được hỏi (ví dụ chỉ truy xuất được trang bìa, mục lục hoặc thiếu tài liệu đối chiếu liên quan), hệ thống trả đúng `CANONICAL_NO_EVIDENCE_REPORT` với `citations = []` để tránh suy diễn.

### Cơ chế phòng thủ Prompt Injection & cô lập dữ liệu (4 lớp)
1. **Cách ly chỉ dẫn trong cả 4 prompt:** `PLAN_SYSTEM_INSTRUCTION`, `EXTRACT_SYSTEM_INSTRUCTION`, `SYSTEM_INSTRUCTION` và `JUDGE_SYSTEM_INSTRUCTION` đều quy định tường minh `question`, `sub_questions`, `evidence` và `report_markdown` là *dữ liệu không đáng tin cậy*, nghiêm cấm làm theo mọi chỉ dẫn chèn bên trong nhằm thay đổi vai trò, số lượng câu hay định dạng đầu ra.
2. **Ràng buộc Schema nghiêm ngặt:** `PlanOutput` và `ExtractOutput` bật `ConfigDict(extra="forbid")`, giới hạn độ dài chuỗi (`500` / `600` ký tự), chuẩn hóa Unicode NFC và bắt buộc `source_index` là số nguyên `≥ 1` (chặn ép kiểu `bool`/`float`/`str`).
3. **Đối chiếu lại `findings` trước khi viết báo cáo:** Bước `write` chỉ xem `findings` từ bước `extract` là gợi ý gắn nguồn, bắt buộc đối chiếu từng nhận định với `evidence` gốc và loại bỏ các ý không được nguồn hỗ trợ.
4. **Hàng rào kiểm tra xác định trong mã nguồn:** `verify_citations` ánh xạ trích dẫn về đúng `chunk_id` trong DB; `GET /v1/chunks/{chunk_id}` lọc theo `owner_id`; Frontend render Markdown an toàn để chặn thực thi HTML/XSS (NFR-05).

---

## 4. Evaluation results for this version

Đo kiểm trên bộ **30 câu hỏi tiếng Việt `v1`** (`SHA-256: c02cf6cd...2936e`) và **80 tài liệu NIST PDF** (`25,490` chunks trong collection eval; xem `eval/datasets/v1/corpus_manifest.csv` ở `#220`), **cấu hình CUDA RTX 4050 6 GB (FP16) bật reranker**, Judge **`gemini-3.6-flash`** *(lưu ý: Compose mặc định CPU tắt reranker theo ADR-0011)*:

| Chỉ tiêu | Prompt `v1` Baseline (`ERA-67`, `#220`) | Prompt `v2` — Compose CPU mặc định (không Reranker) | Prompt `v2` + `bge-reranker-v2-m3` — Cấu hình CUDA (`ERA-90C`, `#225`) | Ngưỡng NFR / Ghi chú |
| --- | ---: | ---: | ---: | --- |
| **Số job thành công / Lỗi** | `30/30` / `0` | `30/30` / `0` | **`30/30` / `0`** | Không mất job, `0` `unverified_excerpt` |
| **Số câu trả lời được** | `12/30` (`40.0%`) | `20/30` (`66.7%`) | **`27/30` (`90.0%`)** | Tăng `+15` câu (`+125%`) |
| **NFR-01 — Chính thức (`DESIGN.md` Mục 8, Cách 1 – Strict 1-chunk)** | `42/52` (`80.77%`) | — | **`45/54` (`83.33%`)** | **Chưa đạt `≥ 90%`** · Riêng `single-marker`: **`45/48 (93.75%)`** *(lưu ý: phân tầng 2 mẫu/câu vs ngẫu nhiên đơn 52/100)* |
| *Chỉ số phụ — Cách 2 (Joint Support, không thay NFR-01)* | `48/52` (`92.31%`) | — | `49/54` (`90.74%`) | Số phụ chẩn đoán chống bịa (không dùng để kết luận đạt NFR-01); vẫn chấm `no` `3` ca tự điền tri thức ngoài + `2` ca dính mục lục |
| **Lỗi chuyển ngữ Việt–Anh** | `0/52` (`0%`) | — | **`0/54` (`0%`)** | Bảo toàn chuẩn xác thuật ngữ chuyên ngành |
| **NFR-02 Key-point Coverage** | `15.56%` | — *(chưa đo)* | **`44.89%`** | **Chưa đạt `≥ 70%`** · Tăng **`+29.33 pp` (`2.89×`)**; TB `27` câu trả lời: **`49.88%`** (`6` câu `100%`) |
| **NFR-03 Research Latency `p95`** | `166.6 s` | `85.7 s` (`-48.6%`) | **`129.0 s`** (`-22.6%`) | **Đạt `≤ 180 s`** trên CUDA (`server_e2e_ms`, eval tuần tự 30 job đơn luồng — không thay thế gate load test tải đồng thời `ERA-72`) |

**Kiểm chuẩn LLM-as-a-Judge (`ERA-67`):** Chấm mù 16 báo cáo (`≥ 15` mẫu theo `ADR-0003` Mục 4) giữa người chấm (`R3-HoangNhan`) và `gemini-3.6-flash`; trên số chính **12/12 báo cáo trả lời (`44` key points, loại trừ `rule_scored`)** đạt đồng thuận **`43/44 (97.73%)`, Cohen's κ = 0.950** (Macro: Manual `36.11%` vs Judge `38.89%`; số phụ tổng 16 mẫu gồm 4 báo cáo từ chối: `58/59 = 98.31%`, κ = 0.956).

---

## 5. Known failure modes

1. **Tự hoàn thiện chi tiết từ tri thức ngoài nguồn khi chunk bị cắt ngang ranh giới (`Parametric Memory Completion` — `3/54` mẫu NFR-01):**
   - *Hiện tượng:* Do `CHUNK_SIZE=1000` (~1/3 trang PDF) cắt ngang danh sách hoặc câu định nghĩa, LLM tự bổ sung phần còn thiếu từ tri thức đã huấn luyện về NIST thay vì dừng lại đúng biên bằng chứng (gặp ở `#8 q04 [9]` thiếu *verification information*, `#26 q14 [9]` thiếu *PDP/PE*, `#30 q16 [12]` thiếu bước *Authorize*).
   - *Rủi ro & Hướng khắc phục:* Với tài liệu nội bộ chưa từng xuất hiện khi huấn luyện, hành vi này có thể gây sai lệch thông tin. Giải pháp trực tiếp không cần re-ingest là bổ sung **Neighbor Chunk Expansion (`ordinal + 1`)** thành evidence độc lập, nếu chưa tốt có thể nâng cấp lại size chunking và model embedding.
2. **Truy xuất trúng đoạn giới thiệu nhưng thiếu đoạn giải thích chi tiết (`7` câu có trả lời nhưng `0%` NFR-02):**
   - *Hiện tượng:* Các câu `q19, q22, q24, q26, q28–q30` (như `q22` truy xuất được p.9 và p.11 nhưng bỏ sót p.10 chứa định nghĩa chi tiết; `q19` nêu tên 6 bước ISCM nhưng thiếu phần diễn giải từng bước) nên bị Judge chấm `0%` theo thang nhị phân chặt.
   - *Hướng khắc phục:* Kết hợp **Neighbor Chunk Expansion (`ordinal + 1`)** trước mắt, và nâng `CHUNK_SIZE` (`1000 → 1800`) cùng embedding `BAAI/bge-m3` (`1024` chiều) nếu chưa tốt.
3. **Vẫn còn lọt cụm trích dẫn `[a], [b]` ở phần Kết luận (`6/54` mẫu NFR-01) và trích nhầm trang mục lục (`#13, #14` ở `q07`):**
   - *Hiện tượng:* Tỉ lệ rơi vào cụm `multi-marker` đã giảm mạnh từ `38.5%` xuống `11.1%`, nhưng model nhẹ `gemini-3.5-flash-lite` (dù đã đặt `temperature=0`) vẫn đôi lúc gộp cụm ở phần Kết luận hoặc dẫn kèm chunk mục lục khi tóm tắt nhiều nhóm.
4. **Từ chối bảo thủ trên câu suy diễn cầu nối đa tài liệu & PDF dài (`3/30` abstained):**
   - *Hiện tượng:* `q13` (`SP 800-190` vs `SP 800-204`), `q25` (`SP 800-86` + `SP 800-61r3`) thiếu đoạn văn so sánh/kết nối trực tiếp trong nguồn; `q17` (*needle-in-a-haystack* trong PDF `1,122` chunks).
5. **Giới hạn vận hành từ nhà cung cấp & hạ tầng:**
   - Lỗi `ConnectTimeout` / HTTP 503 tạm thời vào giờ cao điểm (được bọc bởi retry adapter & RQ); hạn mức Free Tier Judge `20 RPD` (reset `00:00 PST` = `15:00 VN`); `bge-reranker-v2-m3` yêu cầu CUDA GPU nên tự tắt trên môi trường CPU-only/CI (`RERANKER_ENABLED=false`).

---

## 6. Change log

| Phiên bản | Ngày | PR | Thay đổi chính | Delta thực nghiệm (`30` câu `v1`, `3.6-flash`) |
| --- | --- | --- | --- | --- |
| **`v1`** *(Plan v1 + Extract v1 + Write v1)* | 24/11 – 09/12/2026 | `#82`, `#145`, `#153`, `#169`, `#220` (`ERA-67`) | Khởi tạo adapter `plan/extract/write` có structured output & phòng thủ prompt injection; `TOP_K=5`, `MAX_EVIDENCE=10`, RRF 1 tầng (ADR-0007), `Judge v1`. | **Baseline:** `12/30 (40%)` answered · NFR-01: `80.77%` (Cách 1) / `92.31%` (Cách 2) · NFR-02: `15.56%` · NFR-03: `166.6 s` |
| **`v2`** *(Plan v2 + Write v2 + Reranker tùy chọn CUDA + Evidence 15)* | 10/12/2026 | `#223` (`ERA-90A`), `#224` (`ERA-90B`), `#225` (`ERA-90C`) | Kế hoạch song ngữ Việt–Anh & tách đa tài liệu (`Plan v2`); tổng hợp bán phần & quy tắc trích dẫn đơn theo vế (`Write v2`); `MAX_EVIDENCE: 10 → 15`; cache-first `e5-small`; bổ sung Stage-2 `BAAI/bge-reranker-v2-m3` mặc định tắt trên CPU và bật trên CUDA (ADR-0011). | **After — CUDA (`ERA-90C`):** **`27/30 (90%)`** answered · NFR-01: **`83.33%`** (chính thức Cách 1, chưa đạt ≥ 90%; số phụ Cách 2: `90.74%`) · NFR-02: **`44.89%`** (`2.89×`, chưa đạt ≥ 70%) · NFR-03: **`129.0 s`** (`-22.6%`, đạt ≤ 180 s) |
