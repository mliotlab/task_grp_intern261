# Design Doc — Customer Support Agent

**Phiên bản** · v2 · **Trạng thái** · Hoàn thiện tính năng & tích hợp Sprint 3 · **Cập nhật** · 15/12/2026
**Chủ trì Design** · Nguyễn Quốc Trọng · **Phần AI** · Trần Minh Khôi · **Reviewer** · Nguyễn Trần Anh Quân

---

## 1. Tóm tắt
Hệ thống ShopX Customer Support Agent (CSA) gồm 3 dịch vụ chạy song song bằng Docker Compose: `chat-api` (FastAPI `:8000`), `order-api` giả lập (FastAPI `:8001`), `chat-ui` (Streamlit `:8501` gồm giao diện Khách hàng và Admin Ticket), cùng init-container `kb-ingest`. `chat-api` tiếp nhận tin nhắn kèm `session_id` và `X-Request-ID`, đọc lịch sử phiên từ `SQLiteSessionStore` (`FR-07`) và chuyển cho `AgentOrchestrator` xử lý qua guardrail đầu vào/đầu ra (`NFR-05`). Tùy ý định, orchestrator truy xuất policy RAG kèm trích dẫn (`FR-02`, `FR-03`), xác minh cặp `order_id` + `email` qua `order-api` (`FR-04`), hoặc ủy quyền tạo/chuyển ticket qua `BackendTicketGateway` → `TicketService` → SQLite (`FR-05`, `FR-06`). Mọi lượt đều ghi log JSON có token, độ trễ từng bước và chi phí ước tính (`NFR-07`), che sạch email (`@`/`%40`, `NFR-03`) và kiểm thử tự động trong CI (`NFR-08`).

## 2. Mục tiêu và ngoài mục tiêu
- **Mục tiêu (Sprint 1–3):** Hoàn thiện toàn bộ `FR-01`–`FR-08` (RAG trích dẫn, tra đơn có xác minh, Ticket Service 3 lớp trên SQLite, handoff kèm tóm tắt hội thoại, bộ nhớ phiên nhiều lượt, Streamlit Chat/Admin UI), guardrail đầu vào/đầu ra (`NFR-05`), log chi phí (`NFR-07`), và bộ kiểm thử tích hợp đầu cuối với `LLM_PROVIDER=mock`.
- **Ngoài mục tiêu:** Tích hợp OMS/cổng thanh toán/kênh nhắn tin thật, xác thực OAuth/OTP, tự động hủy đơn hoặc hoàn tiền bằng tool, fine-tune LLM/embedding, và `FR-10` (Answer feedback — đã thống nhất loại khỏi Sprint 3).

## 3. Kiến trúc tổng thể và phần AI
```mermaid
flowchart TD
    KB["KB Markdown / PDF (kb/)"] --> ING["kb-ingest (init container)"] --> V["Vector index (var/index/policy-index.npz)"]
    CUST["Khách hàng"] --> UI["chat-ui (Streamlit :8501)<br/>Chat UI & Admin Ticket UI"]
    STAFF["Nhân viên CSKH"] --> UI
    EVAL["Eval Runner / CI"] -->|"POST /v1/chat"| C["chat-api (FastAPI :8000)"]
    UI -->|"POST /v1/chat"| C
    UI -->|"GET / PATCH /v1/tickets"| TR["Tickets Router (/v1/tickets)"]
    C --> A["AgentOrchestrator<br/>(Guardrail in/out · Grounding · Multi-turn)"]
    A <--> SS["SQLiteSessionStore<br/>(var/sessions.db)"]
    A --> R["VectorRetriever"] --> V
    A --> P["Prompt v3 + LLM Adapter<br/>(Ollama / Mock)"]
    A --> OT["Order Tool (Pydantic)"] -->|"GET /v1/orders/{id}?email=..."| O["order-api (FastAPI :8001)"]
    O --> OD["var/orders.json (seed=42)"]
    A -->|"escalation.py + BackendTicketGateway"| TS["TicketService (Business Layer)"]
    TR --> TS
    TS --> TREPO["TicketRepository (SQLite CRUD)"] --> TDB[("Tickets DB<br/>(var/tickets.db)")]
    C -.-> L["Structured JSON Trace<br/>(tokens, cost, step_latency, email redacted)"]
```

