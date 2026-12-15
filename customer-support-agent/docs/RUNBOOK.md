# Operational Runbook — ShopX Customer Support Agent (CSA)

- **Phiên bản:** v1.0 (Sprint 4)
- **Phạm vi:** Cài đặt, vận hành hằng ngày, cập nhật KB (`FR-02`), chuyển đổi LLM, sao lưu dữ liệu và xử lý sự cố cho 3 service Docker (`chat-api :8000`, `order-api :8001`, `chat-ui :8501`).
- **Liên kết:** `docs/DESIGN.md`, `docs/TEST_PLAN.md`, `docs/adr/0002`–`0005`, `configs/agent.yaml`.

---

## 1. Yêu cầu hệ thống & Cài đặt nhanh

### Yêu cầu phần cứng & phần mềm
- **Mức tối thiểu (chế độ `mock` hoặc gọi Cloud LLM API):** CPU 2 nhân, RAM 4 GB, ổ cứng trống 5 GB, Docker Desktop (bật WSL2 trên Windows) + Docker Compose v2.
- **Chạy Ollama local (`qwen2.5:3b`):** CPU ≥ 2 nhân / 4 luồng, RAM ≥ 8 GB (khuyến nghị 16 GB hoặc GPU rời ≥ 4 GB VRAM để đạt mục tiêu `NFR-06` p95 ≤ 6s), Ollama cài sẵn trên máy host.
- **Môi trường phát triển local (chạy `make lint`, `make test`, `eval`):** Python 3.11+.

### Các bước cài đặt ban đầu
1. Chuẩn bị model Ollama local (bỏ qua nếu dùng `LLM_PROVIDER=mock` hoặc Cloud API):
   ```bash
   ollama pull qwen2.5:3b
   ollama list
   ```
2. Tạo tệp `.env` từ mẫu (tuyệt đối **không commit `.env`** lên Git):
   ```bash
   cp .env.example .env
   ```
3. Mở `.env` điền các biến phù hợp môi trường chạy (xem bảng bên dưới). Tham số hành vi agent (`temperature`, `max_output_tokens`, `top_k`, `chunk_size`, `min_score`) quản lý tập trung tại `configs/agent.yaml` (`NFR-08`).

### Bảng giải thích biến môi trường (`.env`)
| Biến môi trường | Mặc định | Ý nghĩa & Lưu ý cấu hình |
| --- | --- | --- |
| `APP_ENV` / `LOG_LEVEL` | `dev` / `INFO` | Môi trường (`dev`/`test`/`prod`) và mức log JSON. |
| `LLM_PROVIDER` | `mock` | Nhà cung cấp LLM: `mock` (tất định cho CI), `ollama` (local), `openai` (OpenAI-compatible API). |
| `LLM_MODEL` | `gpt-4o-mini` | Tên model suy luận (ví dụ `qwen2.5:3b` khi dùng Ollama). |
| `LLM_BASE_URL` | *(trống)* | Endpoint tương thích OpenAI. Với Ollama trên host từ Docker: `http://host.docker.internal:11434/v1` (hoặc IP host WSL2 `http://172.x.x.1:11434/v1`). |
| `LLM_API_KEY` | *(trống)* | Khóa API bí mật (đặt `ollama` khi dùng Ollama local). |
| `LLM_TIMEOUT_SECONDS` | `20` | Thời gian chờ tối đa mỗi lượt gọi LLM (giây). Trên máy CPU-only nên đặt `120` để tránh lỗi khi khởi động nguội. |
| `LLM_INPUT_COST_PER_1K` / `LLM_OUTPUT_COST_PER_1K` | `0.0` | Đơn giá USD trên 1.000 token vào/ra (`NFR-07`). Nếu khai báo trong env, `config.py` tự nhân `1000` để ghi đè đơn giá/1M token trong `configs/agent.yaml`. |
| `PROMPT_VERSION` | `v2` | Phiên bản system prompt trong thư mục `prompts/`. |
| `AGENT_CONFIG` | `configs/agent.yaml` | Đường dẫn tệp cấu hình tham số agent có version. |
| `KB_DIR` / `VECTOR_STORE_DIR` | `kb` / `var/vector_store` | Thư mục nguồn tài liệu chính sách và nơi lưu `policy-index.npz`. |
| `EMBEDDING_MODEL` / `EMBEDDING_REVISION` | `intfloat/multilingual-e5-small` | Tên model embedding và commit revision ghim (tùy chọn). |
| `ORDER_API_URL` / `ORDERS_FILE` | `http://localhost:8001` / `var/orders.json` | URL dịch vụ Order API (trong Docker Compose tự ghi đè thành `http://order-api:8001`) và tệp 100 đơn giả lập. |
| `TICKETS_DB_PATH` | `var/tickets.db` | Đường dẫn SQLite lưu ticket (`FR-05`, `FR-06`). |
| `SESSIONS_DB_PATH` | `var/sessions.db` | Đường dẫn SQLite lưu lịch sử hội thoại theo `session_id` (`FR-07`). |

