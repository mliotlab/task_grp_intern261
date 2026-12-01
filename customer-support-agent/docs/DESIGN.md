# Design Doc Customer Support Agent
**Phiên bản** · v1 · **Trạng thái** · Đã tích hợp hoàn chỉnh AI và Backend/Platform Sprint 2 · **Cập nhật** · 01/12/2026
**Chủ trì Design** · Nguyễn Quốc Trọng · **Phần AI** · Trần Minh Khôi · **Reviewer** · Nguyễn Trần Anh Quân

## 1. Tóm tắt
Hệ thống ShopX Customer Support Agent (CSA) gồm `chat-api` (FastAPI), `order-api` giả lập (FastAPI) và dịch vụ khởi tạo `kb-ingest`. `chat-api` nhận yêu cầu kèm `session_id` và `X-Request-ID`, chuyển cho orchestrator xử lý. Với câu hỏi chính sách, agent truy xuất đoạn tài liệu ShopX từ vector index, đưa bằng chứng vào prompt v2 và chuẩn hóa trích dẫn. Với yêu cầu tra đơn, agent kiểm tra đủ cặp `order_id` + `email`, xác thực tham số qua Pydantic rồi gọi `order-api`. Mọi lượt xử lý đều ghi log JSON có `trace_id`, che thông tin nhạy cảm (`NFR-03`) và được kiểm thử tự động qua bộ 10 ca tất định trên CI (`NFR-08`).

## 2. Mục tiêu và ngoài mục tiêu
- Thiết kế và triển khai luồng nạp KB Markdown/PDF, khôi phục phiên bản index, retrieval, prompt có phiên bản và câu trả lời có nguồn (`FR-02`, `FR-03`).
- Thiết kế ranh giới giữa `chat-api`, tầng AI orchestrator và `order-api` (`FR-01`, `FR-04`), kèm tracing JSON (`NFR-07`), đóng gói Docker/Ollama và CI tái lập (`NFR-08`).
- Triển khai Sprint 2 hoàn thiện walking skeleton end-to-end cho Policy RAG và Order Lookup có xác minh. Handoff (`FR-06`), tạo ticket (`FR-05`), phiên nhiều lượt (`FR-07`), guardrail đầy đủ và giao diện `chat_app` thuộc Sprint 3 theo [PRD](PRD.md).
- Phạm vi dữ liệu là policy và đơn ShopX giả lập. Tích hợp hệ thống thật, fine-tune và thao tác công cụ ngoài registry nằm ngoài mục tiêu.

## 3. Kiến trúc tổng thể và phần AI
```mermaid
flowchart TD
    KB["KB Markdown / PDF"] --> ING["kb-ingest (init container)"] --> V["Vector index (policy-index.npz)"]
    U["Client / Eval Runner"] -->|"POST /v1/chat + X-Request-ID"| C["chat-api (FastAPI :8000)"]
    C --> A["Agent orchestrator"]
    A --> R["VectorRetriever"] --> V
    A --> P["Prompt v2 + LLM Adapter (Ollama / Mock)"]
    A --> T["Tool registry (Pydantic)"]
    T -->|"GET /v1/orders/{id}?email=..."| O["order-api (FastAPI :8001)"]
    O --> OD["var/orders.json (seed=42)"]
    A --> G["Kiểm tra đầu ra & trích dẫn"] --> C
    C -.-> L["Structured JSON Trace (email redacted)"]
```

`chat-api` nạp `VectorRetriever` từ `policy-index.npz` khi khởi động (trả `503` nếu thiếu index), giao tiếp với `order-api` qua HTTP client (`httpx`) nội bộ trong mạng Docker và dùng `LLM_PROVIDER=mock` làm mặc định cho CI/test cục bộ. [Ingestion](../support_agent/retrieval/ingest.py) · [Chat API](../services/chat_api/main.py) · [Order API](../services/order_api/main.py)

### Nạp và cập nhật KB · FR-02
1. Quét tệp Markdown/PDF trong `kb/` và bỏ `README.md`. Ánh xạ tên file bỏ phần mở rộng thành `doc_id` ổn định. Báo lỗi khi có hai tệp trùng `doc_id`; kiểm tra Markdown trống hoặc PDF thiếu lớp văn bản để nhóm xử lý nguồn.
2. Chia theo tiêu đề Markdown hoặc theo trang PDF, rồi tách đoạn dài theo ngưỡng ký tự và overlap cấu hình. Mỗi đoạn lưu `doc_id`, `chunk_id`, tên mục hoặc trang, vị trí tương đối và nguyên văn nguồn.
3. Với corpus nhỏ, build lại toàn bộ snapshot sau khi thêm, sửa hoặc xóa policy. Ghi ra tệp tạm rồi thay `policy-index.npz` sau khi lưu vector và metadata hoàn chỉnh. Nếu build lỗi, snapshot đang phục vụ còn dùng được. Khởi động lại Chat API để đọc bản mới.
4. Cùng KB và cấu hình cho cùng `doc_id`/`chunk_id`. Snapshot lưu model và revision. Khi đổi model hoặc revision, build lại index trước khi chạy Chat API. Xem ADR-0003 (`adr/0003-vector-store-and-embedding.md`).