- **Tách lớp Ticket Service (ADR-0005):** Gắn trực tiếp router `/v1/tickets` vào `chat-api` nhưng tách rõ 3 lớp (`Router` → `TicketService` → `TicketRepository`). Cả Admin UI và tầng AI (`BackendTicketGateway`) đều đi qua `TicketService`, đảm bảo thống nhất quy tắc nghiệp vụ, sinh mã `TK-XXXXXX` nguyên tử (`BEGIN IMMEDIATE`) và chống trùng bằng `idempotency_key`.
- **KB Ingestion & RAG (`FR-02`, `FR-03`):** `kb-ingest` nạp 21 tài liệu policy Markdown/PDF, chia đoạn (`chunk_size=800`, `chunk_overlap=120`), tạo embedding `intfloat/multilingual-e5-small` và ghi atomic `policy-index.npz`. Ở mỗi lượt policy, `AgentOrchestrator` kết hợp câu hỏi hiện tại với ngữ cảnh trước (`retrieval_query`), gọi LLM trả JSON có trích đoạn, xác minh trích đoạn nguyên văn (`original_quote`) và chỉ trả `Citation(doc_id, snippet)` khi khớp.
- **Bộ nhớ nhiều lượt (`FR-07`):** `SQLiteSessionStore` cắt cửa sổ lịch sử ngay bằng truy vấn SQL theo `max_history_turns`, che email trước khi ghi và cô lập tuyệt đối theo `session_id`.

## 4. Luồng xử lý chính: Order Lookup và `handoff_to_human`

### 4.1. Luồng chuyển nhân viên `handoff_to_human` (`FR-06`)
```mermaid
sequenceDiagram
    participant U as Khách hàng / Chat UI
    participant C as Chat API (:8000)
    participant A as AgentOrchestrator
    participant S as SQLiteSessionStore
    participant G as Guardrail & escalation.py
    participant GW as BackendTicketGateway
    participant TS as TicketService + SQLite DB
    participant AD as Admin UI (Nhân viên)

    U->>C: POST /v1/chat (session_id, message, X-Request-ID)
    C->>A: handle(body, trace_id)
    A->>S: history(session_id, max_history_turns)
    S-->>A: Danh sách lượt gần nhất (đã che email)
    A->>G: check_input(message) / kiểm tra 2 lượt thất bại
    alt Kích hoạt handoff (gặp người / bức xúc / 2 lượt fallback)
        G->>G: Tạo conversation_summary (redact_emails, <=2000 ký tự)
        G->>GW: execute("handoff_to_human", args, session_id, trace_id)
        GW->>GW: Tạo idempotency_key = sha256(session_id|trace_id|tool)
        GW->>TS: create_handoff_ticket(..., priority=HIGH, is_handoff=True)
        alt DB ghi thành công (BEGIN IMMEDIATE + COMMIT)
            TS-->>GW: TicketRecord (TK-XXXXXX, priority=high, status=open)
            GW-->>G: TicketReceipt đã xác thực
            G-->>A: Đặt handoff=True, ticket_id=TK-XXXXXX, action(ok=True)
        else DB lỗi (sqlite3.Error / ToolError)
            TS-->>GW: Exception
            GW-->>G: Báo lỗi an toàn (không sập API)
            G-->>A: Giữ handoff=False, ticket_id=None, action(ok=False)
        end
    end
    A->>S: append(session_id, redacted_user_msg, answer)
    A-->>C: ChatResponse + emit JSON trace
    C-->>U: 200 OK (answer, handoff, ticket_id, actions, trace_id)
    AD->>C: GET /v1/tickets?is_handoff=true&priority=high
    C->>TS: list_tickets(...)
    TS-->>AD: Danh sách ticket kèm conversation_summary
    AD->>C: PATCH /v1/tickets/{ticket_id} {"status": "resolved"}
    C->>TS: update_status(ticket_id, resolved)
    TS-->>AD: 200 OK (hoặc 409 nếu chuyển trạng thái không hợp lệ)
```