---

## 2. Vận hành hằng ngày (Start / Stop / Healthcheck / Logs)

### Khởi động & dừng hệ thống
```bash
# Khởi động và chờ toàn bộ service healthy (kb-ingest tự nạp index nếu LLM_PROVIDER != mock)
docker compose up -d --build --wait chat-api order-api chat-ui

# Xem trạng thái container
docker compose ps

# Dừng toàn bộ service (giữ nguyên dữ liệu trong volume agent-data)
docker compose down
```

### Kiểm tra sức khỏe 3 dịch vụ (Healthcheck)
```bash
curl -fsS http://localhost:8000/health          # Kỳ vọng: {"status":"ok","version":"0.1.0"}
curl -fsS http://localhost:8001/health          # Kỳ vọng: {"status":"ok","orders_loaded":100}
curl -fsS http://localhost:8501/_stcore/health  # Kỳ vọng: ok
```
- **Giao diện người dùng & quản trị ticket:** `http://localhost:8501`
- **Tài liệu OpenAPI / Swagger:** `http://localhost:8000/docs` (Chat & Tickets), `http://localhost:8001/docs` (Orders).

### Tra cứu JSON trace theo `X-Request-ID` & theo dõi chi phí (`NFR-07`)
Mỗi request tới `POST /v1/chat` đều đồng bộ `X-Request-ID` vào `trace_id` trong response và log JSON stdout của `chat-api` (email dạng `@` và `%40` được che tự động).

```bash
# Gửi 1 lượt hội thoại có gắn mã truy vết cố định
curl -fsS -X POST http://localhost:8000/v1/chat \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: ops-check-001" \
  -d '{"session_id":"ops-session-1","message":"Chính sách đổi trả hàng của ShopX như thế nào?"}'

# Lọc đúng bản ghi JSON trace chứa tokens_in, tokens_out, estimated_cost_usd, step_latency_ms
docker compose logs --no-color chat-api | grep "ops-check-001"
```

Để kiểm tra tổng token và `estimated_cost_usd` của 50 lượt gần nhất theo chuẩn `NFR-06`/`NFR-07`:
```bash
python scripts/benchmark_nfr06.py --api-url http://localhost:8000 --model ollama/qwen2.5:3b --timeout 300
```

---

## 3. Quy trình thêm/sửa tài liệu KB mới (`FR-02`)

1. **Chuẩn bị tệp tài liệu trong `kb/`:**
   - Hỗ trợ định dạng `.md` và `.pdf`. Tên tệp (bỏ phần mở rộng) là **`doc_id`** dùng để trích dẫn nên **phải viết dạng `kebab-case` và duy nhất** (ví dụ `kb/warranty-claim-process.md`, xem quy ước tại `kb/README.md`).
   - Mỗi tệp đề cập một chủ đề, có tiêu đề `#`, các mục `##`, số liệu cụ thể và dòng `Last updated`.
