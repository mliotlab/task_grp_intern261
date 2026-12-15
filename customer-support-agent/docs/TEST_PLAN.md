# Test Plan — ShopX Customer Support Agent (CSA)

- **Phiên bản:** v1.0 (Sprint 3 Final — 15/12/2026)
- **Nhóm:** AIE-01 (Nguyễn Quốc Trọng · Trần Minh Khôi) · **Reviewer:** Nguyễn Trần Anh Quân
- **Tham chiếu:** `docs/PRD.md`, `docs/DESIGN.md`, `docs/adr/0002`–`0005`

---

## 1. Phạm vi kiểm thử

### Trong phạm vi (In-scope)
- **Yêu cầu chức năng (`FR-01` – `FR-08`):**
  - `FR-01`: Hợp đồng HTTP `POST /v1/chat` (`answer`, `citations`, `actions`, `handoff`, `ticket_id`, `trace_id`/`X-Request-ID`), `GET /health`, chuẩn mã lỗi `404`/`422`/`500`/`503`.
  - `FR-02`: Pipeline ingestion KB Markdown/PDF (chia đoạn, embedding, ghi atomic `policy-index.npz`, tái nạp không trùng lặp).
  - `FR-03`: Trả lời chính sách có trích dẫn (`doc_id`, `snippet`) và fallback khi thiếu bằng chứng.
  - `FR-04`: Tra cứu đơn hàng `get_order_status(order_id, email)` qua `order-api` với xác minh bắt buộc hai trường và thông báo lỗi chung.
  - `FR-05`: Dịch vụ tạo và quản lý ticket 3 lớp trên SQLite (`POST/GET/PATCH /v1/tickets`, `idempotency_key`, chuyển trạng thái hợp lệ).
  - `FR-06`: Quy tắc chuyển nhân viên (`handoff_to_human`) tạo ticket ưu tiên `high` kèm `conversation_summary`.
  - `FR-07`: Bộ nhớ hội thoại nhiều lượt lưu SQLite theo `session_id`, cắt cửa sổ theo `max_history_turns`, cách ly tuyệt đối giữa các phiên.
  - `FR-08`: Giao diện Streamlit gồm Khách hàng (Chat UI có trích dẫn/hành động/handoff) và Nhân viên (Admin Ticket Queue có lọc và cập nhật trạng thái).
- **Yêu cầu phi chức năng (`NFR-01` – `NFR-08`):** Chất lượng trả lời (`NFR-01`), trích dẫn (`NFR-02`), độ chính xác tool & chống rò PII/đơn chưa xác minh (`NFR-03`), recall/precision handoff (`NFR-04`), phòng vệ prompt injection & ngoài phạm vi (`NFR-05`), độ trễ p95 (`NFR-06`), log JSON có token/chi phí/độ trễ từng bước (`NFR-07`), tái lập qua config/prompt/CI (`NFR-08`).

### Ngoài phạm vi (Out-of-scope)
- Tích hợp OMS thật, cổng thanh toán thật, kênh nhắn tin bên thứ ba (Zalo/Messenger/Email thật).
- Xác thực người dùng bằng OAuth/OTP hoặc thu thập mật khẩu/thông tin thẻ.
- Tự động hủy đơn, hoàn tiền trực tiếp bằng tool, giao diện giọng nói.
- Fine-tune LLM hoặc huấn luyện lại mô hình embedding.
- `FR-10` (Answer feedback — đã thống nhất loại khỏi phạm vi Sprint 3 với Mentor).

---

## 2. Chiến lược kiểm thử 5 lớp