### 4.2. Tổng hợp điều kiện kích hoạt Tool
| Tool / Gateway | Điều kiện kích hoạt | Hành vi & Bảo vệ | Trạng thái |
| --- | --- | --- | --- |
| `get_order_status(order_id, email)` | Có mã `SX-XXXXXX` và email hợp lệ (hỗ trợ ghép mã đơn từ lượt trước trong cùng `session_id` ở `FR-07`, không tái sử dụng email cũ). | Xác thực Pydantic, đối chiếu với input khách; lỗi sai mã/email trả cùng phản hồi chung `not_found`. | Hoàn thành (S2 + S3 multi-turn) |
| `create_ticket(category, summary, priority)` | Khách yêu cầu tạo ticket (`wants_ticket`) với mô tả đủ rõ (`>= 20` ký tự và phân loại hợp lệ). | Gọi `BackendTicketGateway` → `TicketService.create_ticket`; `idempotency_key` sở hữu bởi server; giữ `handoff=False`. | Hoàn thành (Sprint 3) |
| `handoff_to_human(reason, conversation_summary)` | Khách yêu cầu gặp người, bức xúc, tình huống khẩn cấp/B2B, hoặc 2 lượt liên tiếp không tìm thấy nguồn cho cùng câu hỏi (`repeated_failure`). | Gọi `TicketService.create_handoff_ticket` ép `priority="high"` + `conversation_summary`; chỉ bật `handoff=True` khi DB commit thành công. | Hoàn thành (Sprint 3) |

## 5. Điểm nối API và hợp đồng HTTP

### 5.1. Danh sách Endpoint
| Service | Endpoint | Mục đích | Tham số / Header chính |
| --- | --- | --- | --- |
| `chat-api` (`:8000`) | `GET /health` | Kiểm tra trạng thái sống của `chat-api`. | Trả `200 {"status": "ok", "version": ...}`. |
| `chat-api` (`:8000`) | `POST /v1/chat` | Xử lý hội thoại RAG, tra đơn, tạo ticket và handoff. | Header tùy chọn `X-Request-ID`; body `{session_id, message}`. |
| `chat-api` (`:8000`) | `POST /v1/tickets` | Tạo mới ticket hỗ trợ hoặc ticket handoff (`201`). | Body `TicketCreate` (hỗ trợ `idempotency_key`). |
| `chat-api` (`:8000`) | `GET /v1/tickets` | Liệt kê ticket cho Admin UI, sắp xếp mới nhất trước (`200`). | Query lọc tùy chọn: `status`, `priority`, `is_handoff`. |
| `chat-api` (`:8000`) | `GET /v1/tickets/{ticket_id}` | Xem chi tiết một ticket theo mã `TK-XXXXXX` (`200`). | Path `ticket_id`. |
| `chat-api` (`:8000`) | `PATCH /v1/tickets/{ticket_id}` | Cập nhật trạng thái ticket (`open → in_progress → resolved`). | Body `{"status": "in_progress" \| "resolved"}`. |
| `order-api` (`:8001`) | `GET /health` | Kiểm tra trạng thái dịch vụ đơn hàng giả lập. | Trả `200 {"status": "ok"}`. |
| `order-api` (`:8001`) | `GET /v1/orders/{order_id}` | Xác minh cặp `order_id` + `email` và trả trạng thái đơn. | Query bắt buộc `email`; header `X-Request-ID`. |
| `chat-ui` (`:8501`) | `GET /_stcore/health` | Healthcheck giao diện Streamlit (`Chat UI` + `Admin UI`). | Trả `200 ok`. |

### 5.2. Hợp đồng Payload & Bảng mã lỗi chuẩn
- **Response `POST /v1/chat` (`200`):** `{session_id, answer, citations: [{doc_id, snippet, score}], actions: [{tool, arguments, ok, summary}], handoff, ticket_id, trace_id}` (đồng bộ `X-Request-ID`).
- **Response `/v1/tickets`:** `TicketRecord` gồm `ticket_id`, `session_id`, `category`, `summary`, `priority`, `status`, `is_handoff`, `conversation_summary`, `idempotency_key`, `created_at`, `updated_at`.

| Mã HTTP | Nguồn | Tình huống & Hành vi phản hồi |
| --- | --- | --- |
| `400` / `422` | `chat-api`, `order-api` | Sai schema Pydantic, thiếu trường bắt buộc, hoặc handoff ticket thiếu `conversation_summary` (`< 10` ký tự). |
| `404` | `order-api`, `/v1/tickets` | Không tìm thấy ticket theo `ticket_id`, hoặc sai mã đơn/sai email (trả cùng thông báo chung để chống dò mã đơn — `NFR-03`). |
| `409` | `PATCH /v1/tickets/{id}` | Chuyển trạng thái vi phạm máy trạng thái (ví dụ mở lại ticket đã `resolved`, hoặc chuyển ngược `in_progress → open`). |
| `503` | `chat-api` | Thiếu vector index `policy-index.npz` (khi khác `mock`) hoặc không khởi tạo được dependency. |
| `500` | `chat-api` | Ngoại lệ không mong muốn ở tầng ứng dụng: trả JSON chung kèm `trace_id`, tuyệt đối không lộ stack trace. |