2. **Kiểm tra trước số đoạn cắt (`--dry-run`) và trùng `doc_id`:**
   ```bash
   # Chạy trong Docker (không cần cài Python local)
   docker compose run --rm kb-ingest python -m scripts.ingest_kb --dry-run
   # Hoặc chạy local trong môi trường Python đã cài dependencies
   python -m scripts.ingest_kb --dry-run
3. **Nạp lại vector index (`policy-index.npz`):**
   - **Chạy local (ngoài Docker):**
     ```bash
     python -m scripts.ingest_kb
     ```
   - **Chạy Docker Compose:** Do `services/chat_api/Dockerfile` đóng gói `kb/` vào image, cần build lại image trước rồi chạy tái nạp để ghi đè nguyên tử `/app/var/vector_store/policy-index.npz` trên volume `agent-data`, sau đó khởi động lại `chat-api` để xóa cache bộ nhớ của `VectorRetriever`:
     ```bash
     docker compose build kb-ingest chat-api
     docker compose run --rm kb-ingest python -m scripts.ingest_kb
     docker compose up -d --force-recreate chat-api
     ```
     *(Trường hợp muốn ép `kb-ingest` tự chạy lại ở lần `up` kế tiếp, có thể xóa index cũ trong volume bằng `docker compose run --rm kb-ingest rm -f /app/var/vector_store/policy-index.npz` rồi chạy `docker compose up -d --build --wait`.)*
4. **Xác minh SHA-256 của KB và kiểm tra trích dẫn qua `/v1/chat`:**
   ```bash
   python -c "from pathlib import Path; from eval.run_eval import _kb_digest; print('KB SHA-256:', _kb_digest(Path('kb')))"
   curl -fsS -X POST http://localhost:8000/v1/chat \
     -H "Content-Type: application/json" \
     -d '{"session_id":"kb-verify-1","message":"<câu hỏi khớp nội dung tài liệu mới>"}'
   ```
   Xác nhận trường `citations` trả về đúng `doc_id` mới và `snippet` khớp nội dung tài liệu.

---

## 4. Quy trình đổi Model LLM hoặc chuyển sang Cloud API

### Đổi sang model Ollama local khác (ví dụ `qwen2.5:7b` khi có GPU)
1. Tải model mới trên host: `ollama pull qwen2.5:7b`.
2. Cập nhật `.env`:
   ```dotenv
   LLM_PROVIDER=ollama
   LLM_MODEL=qwen2.5:7b
   LLM_BASE_URL=[http://host.docker.internal:11434/v1](http://host.docker.internal:11434/v1)
   LLM_API_KEY=ollama
   LLM_TIMEOUT_SECONDS=120
   ```
3. Khởi động lại `chat-api`: `docker compose up -d --force-recreate chat-api`.

### Chuyển sang Cloud OpenAI-compatible API
1. Cập nhật `.env` (không commit tệp này):
   ```dotenv
   LLM_PROVIDER=openai
   LLM_MODEL=gpt-4o-mini
   LLM_BASE_URL=
   LLM_API_KEY=<khóa-API-được-mentor-cấp>
   LLM_TIMEOUT_SECONDS=30
   ```
2. **Cập nhật đơn giá token (`NFR-07`)** theo một trong hai cách để `estimated_cost_usd` phản ánh đúng chi phí:
   - **Cách ưu tiên (versioned trong Git):** Điền `price_per_million_input_tokens` và `price_per_million_output_tokens` trong `configs/agent.yaml` (và không đặt biến `LLM_*_COST_PER_1K` trong `.env` nếu dùng giá trị YAML).
   - **Cách ghi đè theo môi trường:** Đặt `LLM_INPUT_COST_PER_1K` và `LLM_OUTPUT_COST_PER_1K` trong `.env` (`config.py` tự quy đổi sang USD/1M token).
3. Khởi động lại `chat-api`: `docker compose up -d --force-recreate chat-api`.

### Cổng kiểm soát chất lượng bắt buộc sau mọi thay đổi model/prompt (`NFR-08`)
Trước khi đưa model mới vào demo hoặc release, bắt buộc chạy lại đánh giá và đo độ trễ rồi ghi kết quả *Trước / Sau* vào `docs/EVAL_REPORT.md`:
```bash
LLM_PROVIDER=mock make eval-ci
python eval/run_v1.py --api-url http://localhost:8000 --model-label "<provider>/<model>" --prompt-version v2
python scripts/benchmark_nfr06.py --api-url http://localhost:8000 --model "<provider>/<model>"
```

---

## 5. Sao lưu & Phục hồi dữ liệu SQLite

### Bản đồ dữ liệu trong Docker
- **Named volume `agent-data:/app/var`** (gắn vào `chat-api` và `kb-ingest`, chủ sở hữu `appuser`):
  - `/app/var/tickets.db` — cơ sở dữ liệu ticket (`FR-05`, `FR-06`).
  - `/app/var/sessions.db` — lịch sử hội thoại nhiều lượt (`FR-07`).
  - `/app/var/vector_store/policy-index.npz` — chỉ mục vector KB (`FR-02`).
  - `/app/var/hf_cache/` — bộ nhớ đệm model `intfloat/multilingual-e5-small`.
- **Container `order-api` (`/app/var/orders.json`):** 100 đơn hàng giả lập tổng hợp được sinh cố định khi build image (không chứa PII thật).

### Sao lưu ra máy host bằng `docker compose cp`
```bash
mkdir -p backups
docker compose cp chat-api:/app/var/tickets.db ./backups/tickets_$(date +%Y%m%d_%H%M%S).db
docker compose cp chat-api:/app/var/sessions.db ./backups/sessions_$(date +%Y%m%d_%H%M%S).db
docker compose cp order-api:/app/var/orders.json ./backups/orders.json
```

### Phục hồi từ bản sao lưu
```bash
docker compose stop chat-api
docker compose cp ./backups/<file-tickets>.db chat-api:/app/var/tickets.db
docker compose cp ./backups/<file-sessions>.db chat-api:/app/var/sessions.db
docker compose start chat-api
curl -fsS http://localhost:8000/v1/tickets
```

### Xóa sạch toàn bộ dữ liệu test (Reset về trạng thái trắng)
```bash
# Xóa cả container và named volume agent-data (tickets.db, sessions.db, policy-index.npz, hf_cache)
docker compose down -v
docker compose up -d --build --wait chat-api order-api chat-ui
```

---

## 6. Cẩm nang xử lý sự cố (Troubleshooting Matrix)

| Triệu chứng | Nguyên nhân gốc | Cách kiểm tra | Cách khắc phục |
| --- | --- | --- | --- |
| **`httpx.ReadTimeout` hoặc lượt chat đầu chậm 50–90s trên CPU** | Khởi động nguội nạp đồng thời `multilingual-e5-small` và `qwen2.5:3b` trên máy CPU-only (hoặc RAM thiếu gây swap). | Xem `docker compose logs --tail=30 chat-api` kiểm tra `step_latency_ms.llm`; xem tiến trình Ollama trên host. | Tăng `LLM_TIMEOUT_SECONDS=120` trong `.env`; nạp sẵn model vào RAM trước khi demo/đo bằng `curl -s http://localhost:11434/api/generate -d '{"model":"qwen2.5:3b","prompt":"hi","stream":false,"keep_alive":"20m"}'`; đóng bớt ứng dụng chiếm RAM. |
| **LLM API trả `429` / hết hạn mức / mất kết nối (`chat-api` trả `500`/`503`)** | Khóa API sai/hết quota, bị rate-limit hoặc endpoint Cloud không truy cập được. | Kiểm tra `docker compose logs --tail=50 chat-api` tìm `unhandled_exception` / `error_type`; đối chiếu `X-Request-ID`. | Kiểm tra/thay `LLM_API_KEY` & `LLM_BASE_URL` trong `.env`; nếu cần giữ dịch vụ hoạt động tạm thời, chuyển sang `LLM_PROVIDER=ollama` (`qwen2.5:3b`) hoặc thông báo bảo trì rồi chạy `docker compose up -d --force-recreate chat-api`. |
| **Container `chat-api` không kết nối được Ollama trên host Windows/WSL** | IP cầu nối WSL2 (`172.x.x.1`) thay đổi sau khi khởi động lại máy, hoặc Windows Firewall chặn cổng `11434`. | Trong WSL chạy `curl -fsS http://172.x.x.1:11434/api/tags` và từ container chạy `docker compose exec chat-api python -c "import urllib.request; print(urllib.request.urlopen('http://host.docker.internal:11434/api/tags').status)"`. | Đổi `LLM_BASE_URL=http://host.docker.internal:11434/v1` trong `.env`, mở Ollama lắng nghe `0.0.0.0:11434` (`OLLAMA_HOST=0.0.0.0`) nếu cần, rồi chạy `docker compose up -d --force-recreate chat-api`. |
| **`kb-ingest` thất bại do trùng `doc_id` hoặc `/v1/chat` báo `503 Policy index is not ready.`** | Hai tệp trong `kb/` trùng tên gốc (`doc_id`), hoặc chưa chạy `kb-ingest` khi chuyển từ `mock` sang `ollama`/`openai`. | Chạy `python -m scripts.ingest_kb --dry-run` để phát hiện trùng tên; chạy `docker compose logs kb-ingest` và kiểm tra `/app/var/vector_store/policy-index.npz`. | Đổi tên tệp trùng trong `kb/` theo quy ước `kebab-case`, build lại image (`docker compose build kb-ingest chat-api`), chạy `docker compose run --rm kb-ingest python -m scripts.ingest_kb` và `docker compose up -d --force-recreate chat-api`. |
| **Tra cứu đơn hàng báo lỗi dịch vụ (`503 Order data unavailable`) hoặc `order-api` không phản hồi** | Container `order-api` dừng hoặc tệp `var/orders.json` bị thiếu/hỏng định dạng JSON. | Gọi `curl -fsS http://localhost:8001/health` (kiểm tra `orders_loaded: 100`) và xem `docker compose logs --tail=30 order-api`. | Nếu chạy local, sinh lại dữ liệu bằng `python scripts/generate_orders.py --n 100 --seed 42 --today 2026-11-30 --out var/orders.json`; nếu chạy Docker, rebuild `docker compose up -d --build --force-recreate order-api`. |
| **Lỗi SQLite bị khóa (`database is locked`) hoặc hỏng schema `tickets.db` / `sessions.db`** | Nhiều tiến trình ghi đồng thời trên cùng tệp DB, sai quyền ghi của `appuser` trên volume `/app/var`, hoặc tệp `.db` hỏng sau sự cố tắt nóng. | Xem `docker compose logs --tail=50 chat-api`; kiểm tra quyền bằng `docker compose exec chat-api ls -la /app/var`. | Đảm bảo chỉ chạy 1 worker Uvicorn cho SQLite; khôi phục bản backup hợp lệ theo Mục 5 (hoặc trên môi trường dev chạy `docker compose down -v` rồi dựng lại volume mới). |