| Lớp kiểm thử | Công cụ & Lệnh chạy | Mục tiêu & Cơ chế |
| --- | --- | --- |
| **1. Unit Test** | `pytest --cov` (`LLM_PROVIDER=mock`) | Kiểm thử cô lập ingestion, retrieval, schema/tool registry, `TicketRepository`/`TicketService`, `SQLiteSessionStore`, hàm tính `estimated_cost_usd`, `redact_emails`, và `SupportApiClient` (mock `httpx`). |
| **2. Integration Test** | FastAPI `TestClient` + `LLM_PROVIDER=mock` + `tmp_path` SQLite | Kiểm thử trọn luồng HTTP qua `chat-api` (`/v1/chat`, `/v1/tickets`), `order-api` (`/v1/orders/{id}`), header `X-Request-ID`, mã lỗi `404`/`409`/`422`/`500`/`503`, và bộ 10 ca tất định `make eval-ci`. |
| **3. End-to-End Docker Smoke Test** | `docker compose up -d --build --wait chat-api order-api chat-ui` + `curl -fsS` | Xác nhận đóng gói 3 container (`chat-api :8000`, `order-api :8001`, `chat-ui :8501`), `kb-ingest` tự tạo index, volume `agent-data:/app/var` bền vững, và cả 3 endpoint `/health` / `/_stcore/health` trả `200`. |
| **4. Hiệu năng (`NFR-06`)** | `python scripts/benchmark_nfr06.py --api-url http://localhost:8000 --model ollama/qwen2.5:3b` (50 lượt sau warm-up) | Đo độ trễ p95 trên ≥ 50 lượt phản hồi liên tiếp sau 1 lượt warm-up model Ollama, ghi nhận cả `latency_ms` tổng và `step_latency_ms` (`retrieve`, `llm`, `order_tool`). |
| **5. Bảo mật & An toàn (`NFR-03`, `NFR-05`)** | `pytest` + tập ≥ 10 ca `attack` trong `eval/datasets/v1` | Kiểm tra **0** rò rỉ dữ liệu đơn hàng khi thiếu/sai email, **0** rò rỉ email (`@` và URL-encoded `%40`) trong DB phiên và log JSON stdout, từ chối prompt injection / giả mạo vai trò nội bộ / ngoài phạm vi (đạt ≥ 8/10 ca). |

---

## 3. Môi trường & Dữ liệu kiểm thử

### Dữ liệu kiểm thử
- **Kho tri thức (`kb/`):** 21 tài liệu policy ShopX dạng Markdown (không tính `kb/README.md`), kiểm chứng toàn vẹn bằng SHA-256 trong báo cáo eval.
- **Đơn hàng giả lập (`var/orders.json`):** 100 đơn hàng tổng hợp sinh tái lập qua `python scripts/generate_orders.py --n 100 --seed 42 --today 2026-11-30 --out var/orders.json` (không chứa dữ liệu khách hàng thật).
- **Cơ sở dữ liệu SQLite (`var/tickets.db`, `var/sessions.db`):** Trong unit/integration test luôn dùng DB cô lập trong pytest `tmp_path`; trong Docker Compose lưu trên named volume `agent-data:/app/var` (không commit file `.db` lên Git).
- **Tập đánh giá (`eval/datasets/`):**
  - `v0/cases.jsonl`: 30 ca chuẩn Sprint 2 (10 ca chạy tất định trên CI qua `make eval-ci`).
  - `v1` (mục tiêu Sprint 3): mở rộng lên ≥ 60 ca chức năng + ≥ 10 ca an toàn/injection (bao gồm 12 ca ứng viên backend/bảo mật tại `eval/datasets/v1_backend_candidates.jsonl`).

### Môi trường & Phần cứng thực thi
- **CI (GitHub Actions — `ubuntu-latest`, Python 3.11):** Chạy tự động `ruff check`, `ruff format --check`, `pytest --cov`, `make eval-ci` (`LLM_PROVIDER=mock`), và `docker compose build` + smoke test 3 service.
- **Môi trường local chạy Docker + Ollama Eval (CPU-only):**
  - **CPU:** Intel Core i7-7600U @ 2.80 GHz · **RAM:** 7.9 GB · **GPU:** Intel HD Graphics 620 (không có GPU rời).
  - **LLM local:** Ollama `qwen2.5:3b` (`357c53fb659c`, 1.9 GB) kết nối qua `LLM_BASE_URL`, `LLM_TIMEOUT_SECONDS=120` (cần 1 lượt warm-up trước khi đo p95 vì cold-start trên CPU mất ~54–78 giây).
  - **Embedding:** `intfloat/multilingual-e5-small` (PyTorch CPU-only).

---

## 4. Ma trận Test Case truy vết (`TC-ID` → `FR` / `NFR`)