## 6. Dữ liệu và vòng đời lưu trữ
| Đối tượng | Vị trí & Vòng đời | Trường chính |
| --- | --- | --- |
| Tài liệu KB (`kb/`) | 21 file Markdown policy quản lý bằng Git. | `doc_id`, tiêu đề mục, nội dung, SHA-256 kiểm chứng khi eval. |
| Vector Index | `var/index/policy-index.npz`, tạo bởi `kb-ingest` qua ghi atomic. | `chunk_id`, `doc_id`, `text`, vector embedding, metadata model/revision. |
| Đơn hàng giả lập | `var/orders.json` (100 đơn, `seed=42`, sinh bởi `scripts/generate_orders.py`). | `order_id` (`SX-XXXXXX`), `email`, `status`, `estimated_delivery`, `carrier`. |
| Tickets DB | SQLite `var/tickets.db` (`TICKETS_DB_PATH`), lưu bền vững trong volume `agent-data:/app/var`. | `seq`, `ticket_id` (`UNIQUE`), `session_id`, `category`, `summary`, `priority`, `status`, `is_handoff`, `conversation_summary`, `idempotency_key` (`UNIQUE`), `created_at`, `updated_at`. |
| Sessions DB | SQLite `var/sessions.db` (`SESSIONS_DB_PATH`), cắt cửa sổ qua SQL theo `max_history_turns`. | `session_id`, `role` (`user`/`assistant`), `content` (đã che email), `created_at`. |
| Structured Trace | JSON stdout trên `chat-api`, 1 dòng/request. | `trace_id`, `session_id`, `prompt_version`, `model`, `tokens_in`, `tokens_out`, `estimated_cost_usd`, `latency_ms`, `step_latency_ms`, `tools_called`, `tool_results`, `retrieved_doc_ids`. |
| Tập Eval | `eval/datasets/v0/` (30 ca S2; 10 ca CI) và `eval/datasets/v1/` (≥60 ca + ≥10 ca `attack`). | Case ID, câu hỏi, kỳ vọng citation/tool/handoff/attack và SHA-256. |

## 7. Quyết định kỹ thuật và phương án thay thế
| Vấn đề | Quyết định đã chốt | Phương án loại bỏ & Lý do | Tham chiếu |
| --- | --- | --- | --- |
| LLM Provider | Ollama local (`qwen2.5:3b`) cho dev/eval HTTP; `LLM_PROVIDER=mock` mặc định cho CI. | Gọi API trả phí trực tiếp trong CI gây tốn ngân sách và thiếu tính tất định. | `adr/0002-llm-provider.md` |
| Vector Store & Embedding | `intfloat/multilingual-e5-small` + snapshot `.npz` ghi atomic. | Chạy server vector DB riêng (Qdrant/Chroma server) nặng RAM không cần thiết với 21 tài liệu. | `adr/0003-vector-store-and-embedding.md` |
| Điều phối Tool | Tự viết tool registry Pydantic + vòng lặp kiểm soát bước và gateway riêng cho ticket. | Dùng framework agent lớn khó kiểm soát tham số xác minh và khó debug lỗi gọi sai tool. | `adr/0004-own-tool-loop-vs-framework.md` |
| Lưu trữ & Ticket Service | SQLite (`var/tickets.db`) + kiến trúc 3 lớp gắn router `/v1/tickets` trong `chat-api`, chống trùng bằng `idempotency_key` + `BEGIN IMMEDIATE`. | Tách thêm container `ticket-api` hoặc dùng Postgres tăng độ phức tạp vận hành mà chưa cần thiết ở quy mô v1.0. | `adr/0005-storage-and-ticket-service.md` |