### Retrieval, prompt và trích dẫn · FR-03
- Tạo embedding bằng `intfloat/multilingual-e5-small` (prefix `query:` khi tìm và `passage:` khi nạp), tính cosine và lấy tối đa `top_k`. Hội thoại nhiều lượt theo `FR-07` được xử lý ở Sprint 3.
- Cấu hình baseline Sprint 2: `top_k: 4`, `chunk_size: 800`, `chunk_overlap: 120`, `min_score: 0.3`. Ngưỡng điểm giúp lọc ứng viên, còn khả năng trả lời được kiểm tra theo bằng chứng trong đoạn.
- Prompt v2 ghép các đoạn đã lọc cùng ID nội bộ. Model trả JSON có câu trả lời và trích đoạn. Agent xác minh ID và nguyên văn, rồi trả `Citation` với `doc_id` và `snippet` từ KB. Ca thiếu nguồn hoặc trích đoạn không khớp chuyển sang fallback.

## 4. Luồng gọi tool và handoff
```mermaid
sequenceDiagram
    participant C as Chat API
    participant A as Agent
    participant T as Order tool
    participant O as Order API
    C->>A: Chuyển yêu cầu, session_id và trace_id
    alt Thiếu mã đơn hoặc email hợp lệ
        A-->>C: Hỏi trường còn thiếu (không gọi Order API)
    else Đã đủ mã đơn và email
        A->>T: Gọi get_order_status(order_id, email)
        T->>O: GET /v1/orders/{order_id}?email=... (kèm X-Request-ID)
        alt Xác minh thành công (200)
            O-->>T: Trạng thái và trường được phép công bố
            T-->>A: Dữ liệu đơn đã xác minh
            A-->>C: Câu trả lời và dấu vết hành động
        else Sai mã hoặc sai email (404)
            O-->>T: Lỗi xác minh chung (không phân biệt sai mã hay sai email)
            T-->>A: Thất bại xác minh
            A-->>C: Hướng dẫn kiểm tra lại thông tin
        end
    end
```

Ở Sprint 2, agent chỉ mở tool tra đơn khi lượt hiện tại có đúng một mã `SX-` kèm 6 chữ số và một email hợp lệ. LLM đề xuất tool call, agent đối chiếu tham số với dữ liệu khách nhập và registry xác thực bằng Pydantic. Luồng tra đơn thực thi tối đa một lần gọi, rồi định dạng kết quả đã xác minh trực tiếp từ schema. Lỗi xác minh dùng chung một phản hồi, lỗi dependency trả thông báo thử lại. Xem ADR-0004 (`adr/0004-own-tool-loop-vs-framework.md`).

| Tool | Điều kiện gọi từ AI | Kết quả sử dụng | Trạng thái |
| --- | --- | --- | --- |
| `get_order_status(order_id, email)` | Ý định tra đơn, có đủ mã `SX-XXXXXX` và email hợp lệ. | Chỉ dùng trạng thái và trường Order API cho phép khi xác minh thành công. Lỗi sai mã và sai email dùng chung nhánh phản hồi. | Đã hoàn thành (Sprint 2) |
| `create_ticket(category, summary, priority)` | Khách yêu cầu hỗ trợ và có vấn đề đủ mô tả theo enum/schema. | Trả `ticket_id` sau khi Ticket Service lưu thành công. | Lộ trình Sprint 3 |
| `handoff_to_human(reason, conversation_summary)` | Yêu cầu gặp người, bức xúc, ngoài phạm vi hoặc hai lượt chưa giải quyết cùng vấn đề. | Tạo ticket ưu tiên cao, chỉ đặt `handoff: true` khi lưu thành công. | Lộ trình Sprint 3 |

[Order tool](../support_agent/tools/order_status.py) · [Ticket tool](../support_agent/tools/ticket.py)