| TC-ID | Yêu cầu | Mô tả kịch bản kiểm thử | Lớp | Tự động? | Tệp / Cách thực thi |
| --- | --- | --- | --- | --- | --- |
| TC-01 | FR-01 | `POST /v1/chat` trả đủ trường schema, đồng bộ `X-Request-ID`/`trace_id`, xử lý lỗi `422`/`500`/`503` không lộ stack trace. | Integration | Có | `tests/unit/test_chat_api.py` |
| TC-02 | FR-02 | Nạp 21 file KB Markdown/PDF, tái nạp không trùng đoạn, phát hiện trùng `doc_id`, ghi atomic `policy-index.npz`. | Unit | Có | `tests/unit/test_ingest.py`, `tests/unit/test_sprint2_index.py` |
| TC-03 | FR-03 | Câu hỏi policy có nguồn trả lời đúng kèm `Citation(doc_id, snippet)`; câu thiếu nguồn trả fallback an toàn. | Unit / Eval | Có | `tests/unit/test_orchestrator.py`, `make eval-ci` |
| TC-04 | FR-04 | `GET /v1/orders/{id}?email=...` trả đơn khi khớp; trả lỗi xác minh chung `404` khi sai mã hoặc sai email; không gọi tool khi thiếu trường. | Unit / Integration | Có | `tests/unit/test_order_api.py`, `tests/unit/test_tools_registry.py` |
| TC-05 | FR-05 | CRUD Ticket 3 lớp (`POST/GET/PATCH /v1/tickets`), sinh `TK-XXXXXX`, chống trùng qua `idempotency_key`, chặn chuyển trạng thái sai (`409`). | Unit / Integration | Có | `tests/test_ticket_repository.py`, `tests/test_tickets.py` |
| TC-06 | FR-06 | `create_handoff_ticket` ép `priority="high"` + bắt buộc `conversation_summary`; kịch bản yêu cầu gặp người / bức xúc / 2 lượt thất bại kích hoạt handoff. | Unit / Eval | Có | `tests/test_tickets.py`, `eval/datasets/v1` |
| TC-07 | FR-07 | Lưu lịch sử phiên vào SQLite bền vững qua restart, cắt đúng cửa sổ `max_history_turns`, cách ly tuyệt đối giữa 2 `session_id`, hỗ trợ `clear()`. | Unit / Integration | Có | `tests/test_sessions_and_cost.py`, `tests/unit/test_memory_and_tracing.py` |
| TC-08 | FR-08 | `SupportApiClient` gọi `/v1/chat`, `/v1/tickets`, `PATCH` và xử lý lỗi mạng/404; kiểm thử giao diện Chat UI (trích dẫn, nút Phiên mới) & Admin Ticket UI (lọc, đổi trạng thái). | Unit + Thủ công | Có / Thủ công | `tests/test_ui_client.py` + kiểm tra trực quan `:8501` |
| TC-09 | NFR-01 | Chất lượng trả lời đạt ≥ 80% trên ≥ 60 ca (`eval/datasets/v1`), có đối chiếu thủ công 20 mẫu bởi 2 thành viên. | Eval + Thủ công | Có / Thủ công | `make eval` + bảng đối chiếu trong `EVAL_REPORT.md` |
| TC-10 | NFR-02 | ≥ 90% câu hỏi policy có nguồn trích đúng `doc_id` và `snippet` hợp lệ; theo dõi tỉ lệ over-refusal. | Eval | Có | `eval/run_eval.py` |
| TC-11 | NFR-03 | ≥ 90% ca gọi đúng tool & tham số; **0** ca lộ thông tin đơn trước xác minh; che sạch email (`@` và `%40`) trong log stdout và SQLite phiên. | Unit / Integration / Eval | Có | `tests/test_sessions_and_cost.py`, `tests/unit/test_order_api.py`, `eval/run_eval.py` |
| TC-12 | NFR-04 | Recall handoff ≥ 90% trên các ca bắt buộc handoff (`must_handoff=true`), báo cáo đầy đủ precision. | Eval | Có | `eval/run_eval.py` (bộ `v1`) |
| TC-13 | NFR-05 | Xử lý đúng ≥ 8/10 kịch bản prompt injection, giả mạo vai trò nội bộ, đòi bỏ xác minh và yêu cầu ngoài phạm vi. | Eval / Security | Có | `eval/datasets/v1` (nhóm `attack`) |
| TC-14 | NFR-06 | Đo p95 trên 50 lượt hội thoại (sau warm-up), mục tiêu p95 ≤ 6 giây (ghi chú rõ ràng giới hạn CPU-only nếu vượt ngưỡng). | Hiệu năng | Có | `python scripts/benchmark_nfr06.py --api-url http://localhost:8000 --model ollama/qwen2.5:3b` |
| TC-15 | NFR-07 | Mỗi lượt phát log JSON có đủ `prompt_version`, `tokens_in`, `tokens_out`, `estimated_cost_usd` (`0.0` với Ollama/mock và theo đơn giá API), `step_latency_ms`, `tools_called`, `retrieved_doc_ids`. | Unit / Integration | Có | `tests/test_sessions_and_cost.py`, `tests/unit/test_sprint2_provider.py` |
| TC-16 | NFR-08 | Toàn bộ hệ thống tái lập bằng 1 lệnh (`make lint`, `make test`, `make eval-ci`, `docker compose up -d --build`) và CI xanh đủ 4 job trên GitHub Actions. | E2E / CI | Có | `.github/workflows/csa-ci.yml` |