## 8. Kiểm thử và đánh giá (`NFR-01`–`NFR-08`)
- **Unit & Integration Test (`pytest --cov`):** Kiểm thử cô lập từng module và bộ integration test đầu cuối `tests/test_e2e_sprint3.py` (`LLM_PROVIDER=mock`) bao phủ đủ 4 kịch bản demo bắt buộc (chính sách có citation, tra đơn sai/đúng email + nhiều lượt `FR-07`, handoff → `GET/PATCH /v1/tickets` + lỗi DB an toàn, và chặn prompt injection), vượt xa ngưỡng release `≥ 60%`.
- **Deterministic CI Eval (`make eval-ci`):** Chạy 10 ca tất định trên mọi PR (`LLM_PROVIDER=mock`), upload artifact báo cáo `csa-eval-report`.
- **Đánh giá toàn diện Sprint 3 (`docs/TEST_PLAN.md` & `docs/EVAL_REPORT.md`):** Chạy bộ `v1` (≥60 ca chức năng + ≥10 ca `attack`) kèm 20 mẫu kiểm tra thủ công hiệu chỉnh LLM-as-judge và benchmark độ trễ `NFR-06` theo protocol `5+50` (5 warm-up + 50 request tuần tự).

## 9. Vận hành, Docker và CI/CD (`NFR-07`, `NFR-08`)
- **Docker Compose (`docker-compose.yml`):** Một lệnh `docker compose up -d --build --wait` khởi chạy `kb-ingest` (init), `order-api` (`:8001`), `chat-api` (`:8000`) và `chat-ui` (`:8501`). Dữ liệu index và SQLite (`tickets.db`, `sessions.db`) gắn trên named volume `agent-data:/app/var` nên bền vững qua restart.
- **Cấu hình & Chi phí (`NFR-07`):** Mọi tham số đọc qua biến môi trường (`.env.example`) và `configs/agent.yaml` (gồm `max_history_turns`, `max_tool_steps`, `LLM_INPUT_COST_PER_1K`, `LLM_OUTPUT_COST_PER_1K`, mặc định `0.0` với Ollama/mock).
- **CI/CD (`.github/workflows/csa-ci.yml`):** 4 job tự động trên mọi PR: `changes`, `lint-test` (`ruff` + `pytest --cov`), `eval` (`make eval-ci` với `LLM_PROVIDER=mock`), và `docker` (build + smoke test `/health` của `:8000`, `:8001` và `/_stcore/health` của `:8501`).

## 10. Bảo mật và quyền riêng tư (`NFR-03`, `NFR-05`)
- **Guardrail đầu vào (`support_agent/guardrails.py`):** Chặn prompt injection song ngữ Việt/Anh (đòi bỏ qua chỉ dẫn, lộ system prompt, lộ API key/secret) trước khi gọi LLM; không cho lịch sử hội thoại cũ ủy quyền thao tác tạo ticket hoặc mang theo email cũ.
- **Guardrail đầu ra (`check_output`):** Từ chối câu trả lời rỗng, câu trả lời chính sách thiếu trích dẫn, hoặc câu trả lời chứa địa chỉ email (`@` / `%40`).
- **Che PII & Quyền sở hữu định danh:** `redact_emails` che mọi email trước khi ghi log JSON stdout, `SQLiteSessionStore` và `conversation_summary` của ticket. `session_id` và `idempotency_key` được server tự quyết định, không tin dữ liệu từ LLM.

## 11. Rủi ro và hướng xử lý tiếp theo
- **Độ trễ `NFR-06` trên phần cứng CPU-only:** Chạy `qwen2.5:3b` trên CPU không GPU rời có thể vượt mốc `p95 ≤ 6s`; cần đo chính thức bằng script protocol `5+50` ở Issue S3-6, ghi rõ cấu hình máy và lập kế hoạch tối ưu ngữ cảnh/cache ở Sprint 4.
- **Độ tin cậy LLM-as-judge (`NFR-01`):** Dùng model local làm judge có nguy cơ thiên lệch; giảm thiểu bằng kiểm tra thủ công độc lập 20 mẫu (10 mẫu/thành viên) và ghi độ đồng thuận vào `docs/EVAL_REPORT.md`.
- **Giới hạn đồng thời SQLite:** Phù hợp quy mô demo và kiểm thử v1.0 (`BEGIN IMMEDIATE` + timeout 30s); nếu mở rộng đa instance trong tương lai sẽ thay `TicketRepository` và `SQLiteSessionStore` sang PostgreSQL mà không cần đổi tầng `TicketService` hay `Router`.