## 5. Điểm nối API và hợp đồng HTTP
### 5.1. Danh sách Endpoint
| Service | Endpoint | Mục đích | Header / Tham số chính |
| --- | --- | --- | --- |
| `chat-api` (`:8000`) | `GET /health` | Kiểm tra trạng thái sẵn sàng của service và vector index. | Trả `200 {"status": "ok"}`. |
| `chat-api` (`:8000`) | `POST /v1/chat` | Xử lý lượt hội thoại chính sách hoặc tra cứu đơn hàng. | Header tùy chọn `X-Request-ID` (tự sinh UUID nếu thiếu); body `{session_id, message}`. |
| `order-api` (`:8001`) | `GET /health` | Kiểm tra trạng thái dịch vụ tra cứu đơn hàng. | Trả `200 {"status": "ok"}`. |
| `order-api` (`:8001`) | `GET /v1/orders/{order_id}` | Xác minh cặp `order_id` + `email` và trả trạng thái đơn. | Query bắt buộc `email`; header `X-Request-ID` truyền tiếp từ `chat-api`. |

### 5.2. Hợp đồng Payload & Mã lỗi chuẩn
- **Response `POST /v1/chat` (`200`):** Trả `answer`, `citations` (`doc_id`, `snippet`), `actions` (đã lọc tham số nhạy cảm), `handoff`, `ticket_id`, `trace_id` (khớp với `X-Request-ID` trả về ở response header). [Schema](../support_agent/schemas.py)
- **Bảng mã lỗi chuẩn hóa:**

| Mã HTTP | Tình huống | Hành vi phản hồi |
| --- | --- | --- |
| `400` / `422` | Payload thiếu trường bắt buộc hoặc sai định dạng schema. | Trả JSON lỗi validation chuẩn của FastAPI kèm `trace_id`. |
| `404` (`order-api`) | Sai mã đơn hoặc sai email xác minh. | Trả cùng một thông báo chung (`order not found or email mismatch`) để chống dò mã đơn (`NFR-03`). |
| `503` (`chat-api`) | Chưa có vector index hoặc dependency không sẵn sàng. | Trả JSON lỗi có cấu trúc yêu cầu chạy ingest/thử lại, không sập tiến trình. |
| `500` (`chat-api`) | Ngoại lệ không mong muốn ở tầng ứng dụng. | Trả JSON thông báo lỗi chung kèm `trace_id`, **tuyệt đối không lộ stack trace** ra ngoài. |

## 6. Dữ liệu và vòng đời lưu trữ
| Đối tượng | Lưu trữ & Vòng đời | Trường và mục đích |
| --- | --- | --- |
| Tài liệu KB (`kb/`) | Git-tracked Markdown/PDF (21 file policy). | `doc_id`, `path`, `content_hash`, kiểu tệp, phiên bản KB. |
| Vector Index (`var/index/policy-index.npz`) | Build bởi `kb-ingest` khi khởi động Docker Compose; ghi atomic qua file tạm. | `chunk_id`, `doc_id`, `section`/`page`, `text`, vector embedding và metadata model/revision. |
| Đơn hàng giả lập (`var/orders.json`) | Sinh tái lập bằng `scripts/generate_orders.py --n 100 --seed 42 --today 2026-11-30`. | `order_id` (`SX-XXXXXX`), `email`, `status`, `items`, `eta`, `updated_at`. |
| Trace lượt (stdout JSON) | Ghi theo từng request trên `chat-api`, khớp `X-Request-ID`. | `trace_id`, `latency_ms`, `step_latency_ms`, `tokens_in`, `tokens_out`, `retrieved_doc_ids`, `tools_called`, `prompt_version`. |
| Phiên & Ticket (Sprint 3) | Dự kiến SQLite/in-memory store trong `var/` cho `FR-05`, `FR-06`, `FR-07`. | `session_id`, lịch sử lượt gần nhất, `ticket_id`, `priority`, khóa chống tạo trùng khi retry. |
| Eval case (`eval/datasets/v0/`) | 30 ca JSONL cố định (kèm SHA-256). | Tám trường tương thích runner; mỗi case chạy phiên độc lập. |

## 7. Quyết định kỹ thuật đã chốt
| Vấn đề | Quyết định | Tham chiếu |
| --- | --- | --- |
| LLM Provider | Chốt **Ollama local (`qwen2.5:3b`, `< 7B`)** cho dev/eval HTTP; giữ **`LLM_PROVIDER=mock`** mặc định cho CI tất định. | `adr/0002-llm-provider.md` (`Accepted`) |
| Vector Store & Embedding | Dùng `intfloat/multilingual-e5-small` + file index `.npz` nhẹ, build lại toàn bộ khi cập nhật KB. | `adr/0003-vector-store-and-embedding.md` |
| Điều phối Tool | Tự viết tool registry + vòng lặp giới hạn bước bằng Pydantic thay vì framework nặng. | `adr/0004-own-tool-loop-vs-framework.md` |
| Chia đoạn | Chia theo tiêu đề Markdown / trang PDF rồi giới hạn kích thước + overlap (`800/120`). | `support_agent/retrieval/ingest.py` |