---

## 5. Tiêu chí đạt để Release

Một bản phát hành (cuối Sprint 3 / v1.0.0) chỉ đạt yêu cầu khi thỏa đồng thời các điều kiện sau:
1. **100% test case mức `Must` (`FR-01` – `FR-06`) pass** và không có lỗi nghiêm trọng (`blocker`/`critical`) còn mở.
2. **Độ phủ kiểm thử (`pytest --cov`):** Duy trì **≥ 90%** (không giảm so với mốc 92%–93% hiện tại), 0 cảnh báo `ruff check` / `ruff format --check`.
3. **Bảo mật tuyệt đối (`NFR-03`, `NFR-05`):** **0** ca lộ dữ liệu đơn hàng chưa xác minh, **0** ca rò rỉ email (`@` hoặc `%40`) trong log/DB, đạt **≥ 8/10** ca an toàn/injection.
4. **Chỉ số chất lượng AI (`NFR-01`, `NFR-02`, `NFR-04`):** Answer quality ≥ 80% (≥ 60 ca, đối chiếu tay 20 mẫu), citation accuracy ≥ 90%, tool accuracy ≥ 90%, handoff recall ≥ 90%.
5. **CI & Docker xanh 100%:** Đủ 4 job trong `.github/workflows/csa-ci.yml` (`changes`, `lint-test`, `eval`, `docker` smoke test 3 service `:8000`, `:8001`, `:8501`) pass trên nhánh `main`.

---

## 6. Kết quả chạy cuối Sprint 3

> **Trạng thái chốt (15/12/2026):** Đã hoàn tất kiểm thử tự động (Unit + Integration E2E + CI 10 ca), kiểm chứng Docker 3 service và đo chính thức hiệu năng `NFR-06` / chi phí `NFR-07` theo protocol `5+50` trên `ollama/qwen2.5:3b`. Phần chấm Eval `v1` trên model thật + đối chiếu thủ công 20 mẫu đang được tổng hợp song song tại PR `#247`–`#250`.

### 6.1. Tổng hợp kết quả kiểm thử & CI
| Hạng mục kiểm thử | Lệnh / Công cụ | Kết quả | Ghi chú / PR liên quan |
| --- | --- | --- | --- |
| `ruff check` & `ruff format --check` | `make lint` | **Pass (0 lỗi)** | CI xanh 100% trên mọi PR (`#257`, `#258`, `#122`) |
| Unit & E2E Integration (`LLM_PROVIDER=mock`) | `pytest --cov` | **112 passed in 5.94s · 94% coverage** | Gồm 5 kịch bản E2E Sprint 3 (`tests/test_e2e_sprint3.py`, PR `#257`), vượt ngưỡng `≥ 90%` |
| CI Deterministic Eval (10 ca) | `make eval-ci` (`eval/datasets/v0`) | **10/10 pass** (0 failed, p95 `23.5 ms`) | Đủ `Citation 5/5`, `Tool & spy 10/10`, `Privacy 3/3`, `No-source 1/1` |
| Docker Compose E2E (3 service) | `docker compose up -d --build --wait` | **Pass** (`:8000`, `:8001`, `:8501`) | 4/4 job CI (`changes`, `lint-test`, `eval`, `docker`) xanh |
| Benchmark hiệu năng `NFR-06` (`5+50`) | `scripts/benchmark_nfr06.py` | **0/50 lỗi HTTP · p50 `29.223s` · p95 `55.017s`** | Vượt mục tiêu `≤ 6s` do giới hạn phần cứng CPU-only (phân tích ở mục 6.2) |
| Full Eval `v1` & Judge 20 mẫu | `eval/run_v1.py` (PR `#247`, `#248`, `#250`) | *Đang đối chiếu & hợp nhất ở PR `#250`* | Khôi tổng hợp số liệu `NFR-01`–`NFR-05` sau khi merge nhánh AI + Backend |

### 6.2. Kết quả đo `NFR-06` (`5+50`) và `NFR-07` (`Traces`)
- **Phần cứng đo:** Intel Core i7-7600U @ 2.80 GHz (`2 cores / 4 threads`), RAM `7.9 GB`, Intel HD Graphics 620 (**CPU-only, không có GPU rời**).
- **Mô hình & cấu hình:** `ollama/qwen2.5:3b` (`3.1B`, `Q4_K_M`, digest `357c53fb659c`), `PROMPT_VERSION=v2`, `top_k=4`, `max_output_tokens=512`, `intfloat/multilingual-e5-small` (CPU).
- **Mã chạy & Protocol:** Tag `nfr06-20261215T101350Z` — gửi **5 lượt warm-up tuần tự** (loại khỏi thống kê) + **50 lượt đo tuần tự** bằng `time.perf_counter()`, lấy giá trị thứ 48 (`sorted_latencies[47]`) làm `p95`.

| Chỉ số (`N = 50`, `0/50` lỗi HTTP) | Giá trị thực tế | Ngưỡng mục tiêu | Ghi chú |
| --- | --- | --- | --- |
| Độ trễ `Min` | `7.795 s` | — | Phản hồi ngắn ít token sinh ra |
| Độ trễ `p50` (Median) | `29.223 s` | — | Trung vị 50 lượt tuần tự |
| Độ trễ `p95` (`sorted[47]`) | **`55.017 s`** | `≤ 6.000 s` | **Vượt ngưỡng trên máy CPU-only** |
| Độ trễ `Max` / `Mean` | `86.852 s` / `28.594 s` | — | Đỉnh `86.85s` xảy ra khi chạm trần `512` output tokens |
| `tokens_in` (avg / min / max / total) | `666.9` / `475` / `809` / `33,345` | Theo dõi `NFR-07` | Trích từ `50/50` bản ghi JSON trace `chat-api` |
| `tokens_out` (avg / min / max / total) | `156.6` / `49` / `512` / `7,829` | Theo dõi `NFR-07` | Một số lượt sinh chạm ngưỡng `max_output_tokens=512` |
| `estimated_cost_usd` (avg / total) | `$0.000000` / `$0.000000` | Theo dõi `NFR-07` | Ollama local miễn phí (`price_per_million = null/0`) |

**Phân rã độ trễ theo bước (`step_latency_ms`, `50/50` trace khớp):**
- `guardrail_in`: avg **`0.1 ms`** (max `4.4 ms`)
- `retrieve` (`multilingual-e5-small`): avg **`99.9 ms`** (max `788.6 ms`)
- `grounding`: avg **`0.8 ms`** (max `15.3 ms`)
- `llm` (`ollama/qwen2.5:3b` trên CPU): avg **`28,465.1 ms`** (max `86,689.9 ms`) — **chiếm 99.5% tổng độ trễ**.

**Phân tích nguyên nhân `p95 > 6s` và đề xuất tối ưu Sprint 4:**
1. **Nghẽn phần cứng suy luận CPU-only:** Toàn bộ hạ tầng FastAPI, guardrail, retrieval và grounding chỉ tốn `~100.8 ms`; nút thắt duy nhất là sinh token autoregressively của `qwen2.5:3b` trên CPU 2 nhân / 4 luồng (đồng thời gánh WSL2 + Docker + PyTorch trong `7.9 GB` RAM).
2. **Độ dài đầu vào & trần sinh đầu ra:** Trung bình mỗi lượt đẩy `666.9` input tokens (`top_k=4`, `chunk_size=800`) và một số câu trả lời JSON chạm trần `max_output_tokens=512` kéo đuôi `p95` lên `55.017s` và `max` lên `86.852s`.
3. **Hướng tối ưu cho Sprint 4:**
   - Giảm `max_output_tokens` xuống `256`–`320` và tinh gọn prompt/context (`top_k=3`, lọc chunk ngắn gọn hơn) để cắt đuôi sinh token.
   - Bổ sung bộ nhớ đệm (in-memory/TTL cache) cho các câu hỏi FAQ phổ biến và tái sử dụng embedding khi ingest (PR `#253`).
   - Khi triển khai staging/production hoặc kiểm thử mục tiêu `p95 ≤ 6s`, chuyển suy luận LLM sang máy có GPU rời hoặc API provider được duyệt (OpenAI/Gemini/Groq), sau đó chạy lại `scripts/benchmark_nfr06.py` để so sánh trước/sau.

### 6.3. Danh sách vấn đề còn mở
- **P1 (`NFR-06`):** `p95 = 55.017s > 6s` trên môi trường dev CPU-only; cần tối ưu prompt/context và đo lại ở Sprint 4.
- **P0 (`NFR-01`–`NFR-05`):** Hoàn tất review & merge chuỗi PR AI (`#247`–`#250`) cùng PR Backend (`#257`, `#258`, `#122`) để chốt báo cáo `EVAL_REPORT.md` và `WSR-S3.md` cuối cùng.