## 8. Kiểm thử và kết quả Eval Sprint 2 · NFR-01–05, NFR-08
| Hạng mục | Bằng chứng Sprint 2 |
| --- | --- |
| Unit & Integration Tests | `pytest --cov` đạt **~92% coverage**, kiểm thử đủ KB ingest, retrieval, Order API (thiếu/sai/đúng email), tracing JSON, che email `%40` và mã lỗi `500`/`503`. |
| CI Deterministic Eval (`--ci`) | 10/10 ca mock đạt (**Citation 5/5**, **Tool name & count 10/10**, **Tool args spy 10/10**, **Verified-order 1/1**, **Privacy 3/3**, **No-source 1/1**, p95 **17.7 ms**). |
| HTTP Baseline 30 ca (`ollama/qwen2.5:3b`) | [Báo cáo 20261130T131243390418Z](../eval/reports/eval_20261130T131243390418Z.md) (commit `70ecc1c`, prompt `v2`): **12/19 ca trong phạm vi S2 đạt**, **7 ca fail citation**, **11 ca thuộc Sprint 3**; Tool `19/19`, Verified-order `3/3`, Privacy `4/4`, No-source `1/1`, Observed p95 **2095.3 ms**. |
| Kế hoạch Sprint 3 | Judge tự động, 20 ca kiểm tra tay, mở rộng bộ eval $\ge 60$ câu và $\ge 10$ ca an toàn (`NFR-05`), hiệu chỉnh prompt/retrieval xử lý 7 ca over-refusal. |

## 9. Vận hành, Docker và CI/CD · NFR-07, NFR-08
- **Triển khai Docker Compose (`docker-compose.yml`):**
  - Image Python 3.11 tối ưu **PyTorch CPU-only** để chạy mượt trên máy không có GPU rời.
  - Service `kb-ingest` chạy một lần để tạo `policy-index.npz` trước khi `chat-api` (`:8000`) và `order-api` (`:8001`) nhận traffic; cả hai service đều có healthcheck `/health`.
  - Kết nối Ollama trên máy host (Windows/WSL 2) qua `LLM_BASE_URL` (cổng `11434`, đặt `OLLAMA_HOST=0.0.0.0`), cấu hình `LLM_TIMEOUT_SECONDS=120` để không bị timeout ở lượt nạp model lần đầu trên CPU (~78 giây).
- **Quan sát & Tái lập (`NFR-07`, `NFR-08`):**
  - Mỗi request ghi 1 bản ghi JSON có `trace_id`, `latency_ms`, `step_latency_ms`, `tokens_in`/`tokens_out`, `retrieved_doc_ids`, `tools_called`.
  - Pipeline `.github/workflows/csa-ci.yml` chạy tự động 4 job trên mọi PR: `changes`, `lint-test` (`ruff` + `pytest --cov`), `eval` (`make eval-ci` với `LLM_PROVIDER=mock`, luôn upload artifact `csa-eval-report` gồm `.csv`/`.md`), và `docker` (`docker compose build` + smoke test `/health`).

## 10. Bảo mật và quyền riêng tư · NFR-03
- Chỉ nạp policy ShopX từ đường dẫn `kb/` có kiểm soát; coi prompt khách hàng và đoạn tài liệu là dữ liệu, chỉ schema tool và kiểm tra nghiệp vụ mới quyết định hành động.
- **Che PII trong log (`support_agent/tracing.py`):** Mọi địa chỉ email (bao gồm cả dạng URL-encoded `%40` phát sinh trong log URL của `httpx`) đều được mask trước khi ghi ra stdout/log.
- **Không lộ thông tin nội bộ:** Lỗi xác minh đơn dùng một phản hồi duy nhất; lỗi `500` ẩn stack trace; `.env` và credential không commit lên Git.

## 11. Rủi ro và việc cần xử lý ở Sprint 3
- **Over-refusal ở nhóm câu hỏi Policy (7/11 ca citation fail trên baseline `qwen2.5:3b`):** Cả 7 ca fail (`pol-002`, `pol-102`, `pol-103`, `pol-104`, `pol-106`, `pol-109`, `pol-110`) đều trả về câu từ chối mặc định dù KB có thông tin. Sprint 3 cần rà lại `min_score`/`top_k` và điều chỉnh prompt để giảm từ chối quá gắt mà vẫn giữ tỷ lệ halluncination thấp.
- **Độ trễ khởi động nguội trên CPU:** Lượt gọi đầu tiên nạp `qwen2.5:3b` mất ~78 giây trên máy không GPU; cần bước warm-up trước khi đo p95 chính thức (`NFR-06`).
- **Tích hợp Sprint 3:** Chốt schema lưu phiên/ticket, cơ chế chống tạo trùng ticket khi retry, và quy tắc ưu tiên khi khách vừa có ý định hỗ trợ vừa gửi yêu cầu sai quyền.
