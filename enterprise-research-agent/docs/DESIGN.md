# Design Doc – Enterprise Research Agent

**Version:** v1 (Sprint 2 – Walking Skeleton; cập nhật thiết kế ERA-61/63/64) · **Authors:** Nguyễn Huỳnh Gia Bảo · **Reviewer:** Trần Phan Đăng Khôi · **Last updated:** 13/12/2026

**Thay đổi so với v0 (23/11/2026):** v1 mô tả kiến trúc và trạng thái triển khai đã có trên `main` sau Sprint 2 và các cập nhật đầu Sprint 3. Những thay đổi chưa merge được ghi rõ theo PR tương ứng, không xem là trạng thái hiện tại của `main`.

- Q2 đã chốt theo ADR-0004: embedding mặc định `intfloat/multilingual-e5-small` chạy trong worker (Mục 3.1, 11).
- Sprint 2 chỉ triển khai PDF ingestion. ERA-60A bổ sung Markdown ingestion: worker đọc Markdown, tách tài liệu theo heading và bảo toàn section metadata (Mục 4.1). API đã tiếp nhận DOCX từ S3-04, nhưng worker chưa hỗ trợ parsing DOCX; trước khi ERA-60B (#151) merge, document DOCX sẽ chuyển sang `failed`.
- Research pipeline mặc định chạy đủ 5 bước `plan → retrieve → extract → write → verify_citations` theo ADR-0010 (`ERA-63`, `ERA-64`); luồng 3 bước `WALKING_SKELETON_STEPS` vẫn được giữ cho caller truyền tường minh (Mục 4.2).
- ERA-61A và ERA-61B đã merge vào `main`: tái sử dụng BM25 index khi retrieval nhiều query, gộp evidence theo `chunk_id`, xếp hạng RRF tầng 2 và giới hạn `RESEARCH_MAX_EVIDENCE` (Mục 4.2, 9).
- Sprint 2 triển khai PDF. Sprint 3, ERA-60A bổ sung Markdown ingestion bằng markdown-it, tách tài liệu theo heading và bảo toàn section metadata. Chi tiết tại Mục 4.1.
- Research pipeline Sprint 2 chạy 3 bước `retrieve → write → verify_citations` theo ADR-0010, truy xuất hybrid (dense + BM25 + RRF) theo ADR-0007 (Mục 4.2).
- Reconciler đã implement (ERA-55): giữ chỗ bằng `updated_at`, quét theo trang, chạy trong chu kỳ bảo trì của worker (Mục 4.5).
- Data model bổ sung `documents.attempts` (migration `0002`), `research_jobs.started_at`, `finished_at`, `processing_ms` (migration `0003`) và metrics ingestion `documents.processing_ms`, `documents.steps` (ERA-83B, migration `0004`, PR #221). ERD chuyển sang Mermaid để sửa cùng code (Mục 6).
- Image backend tách 2 target `api` / `worker` (ERA-52). R4 đã đóng (Mục 9, 11).
- Bảng kiểm thử ghi rõ các test đã có và các phần còn thiếu (Mục 8).
## 1. Tóm tắt

1. Hệ thống là một ứng dụng web. Người dùng tải tài liệu vào bộ sưu tập, gửi câu hỏi nghiên cứu và nhận báo cáo Markdown có trích dẫn tới tài liệu và trang. API nhận PDF, DOCX và Markdown (FR-02, S3-04). Worker đọc PDF từ Sprint 2 và Markdown từ ERA-60A. DOCX tuy được API tiếp nhận nhưng worker chưa hỗ trợ parsing; trước khi ERA-60B (#151) merge, document DOCX sẽ chuyển thành `failed`.
2. **Đường đồng bộ** (Frontend ↔ API) chỉ làm việc nhanh: xác thực, ghi dữ liệu, đưa tác vụ vào hàng đợi, trả trạng thái.
3. **Đường bất đồng bộ** (Redis + RQ → hai worker: `worker-ingestion` xử lý tài liệu, `worker-research` chạy research pipeline) làm việc chạy lâu.
4. **PostgreSQL + pgvector là nơi lưu trạng thái chính thức** của tài liệu và tác vụ. Hàng đợi chỉ chở `id`, nên worker luôn đọc lại dữ liệu từ cơ sở dữ liệu.
5. Research pipeline mặc định chạy đủ 5 bước `plan → retrieve → extract → write → verify_citations` (`ERA-63`, `ERA-64`; Sprint 2 trước đó chạy bản rút gọn 3 bước `retrieve → write → verify_citations`). Mỗi bước được ghi vào tác vụ để giao diện hiển thị tiến trình. LLM nằm sau cấu hình `LLM_PROVIDER` (`mock` | `gemini`), nên test và CI chạy được với bản giả lập.

## 2. Mục tiêu và ngoài mục tiêu

**Mục tiêu của thiết kế:**
- Đủ để triển khai các FR Must (FR-01 → FR-07) trong Sprint 2–3 mà không phải đổi kiến trúc.
- API đồng bộ không bao giờ chờ LLM hay xử lý tài liệu (NFR-03: p95 ≤ 300 ms).
- Tác vụ không mất khi worker khởi động lại, thử lại tối đa 2 lần, tải lại cùng file không tạo bản trùng (NFR-04).
- Người dùng chỉ thấy dữ liệu của mình (FR-07).

**Ngoài mục tiêu:** theo PRD Mục 7. Không SSO, không multi-tenant, không kết nối nguồn dữ liệu doanh nghiệp thật, không fine-tune, không triển khai cloud có tính sẵn sàng cao.

## 3. Kiến trúc tổng thể

### 3.1 System Architecture Diagram

```mermaid
flowchart LR
    user(["Người dùng<br/>(trình duyệt)"])
    fe["Frontend<br/>React + Vite + TypeScript<br/>:5173"]

    subgraph sync["Đường đồng bộ"]
        api["API Service<br/>FastAPI :8000<br/>auth · CRUD · enqueue · trạng thái"]
    end

    subgraph async["Đường bất đồng bộ"]
        q[("Redis + RQ<br/>queue: ingestion · research<br/>(AOF bật)")]
        wi["worker-ingestion<br/>rq worker ingestion<br/>parse · chunk · embed (E5)<br/>+ reconciler documents"]
        wr["worker-research<br/>rq worker research<br/>retrieve → write → verify_citations<br/>+ reconciler research_jobs"]
    end

    subgraph store["Lưu trữ"]
        pg[("PostgreSQL 16 + pgvector")]
        fs[("Volume uploads<br/>/app/var/uploads")]
    end

    llm["Gemini API<br/>LLM · embedding khi<br/>EMBEDDING_PROVIDER=gemini"]

    user --> fe
    fe -->|"REST /v1 + JWT"| api
    api -->|"đọc / ghi"| pg
    api -->|"lưu file gốc"| fs
    api -.->|"enqueue(id)"| q
    q -.->|"queue ingestion"| wi
    q -.->|"queue research"| wr
    wi -->|"đọc file"| fs
    wi -->|"chunks, vector, trạng thái"| pg
    wr -->|"truy xuất vector, trạng thái, báo cáo"| pg
    wi -.->|"embedding đoạn (chỉ provider gemini)"| llm
    wr -->|"gọi LLM; embedding câu hỏi (chỉ provider gemini)"| llm
```

Ghi chú:
- **Mũi tên nét liền** là lời gọi đồng bộ, chiều mũi tên là chiều gọi (bên gọi chờ kết quả, phản hồi không vẽ). **Mũi tên nét đứt** từ API tới hàng đợi là chuyển việc bất đồng bộ: API không chờ worker. Mũi tên nét đứt từ `worker-ingestion` tới Gemini là lời gọi chỉ xảy ra khi bật provider `gemini`. Mục 4 dùng cùng quy ước này.
- **Hai service worker:** `worker-ingestion` chỉ nghe hàng đợi `ingestion`, `worker-research` chỉ nghe hàng đợi `research`. Cả hai chạy lớp `workers.reconciler.ReconcilingWorker` với `--with-scheduler` (cần cho lịch retry của RQ). Nhờ tách ra, tài liệu mới tải lên không phải chờ một tác vụ nghiên cứu đang chạy (NFR-03).
- **Image backend có 2 target** (`backend/Dockerfile`, ERA-52): `api` chỉ cài `.[ingest,llm]`, không kéo PyTorch; `worker` cài thêm PyTorch (mặc định bản CPU, đổi sang CUDA bằng `docker-compose.cuda.yml`) và `.[embeddings]`. Model E5 tải về volume `hf_cache` dùng chung cho 2 worker.
- **Model embedding đã chốt** (Q2, ADR-0004 Accepted). `workers/embedding.py` hỗ trợ 2 provider, chọn bằng `EMBEDDING_PROVIDER`; cả hai trả vector 384 chiều, khớp cột `vector(384)`:
  - `local` (**mặc định**): `intfloat/multilingual-e5-small`, chạy trong worker bằng sentence-transformers, dùng tiền tố `passage:` / `query:` và chuẩn hóa vector. Không cần API key, không bị giới hạn hạn mức.
  - `gemini` (phương án thay thế để so sánh): `gemini-embedding-2` qua SDK `google-genai`, rút về 384 chiều bằng `output_dimensionality`. Worker gửi theo lô 32 đoạn, tự giới hạn 80 đoạn mỗi phút trong mỗi process và thử lại khi Gemini trả 429 (vượt hạn mức).
  - Ingestion và retrieval phải dùng cùng một provider; đổi provider thì phải ingest lại toàn bộ. Ingestion dùng embedding để nhúng đoạn văn bản, research dùng để nhúng câu hỏi. API không tạo embedding.
  - `docker-compose.yml` và `.env.example` đặt `local`. Giá trị mặc định trong `config.py` (khi không có biến môi trường, ví dụ chạy test trên host) vẫn là `gemini` cho tới khi ERA-11 merge.
- API và worker **không gọi nhau qua HTTP**. Hai bên chỉ giao tiếp qua Redis và PostgreSQL.

### 3.2 Trách nhiệm từng component

| Component | Trách nhiệm | Không làm | Vị trí trong repo | Phụ trách |
|---|---|---|---|---|
| **Frontend** | Đăng nhập, quản lý bộ sưu tập và tài liệu, gửi câu hỏi, polling trạng thái, lịch sử/tìm kiếm tại `/history`, hiển thị báo cáo, mở đoạn nguồn khi bấm trích dẫn | Không giữ secret, không gọi LLM, chỉ gọi API `/v1` | `frontend/src/` (`pages/` (gồm `HistoryPage.tsx`), `api/`, `auth/`, `hooks/usePolling.ts`, `lib/errors.ts`) | R4 |
| **API Service** | Xác thực JWT (tra user trong DB ở mỗi request), kiểm tra quyền sở hữu, CRUD, nhận file (kiểm tra loại, dung lượng, sha256), lưu file, tạo bản ghi và enqueue, trả trạng thái và báo cáo, sinh OpenAPI, gắn `X-Request-ID` | Không parse tài liệu, không embedding, không gọi LLM | `backend/app/` (`api/v1/`, `api/upload.py`, `core/`, `db/`, `models/`, `schemas/`) | R1 |
| **Queue (Redis + RQ)** | Chuyển `id` từ API sang worker. Retry tối đa 2 lần với khoảng chờ 10 s, 30 s. Timeout job 600 s (`JOB_TIMEOUT_SECONDS`). Dùng DB id làm RQ job id, hàm được truyền bằng đường dẫn dạng chuỗi (`"workers.ingestion.tasks.process_document"`) để API không phải import code worker | Không phải nơi lưu trạng thái chính thức | `backend/workers/queue.py`, ADR-0002 | R1 |
| **Reconciler** | Phục hồi job bị sót hoặc bị kẹt, chạy trong mỗi worker (Mục 4.5) | Không chạy research hay ingestion | `backend/workers/reconciler.py` | R1 |
| **Worker – ingestion** (service `worker-ingestion`) | `process_document(document_id)`: nhận việc → parse → chunk → embed → persist; ghi `chunks`, trạng thái document và metrics ingestion (`processing_ms`, `steps`) vào PostgreSQL khi attempt thành công hoặc thất bại | Không kiểm tra quyền (API đã kiểm tra) | `backend/workers/ingestion/tasks.py`, `backend/workers/embedding.py` | R2 |
| **Worker – research** (service `worker-research`) | `run_research(job_id)`: nhận việc, chạy các bước pipeline, ghi tiến trình vào `research_jobs.steps` sau mỗi bước, lưu `report_markdown` và `citations` | Chỉ truy xuất trong bộ sưu tập của tác vụ và của đúng chủ sở hữu | `backend/workers/research/` (`tasks.py`, `pipeline.py`, `hybrid_retrieval.py`, `citations.py`), `backend/workers/llm/` | R3 |
| **PostgreSQL + pgvector** | Lưu users, collections, documents, chunks + vector, research_jobs | Không lưu file gốc | `backend/app/models/`, `backend/migrations/` | R1 (schema), R2 (vector) |
| **Volume uploads** | Lưu file gốc tại `storage_path` | Không public trực tiếp | volume `uploads` trong `docker-compose.yml` | R2 |
| **Logging** | Log JSON có `request_id` và `job_id` (contextvars), thời gian mỗi request và mỗi bước | Không log mật khẩu, token, nội dung tài liệu | `backend/app/core/logging.py` | R4 + mỗi role |

## 4. Luồng xử lý chính

### 4.1 Luồng tải và xử lý tài liệu (FR-02)

```mermaid
sequenceDiagram
    autonumber
    actor U as Người dùng
    participant FE as Frontend
    participant API as API Service
    participant FS as Volume uploads
    participant DB as PostgreSQL
    participant Q as Redis (RQ)
    participant W as Worker ingestion

    U->>FE: Chọn file và bộ sưu tập
    FE->>API: POST /v1/collections/{collection_id}/documents (multipart, JWT)
    API->>DB: Kiểm tra collection thuộc user (không thì 404)
    API->>API: Ghi file tạm, tính sha256, tối đa 20 MB (413). Kiểm đuôi .pdf / .docx / .md, MIME hợp với đuôi và nội dung thật (415, Mục 10)
    alt Đã có document cùng (collection_id, sha256)
        API-->>FE: Trả document hiện có ở mọi trạng thái, không enqueue lại
    else File mới
        API->>FS: Chuyển file tạm thành {document_id}.pdf / .docx / .md (storage_path)
        API->>DB: INSERT documents (status = queued), commit
        API-)Q: enqueue ingestion process_document(document_id), job_id = document_id, meta = {request_id}
        API-->>FE: 202 Accepted {id, status: queued}
    end
    par Worker xử lý tài liệu (bất đồng bộ)
        Q-)W: process_document(document_id)
        W->>DB: Khóa dòng. Chỉ nhận nếu status = queued (ngược lại bỏ qua). Hết ngân sách attempts thì failed. Còn lại: attempts + 1, processing
        W->>FS: Đọc file
        W->>W: Parse theo trang, chia đoạn (giữ page), embedding theo lô
        W->>DB: 1 transaction, chỉ khi vẫn processing và đúng attempt: xóa chunk cũ, INSERT chunks, status = ready
        opt Lỗi
            alt Lỗi tạm thời, còn lượt thử trong DB lẫn RQ
                W->>DB: status = queued, error = thông báo lỗi an toàn của attempt này
                W-)Q: Ném lỗi lại, RQ thử lại sau 10 s, rồi 30 s
            else Lỗi vĩnh viễn hoặc hết lượt thử
                W->>DB: status = failed, error
            end
        end
    and Frontend theo dõi trạng thái
        loop Polling mỗi 2 s khi còn document queued hoặc processing
            FE->>API: GET /v1/collections/{collection_id}/documents?limit=100&offset=… (đọc hết các trang)
            API-->>FE: Page[DocumentOut] (items, total, limit, offset), mỗi document có status queued, processing, ready hoặc failed
        end
    end
```

**Metrics ingestion (ERA-83B):** Worker ghi nhận thời gian xử lý của bốn bước `parse`, `chunk`, `embed`, `persist`. Mỗi phần tử trong `documents.steps` có ba trường: `name`, `status` (`completed` hoặc `failed`) và `duration_ms` (mili-giây). Khi worker ghi nhận một attempt thành công hoặc thất bại, `documents.processing_ms` được cộng thêm thời gian xử lý của attempt đó; `documents.steps` được cập nhật bằng metrics của attempt hiện tại. Vì vậy, `processing_ms` tích lũy qua các lần retry, còn `steps` chỉ lưu kết quả của attempt gần nhất, không phải lịch sử tất cả attempts. Khi document đang `queued` chờ retry, metrics của lần lỗi gần nhất vẫn được giữ cho đến khi attempt tiếp theo ghi kết quả.

**Kết quả benchmark ingestion (ERA-62):** Với PDF 100 trang và cấu hình embedding 384 chiều, chunk strategy `advanced` (chunk size 1000, overlap 150), Local E5 hoàn tất trong **34,1 giây**, đạt mục tiêu NFR-03 (≤ 120 giây). Gemini hoàn tất trong **304,6 giây**, không đạt mục tiêu; thời gian chờ application-level rate limiter 80 texts/phút là nguyên nhân chính. Vì vậy, trong hai provider đã đo, chỉ Local E5 đáp ứng mục tiêu ingestion PDF 100 trang với cấu hình hiện tại. Đây cũng là cơ sở thực nghiệm củng cố quyết định chọn Local làm mặc định trong [ADR-0004](adr/0004-embedding-model.md). Chi tiết môi trường, số liệu và giới hạn phép đo xem [README benchmark ERA-62](../eval/benchmarks/ingestion/README.md).
**Chiến lược parsing theo định dạng:**

- **PDF:** PyMuPDF trích xuất văn bản theo từng trang. Mỗi trang tạo một `LCDocument`, giữ `page` metadata để truy xuất nguồn.

- **Markdown (ERA-60A):** sử dụng `markdown-it-py` để phân tích cấu trúc Markdown thành token. Parser nhận diện các token `heading_open`, lấy cấp heading và vị trí dòng tương ứng. Heading nằm trong fenced code block không được xem là heading cấu trúc vì chúng được markdown-it biểu diễn bằng token code block riêng.

  Nội dung được chia thành các section theo phạm vi từ heading hiện tại đến trước heading tiếp theo. Parser duy trì heading hierarchy bằng cách loại bỏ các heading cùng cấp hoặc sâu hơn trước khi thêm heading mới. Section được biểu diễn dưới dạng đường dẫn phân cấp, ví dụ `Introduction > Architecture > Components`.

  Nội dung nằm trước heading đầu tiên hoặc tài liệu không có heading được lưu với `section = null`. Nếu tài liệu không có heading, toàn bộ nội dung được giữ trong một `LCDocument`.

  Trường `chunks.section` giới hạn 500 ký tự. Khi heading path vượt giới hạn, parser loại bỏ dần các cấp heading từ ngoài cùng để giữ các cấp sâu nhất có thể. Nếu riêng heading cuối vẫn vượt giới hạn, title được cắt ngắn để bảo đảm section không vượt 500 ký tự. Việc rút gọn metadata không làm mất nội dung tài liệu.


**DOCX – Giới hạn dung lượng giải nén:**

Trước khi gọi `python-docx`, ingestion worker mở DOCX bằng `zipfile` và tính tổng dung lượng giải nén được khai báo trong các ZIP entries (`file_size`). Nếu tổng dung lượng vượt quá **200 MiB**, parser từ chối xử lý và ném `ValueError`. Worker xem đây là lỗi vĩnh viễn và chuyển document sang trạng thái `failed`.

API upload cũng thực hiện kiểm tra giới hạn này trước khi enqueue ingestion job và trả HTTP 415 nếu vượt ngưỡng. Cả API và worker sử dụng chung hằng số `MAX_DOCX_UNCOMPRESSED_BYTES` được định nghĩa tại `backend/app/core/limits.py`.

Ngưỡng 200 MiB được chọn để giữ nguyên giới hạn đã áp dụng ở API, đồng thời tránh trường hợp API chấp nhận một DOCX nhưng worker lại từ chối chỉ vì sử dụng ngưỡng thấp hơn.

  **Giới hạn:** Parser hiện chỉ trích xuất nội dung trong paragraphs, chưa hỗ trợ nội dung trong table cells. Vì vậy, văn bản nằm trong bảng sẽ không được đưa vào quá trình chunking và retrieval. Tài liệu chỉ chứa nội dung trong bảng có thể bị đánh dấu `failed` do không tìm thấy văn bản để trích xuất.

**Quy tắc retry (áp dụng cho cả 4.1 và 4.2):** cả hai worker dùng chung một cách làm.
- **Nhận việc (claim):** khóa dòng (`SELECT … FOR UPDATE`), chỉ nhận bản ghi đang `queued`, tăng `attempts` rồi đặt `processing` / `running`. Bản ghi ở trạng thái khác bị bỏ qua, nên RQ hoặc reconciler enqueue trùng cũng không chạy hai lần.
- **Ngân sách thử:** tối đa `1 + JOB_MAX_RETRIES` = 3 lượt, đếm bằng `attempts` trong DB. Worker chỉ cho retry khi còn lượt trong DB **và** `rq.get_current_job().should_retry` đúng.
- **Phân loại lỗi:** lỗi tạm thời (mạng, mất kết nối DB, timeout, 429 theo phút) thì đưa về `queued`, lưu lỗi lần đó vào `error`, rồi ném lỗi lại để RQ lên lịch thử lại. Lỗi vĩnh viễn ghi `failed` ngay. Với ingestion, lỗi vĩnh viễn là `FileNotFoundError`, `LookupError`, `ValueError` (ví dụ PDF không có chữ). Với research, lỗi vĩnh viễn gồm báo cáo sai cấu trúc hoặc không có trích dẫn hợp lệ, hết hạn mức Gemini theo ngày, mất quyền với bộ sưu tập.
- **Ghi có điều kiện:** mọi lần ghi kết quả hoặc lỗi chỉ có hiệu lực khi bản ghi vẫn `processing` / `running` **và** `attempts` bằng lượt mà worker đã nhận. Một lượt cũ chạy chậm không thể ghi đè lượt mới, cũng không ghi đè trạng thái `cancelled`.
- **Thông báo lỗi:** research chỉ lưu thông báo an toàn đã phân loại, không lưu nguyên văn exception (có thể chứa nội dung tài liệu hoặc khóa API). Ingestion (ERA-82) cũng chỉ lưu thông báo an toàn: lỗi do chính file (`UnprocessableDocumentError`, ví dụ không có chữ, DOCX hỏng hoặc giải nén quá lớn) giữ nguyên câu đã viết sẵn; file không còn trên volume thành "The uploaded file is no longer available."; lỗi vĩnh viễn khác thành "The document could not be processed."; lỗi tạm thời thành "Processing failed temporarily and will be retried." hoặc "Processing failed because of an internal error." ở lượt cuối. Chi tiết exception chỉ nằm trong log của worker.

Nhờ vậy:
- Frontend chỉ dừng polling khi tác vụ thật sự kết thúc (`ready`, `succeeded`, `failed` hoặc `cancelled`).
- `failed` có nghĩa là "không còn tự thử lại" (lỗi vĩnh viễn hoặc hết lượt), nên chạy lại thủ công ở FR-10 không chạy trùng với lượt retry của RQ.
- Không thêm trạng thái mới, giữ đúng các giá trị trong FR-02 và FR-04.

**Research job đang chờ retry:** `status = queued` vẫn giữ `error` và `steps` của lượt vừa lỗi, có thể gồm bước `failed`. Đây là thông tin của lượt trước, không phải kết luận job đã kết thúc. Frontend tiếp tục polling theo `status` của job và có thể hiển thị lỗi như lý do đang chờ thử lại. Khi worker claim lượt mới thành công, worker tăng `attempts` và reset `error`, `steps`, `report_markdown`, `citations`. Nếu gọi worker trực tiếp ngoài RQ thì không có lượt retry của RQ và lỗi được lưu `failed`.

**API ghi DB trước, enqueue sau.** Nếu enqueue lỗi, API vẫn trả 202 và ghi log lỗi. Bản ghi đã nằm trong DB ở trạng thái `queued`, nên reconciler (Mục 4.5) sẽ enqueue lại.

### 4.2 Luồng nghiên cứu (FR-03, FR-04, FR-05)

```mermaid
sequenceDiagram
    autonumber
    actor U as Người dùng
    participant FE as Frontend
    participant API as API Service
    participant DB as PostgreSQL
    participant Q as Redis (RQ)
    participant W as Worker research
    participant LLM as LLM

    U->>FE: Nhập câu hỏi, chọn bộ sưu tập
    FE->>API: POST /v1/research {question, collection_id, web_search}
    API->>DB: Kiểm tra collection thuộc user
    API->>DB: INSERT research_jobs (status = queued), commit
    API-)Q: enqueue research run_research(job_id), job_id = research_jobs.id, meta = {request_id}
    API-->>FE: 202 Accepted {job_id, status: queued}
    par Worker chạy pipeline (bất đồng bộ)
        Q-)W: run_research(job_id)
        W->>DB: Khóa dòng. Chỉ nhận nếu queued. Đặt running, attempts + 1, reset steps / report / citations / error
        W->>LLM: plan (gọi LLM lần 1): tách câu hỏi thành 3–5 câu hỏi con
        alt Plan hợp lệ (3–5 câu hỏi con)
            LLM-->>W: PlanOutput (sub_questions)
        else Sai hợp đồng (LLMOutputValidationError)
            LLM-->>W: Output không hợp lệ
            W->>W: Fallback sub_questions = [câu hỏi gốc], log warning (không gọi lại LLM)
        end
        W->>DB: steps += {plan, done, duration_ms}
        W->>DB: retrieve: hybrid multi-query (pgvector cosine + BM25, RRF 2 tầng) trên chunk ready của collection
        W->>DB: steps += {retrieve, done, duration_ms}
        alt Không có bằng chứng
            W->>W: extract: bỏ qua gọi LLM, findings = []
            W->>DB: steps += {extract, done, duration_ms}
            W->>W: write: báo cáo "không đủ bằng chứng" cố định, không gọi LLM (tổng 1 lần gọi LLM)
            W->>DB: steps += {write, done, duration_ms}
        else Có bằng chứng
            W->>LLM: extract (gọi LLM lần 2): rút tối đa 12 phát hiện từ [1..n] và sub_questions
            alt Extraction hợp lệ
                LLM-->>W: ExtractionOutput (findings)
            else Sai hợp đồng (LLMOutputValidationError)
                LLM-->>W: Output không hợp lệ
                W->>W: Fallback findings = [], log warning (không gọi lại LLM)
            end
            W->>DB: steps += {extract, done, duration_ms}
            W->>LLM: write (gọi LLM lần 3): nguồn đánh số [1..n] + findings (nếu có), báo cáo Tóm tắt / Các phát hiện / Kết luận
            LLM-->>W: Báo cáo Markdown
            W->>DB: steps += {write, done, duration_ms}
        end
        W->>W: verify_citations: kiểm 3 tiêu đề, ánh xạ marker [n] sang chunk, thay marker sai bằng nhãn "trích dẫn không hợp lệ"
        W->>DB: steps += {verify_citations, done, duration_ms}
        W->>DB: Chỉ khi vẫn running và đúng attempt: report_markdown, citations, status = succeeded
        opt Lỗi ở bất kỳ bước nào
            alt Lỗi tạm thời và còn lượt thử trong DB lẫn RQ
                W->>DB: status = queued, error = thông báo lỗi an toàn của attempt này
                W-)Q: Ném lỗi lại, RQ thử lại sau 10 s, rồi 30 s
            else Lỗi vĩnh viễn hoặc không còn lượt tự thử lại
                W->>DB: status = failed, error
            end
        end
    and Frontend theo dõi tiến trình
        loop Polling đến khi succeeded, failed hoặc cancelled
            FE->>API: GET /v1/research/{job_id}
            API-->>FE: status, steps[], report_markdown, citations[]
        end
    end
    U->>FE: Bấm trích dẫn [n]
    FE->>API: GET /v1/chunks/{chunk_id}
    API-->>FE: filename, page, section, text (404 nếu chunk không thuộc user hoặc tài liệu đã bị xóa)
```

Thiết kế điều phối theo ADR-0010: runner Python tự viết, gọi LLM qua adapter; LangGraph và agent tự quyết định số bước (ReAct) chưa dùng. Từ `ERA-64B`, luồng mặc định chạy đủ 5 bước `plan → retrieve → extract → write → verify_citations`: gọi LLM tối đa **ba lần** trước retry khi có evidence (`plan` + `extract` + `write`), và chỉ **một lần** (`plan`) nếu retrieval rỗng. Retry adapter/RQ có thể tăng số request thực tế (ADR-0003 Mục 3.2–3.3). Lỗi và retry theo quy tắc ở Mục 4.1. Chi tiết của từng bước:
- **Runner** (`run_pipeline` trong `workers/research/pipeline.py`) báo tiến trình theo dạng `(tên bước, trạng thái, duration_ms)` với trạng thái `running` / `done` / `cancelled`. Trước mỗi bước, runner gọi `is_cancelled()`. Worker cài hàm này bằng cách đọc lại job: nếu job không còn `running` với đúng `attempts` của lượt này (đã bị hủy, bị xóa, hoặc một lượt mới đã nhận) thì dừng mà không ghi gì thêm.
- **Plan (ERA-63):** adapter chuẩn hóa/dedupe và kiểm strict 3–5 câu, không cắt hay tự thêm. Pipeline chỉ bắt `LLMOutputValidationError`, bỏ toàn bộ plan lỗi và dùng `[question.strip()]`, log warning `Research planning fallback: reason=invalid_output` với `step=plan`, không ghi nội dung input/output. Đây là chế độ phục hồi Walking Skeleton, không phải `PlanOutput` hợp lệ. Không gọi lại LLM để sửa plan. Runner ghi `plan: done` khi xử lý xong, kể cả fallback; job chỉ succeeded khi các bước sau hoàn tất hợp lệ. Timeout, rate limit, phản hồi rỗng/blocked, lỗi API/cấu hình không fallback, tiếp tục theo retry/fail của worker. Cancellation được kiểm tra giữa các bước, không ngắt request đang chạy. Không có checkpoint nên RQ retry chạy lại từ đầu; thống kê warning cần phân biệt job/attempt để không đếm nhầm các lượt retry.
- **Retrieve** (ADR-0007, ERA-61A, ERA-61B, `hybrid_retrieval.py`, `pipeline.py`):
  - **Kiểm tra quyền và tải corpus:** xác minh collection thuộc `owner_id` của research job. Chỉ truy xuất chunks thuộc các document có trạng thái `ready` trong collection đó.
  - **Retrieval cho từng query:** với mỗi query đầu vào, chạy Dense Search (pgvector, cosine similarity) và BM25 trên corpus được phép truy cập. Hai danh sách kết quả được kết hợp bằng RRF tầng 1, giữ tối đa `RETRIEVAL_TOP_K` chunks cho mỗi query. Dense và BM25 sử dụng `RETRIEVAL_CANDIDATE_K`; tham số RRF dùng `RETRIEVAL_RRF_K`.
  - **Tái sử dụng BM25 index (ERA-61A):** khi xử lý nhiều query trên cùng một collection, BM25 index được xây dựng một lần và tái sử dụng cho các query thay vì xây dựng lại cho từng query.
  - **Gộp evidence (ERA-61B):** hợp nhất kết quả từ các query theo `chunk_id`. Một chunk xuất hiện trong nhiều kết quả chỉ được giữ một lần. Danh sách `query_matches` lưu provenance của từng lần chunk xuất hiện, gồm query, thứ hạng và thông tin điểm retrieval tương ứng.
  - **Global Evidence Ranking (ERA-61B):** tính điểm RRF tầng 2 dựa trên thứ hạng của chunk trong từng kết quả query:

    `global_rrf_score = Σ 1 / (RETRIEVAL_RRF_K + rank_i)`

    Trong đó `rank_i` là thứ hạng của chunk trong kết quả retrieval của query thứ i. Các chunk được sắp xếp theo `global_rrf_score` giảm dần và gán `global_rank`.
  - **Giới hạn evidence (ERA-61B):** trước bước `write`, giới hạn tổng số evidence theo `RESEARCH_MAX_EVIDENCE`. Ưu tiên giữ ít nhất chunk hạng 1 của mỗi query; các slot còn lại được bổ sung theo `global_rank`. Một chunk được chọn làm top-1 bởi nhiều query vẫn chỉ tính một lần. Nếu số chunk top-1 khác nhau vượt quá giới hạn cấu hình, pipeline báo lỗi thay vì âm thầm loại bỏ độ phủ của một query.

**Phạm vi multi-query:** luồng mặc định của worker/web đã bật đủ năm bước `plan → retrieve → extract → write → verify_citations` (`ERA-63`, `ERA-64`); tầng retrieval nhận danh sách câu hỏi con từ `plan` và gộp evidence trên các query đó (`WALKING_SKELETON_STEPS` chỉ giữ lại cho caller truyền `steps` tường minh).

**Hợp đồng metadata của Evidence (ERA-61B):**

- `query_matches` là nguồn thông tin đầy đủ về provenance của một chunk trên các query.
- `sub_question` và `rrf_score` trên `Evidence` chỉ phản ánh kết quả khớp đầu tiên (`query_matches[0]`), được giữ để tương thích. Không sử dụng hai trường này để suy ra toàn bộ provenance của chunk.
- `global_rrf_score` và `global_rank` phản ánh điểm và thứ hạng sau khi hợp nhất kết quả của tất cả query.
- Bước `write` sử dụng tập evidence đã giới hạn; citation mapping sử dụng `chunk_id` để ánh xạ nguồn.

- **Extract (ERA-64):** nhận tập evidence đã khử trùng theo đúng thứ tự 1-based của `write`/`verify_citations` cùng `sub_questions` để gọi `LLMAdapter.extract_findings`, rút tối đa 12 phát hiện gắn `chunk_id` (nếu evidence rỗng thì đặt `findings = []` và không gọi LLM). Giống `plan`, pipeline chỉ bắt `LLMOutputValidationError`, log warning `Research extraction fallback: reason=invalid_output` với `step=extract` (không ghi nội dung nhạy cảm) và đặt `findings = []` để `write` tổng hợp trực tiếp từ evidence gốc mà không gọi lại LLM để sửa; lỗi timeout, rate limit, API/cấu hình vẫn truyền về worker để retry/fail.
- **Write** nhận tập evidence sau khi đã áp dụng giới hạn `RESEARCH_MAX_EVIDENCE` cùng `findings` từ bước `extract`, sau đó gọi LLM qua `workers/llm/` (`LLMAdapter.generate_answer`). Adapter Gemini có timeout 45 s mỗi request, chỉ tự thử lại 1 lần khi gặp 429 có thời gian chờ ngắn; chờ lâu hơn thì trả lỗi tạm thời để RQ lên lịch retry.
- **Verify_citations** (`citations.py`) phân tích Markdown bằng `markdown-it` để không nhầm marker nằm trong code block hay link. Báo cáo phải có đúng 3 tiêu đề `## Tóm tắt`, `## Các phát hiện`, `## Kết luận` và ít nhất một trích dẫn hợp lệ, nếu không thì job `failed` không retry. Ngoại lệ là báo cáo từ chối chuẩn: khi không truy xuất được nguồn, hoặc model trả đúng câu `NO_EVIDENCE` ("Không đủ bằng chứng…"), worker ghi báo cáo 3 mục cố định với `citations = []` và job vẫn `succeeded`. Bước này chỉ kiểm tra trích dẫn trỏ đúng tới nguồn đã đưa cho LLM; việc nội dung có thật sự được nguồn hỗ trợ hay không được đo riêng bằng đánh giá (NFR-01, NFR-02).

**`GET /v1/chunks/{chunk_id}`** (ERA-56): API join `chunks` với `documents` và lọc theo `owner_id`, chỉ đọc 6 cột trả về (không đọc `embedding` và `storage_path`). Chunk của user khác và chunk không tồn tại trả cùng lỗi 404 `Chunk not found`, nên người gọi không biết được chunk đó có tồn tại hay không (FR-07). Tài liệu bị xóa thì chunk bị xóa theo (CASCADE), nên trích dẫn cũ trỏ tới nó cũng nhận 404.

### 4.3 Luồng dữ liệu giữa các module

Bảng này là thỏa thuận giữa các module: **W** là module được phép ghi, **R** là chỉ đọc. Một bảng chỉ được ghi bởi module có đánh dấu W.

| Dữ liệu | API Service | Worker – ingestion | Worker – research |
|---|---|---|---|
| `users` | W (đăng ký) / R | – | – |
| `collections` | W / R | – | R |
| `documents` | W (tạo, xóa) / R | W (`status`, `attempts`, `error`, `processing_ms`, `steps`) | R (lọc theo bộ sưu tập, lấy `filename` cho trích dẫn) |
| File gốc (volume uploads) | W (lưu) | R | – |
| `chunks` | R (`GET /v1/chunks/{id}`) | W | R (truy xuất dense và BM25) |
| `research_jobs` | W (tạo) / R | – | W (`status`, `attempts`, `steps`, `report_markdown`, `citations`, `error`) |

Frontend không truy cập trực tiếp bảng nào, mọi thứ đi qua API.

**API giao việc cho worker qua RQ.** RQ không gửi message JSON mà lưu **lời gọi hàm kèm tham số** vào Redis (`workers/queue.py`):

```python
enqueue(
    "ingestion",
    "workers.ingestion.tasks.process_document",
    str(doc.id),
    job_id=str(doc.id),
    meta={"request_id": request_id_var.get()},
)

enqueue(
    "research",
    "workers.research.tasks.run_research",
    str(job.id),
    job_id=str(job.id),
    meta={"request_id": request_id_var.get()},
)
```

- Tham số chỉ là `id`, worker tự đọc phần còn lại từ PostgreSQL và volume. RQ job id bằng DB id, nên enqueue lặp lại không tạo việc trùng.
- **Truyền `request_id` (NFR-06):** API gửi kèm `request_id` qua `meta` của RQ. Khi bắt đầu job, worker đọc `get_current_job().meta["request_id"]` và gán vào `request_id_var`, cạnh `job_id_var`. Các dòng log của job được enqueue từ HTTP request có đủ request_id và job_id. Cả hai context được reset sau mỗi job để tránh rò rỉ sang job tiếp theo. RQ giữ nguyên `meta` qua các lần retry, nên log của mọi lần thử đều nối về request ban đầu.

- Đã triển khai cho research (ERA-34, ERA-44) và ingestion (ERA-83A).
- Upload API truyền `request_id` qua RQ metadata. Worker ingestion và research khôi phục `request_id` vào logging context khi thực thi job.
- Job do reconciler enqueue lại không có `meta.request_id`, nên log của lượt phục hồi không liên kết được với HTTP request ban đầu (Mục 4.5).

### 4.4 Trạng thái

| Đối tượng | Giá trị (enum trong code) | Ghi chú |
|---|---|---|
| `documents.status` | `queued` · `processing` · `ready` · `failed` | Đúng 4 giá trị của FR-02. `failed` khi lỗi vĩnh viễn hoặc hết lượt thử (Mục 4.1) |
| `research_jobs.status` | `queued` · `running` · `succeeded` · `failed` · `cancelled` | 4 giá trị của FR-04, thêm `cancelled` cho FR-10 (mentor đã đồng ý, Q1). Hủy là bất đồng bộ: worker dừng ở ranh giới bước kế tiếp. `failed` khi lỗi vĩnh viễn hoặc không còn lượt tự thử lại. Hủy và chạy lại qua API (FR-10, Mục 5) |
| `research_jobs.steps` | `running` · `done` · `failed` | Mỗi bước có một phần tử, được cập nhật khi bước đổi trạng thái. Runner có thể báo `cancelled` nhưng worker không lưu trạng thái này vì job đã bị hủy thì worker không được ghi thêm. `steps` có thể giữ lỗi của lượt trước khi job đang `queued` chờ retry |
| `documents.steps` | `completed` · `failed` | Mỗi phần tử đại diện cho một bước `parse`, `chunk`, `embed` hoặc `persist`, gồm `name`, `status`, `duration_ms`. Chỉ lưu metrics của attempt gần nhất; khi document đang `queued` chờ retry, metrics của lần lỗi gần nhất vẫn được giữ |

### 4.5 Phục hồi job (reconciler, NFR-04)

Có hai tình huống làm job bị kẹt mà RQ không tự xử lý:
1. **Ghi DB và enqueue không cùng một transaction.** API đã commit bản ghi `queued` nhưng chết hoặc Redis lỗi trước khi enqueue, nên job không bao giờ tới worker.
2. **Worker chết giữa chừng.** Bản ghi kẹt ở `processing` (document) hoặc `running` (research job). Worker bỏ qua document đang `processing` để tránh hai worker xử lý trùng, nên enqueue lại thôi chưa đủ.

**Reconciler** (`workers/reconciler.py`, ERA-55) chạy bên trong worker. Lớp `ReconcilingWorker` kế thừa `rq.Worker`, đặt chu kỳ bảo trì 300 s và gọi `reconcile()` **trước** phần bảo trì sẵn có của RQ. Chu kỳ bảo trì của RQ chạy ngay khi worker khởi động rồi lặp lại theo chu kỳ, nên không cần cron hay service riêng. Mỗi worker chỉ phục hồi bảng ứng với hàng đợi nó nghe: `worker-ingestion` xử lý `documents`, `worker-research` xử lý `research_jobs`.

| Bản ghi | Điều kiện | Xử lý |
|---|---|---|
| `queued` | `updated_at` cũ hơn 5 phút | Nếu RQ không còn job sống với id đó: enqueue lại |
| `processing` / `running` | `updated_at` cũ hơn `JOB_TIMEOUT_SECONDS + 100` = 700 s | Nếu RQ không còn job sống: hết lượt thử (`attempts ≥ 3`) thì `failed`, còn lượt thì đưa về `queued` rồi enqueue lại |
| `ready` / `succeeded` / `failed` / `cancelled` | – | Không đụng tới |

- **"Job sống" trong RQ:** job tồn tại và ở trạng thái đang chờ (`queued`, `deferred`, `scheduled`…), hoặc `started` và vẫn còn một lượt thực thi đang đăng ký. Job `started` mà không còn lượt thực thi nghĩa là worker đã chết, nên được coi là chết. Ngưỡng 700 s lớn hơn timeout 600 s để không giành việc của một lượt còn đang chạy hợp lệ.
- **Không phục hồi trùng khi chạy song song:** reconciler đọc theo lô 100 dòng với `FOR UPDATE SKIP LOCKED` (dòng đang bị khóa thì bỏ qua thay vì chờ), nên hai worker cùng loại không xử lý cùng một dòng. Trước khi commit, dòng được enqueue lại có `updated_at = now()`, đóng vai "giữ chỗ" để lần chạy kế tiếp trong 5 phút không enqueue thêm lần nữa.
- **Quét theo trang:** lô sau bắt đầu sau cặp `(updated_at, id)` cuối của lô trước (keyset pagination), nên số dòng kẹt lớn hơn 100 vẫn được xử lý hết trong một lần chạy, không lặp lại dòng nào.
- **Enqueue sau commit:** reconciler commit DB rồi mới enqueue. Enqueue lỗi thì chỉ ghi log; dòng vẫn `queued` và sẽ được thử lại ở chu kỳ sau.
- RQ job id bằng DB id, nên enqueue lại là idempotent. Job do reconciler enqueue không mang `meta.request_id`, nên log của lượt đó không nối về request ban đầu.
- Nhóm không dùng bảng outbox riêng. Bản ghi `queued` trong DB đã đóng vai "việc cần gửi", reconciler là phần đọc ra và gửi lại (ADR-0002).

NFR-04 được đáp ứng như sau: job đang chờ không mất nhờ Redis bật AOF và reconciler. Job đang chạy lúc worker chết được đưa về hàng đợi trong khoảng 700 s cộng tối đa một chu kỳ reconciler (300 s). Đã kiểm bằng test end-to-end với worker RQ thật trong `tests/integration/test_reconciler.py`.

## 5. API contract

Contract đầy đủ nằm ở [`api/openapi.yaml`](api/openapi.yaml) (OpenAPI 3.1, đã kiểm tra bằng `openapi-spec-validator`). File này được **sinh từ code** bằng `make openapi`, và CI báo lỗi nếu nó lệch với code. Muốn đổi contract thì sửa schema/router trong `backend/app/` rồi chạy lại `make openapi`, không sửa tay file YAML.

### 5.1 Danh sách endpoint

| Method | Path | Request | Response thành công | Lỗi | FR |
|---|---|---|---|---|---|
| GET | `/health` | – | 200 `{status, version}` | – | NFR-08 |
| POST | `/v1/auth/register` | `{email, password (8–128)}` | 201 `UserOut {id, email}` | 409, 422 | FR-01 |
| POST | `/v1/auth/login` | `{email, password}` | 200 `{access_token, token_type, expires_in}` | 401, 422 | FR-01 |
| GET | `/v1/auth/me` | – | 200 `UserOut` | 401 | FR-01 |
| GET | `/v1/collections` | `?limit&offset` | 200 `Page[CollectionOut]` | 401, 422 | FR-06 |
| POST | `/v1/collections` | `{name, description?}` | 201 `CollectionOut` | 401, 422 | FR-06 |
| DELETE | `/v1/collections/{collection_id}` | – | 204 | 401, 404, 422 | FR-06 |
| POST | `/v1/collections/{collection_id}/documents` | multipart `file` | 202 `DocumentOut` | 401, 404, 413, 415, 422 | FR-02 |
| GET | `/v1/collections/{collection_id}/documents` | `?limit&offset` | 200 `Page[DocumentOut]` | 401, 404, 422 | FR-02 |
| GET | `/v1/documents/{document_id}` | – | 200 `DocumentOut` | 401, 404, 422 | FR-02 |
| GET | `/v1/chunks/{chunk_id}` | – | 200 `ChunkOut {id, document_id, filename, page, section, text}` | 401, 404, 422 | FR-06 |
| POST | `/v1/research` | `{question (10–2000), collection_id, web_search=false}` | 202 `{job_id, status}` | 401, 404, 422 | FR-03 |
| GET | `/v1/research/{job_id}` | – | 200 `ResearchOut` | 401, 404, 422 | FR-04, FR-05 |
| GET | `/v1/research` | `?q (≤200)&limit&offset` | 200 `Page[ResearchOut]` | 401, 422 | FR-08 (Should) |
| POST | `/v1/research/{job_id}/cancel` | – | 200 `ResearchOut` | 401, 404, 409, 422 | FR-10 (Should) |
| POST | `/v1/research/{job_id}/retry` | – | 202 `{job_id, status}` | 401, 404, 409, 422 | FR-10 (Should) |
| GET | `/v1/ops/metrics` | Header `X-Ops-Token` | 200 `OpsMetricsOut` | 401, 503 | NFR-03, NFR-06 |
**Operational metrics (ERA-83C):** `GET /v1/ops/metrics` cung cấp số liệu vận hành tổng hợp cho hai pipeline Research và Ingestion. Response gồm:

- `jobs_by_status`: số lượng job/document theo từng trạng thái.
- `step_durations`: thống kê thời gian thực hiện từng bước, gồm `count`, `avg_ms` và `p95_ms`, dựa trên `duration_ms` đã lưu.
- `error_rate`: số job thất bại, tổng số job kết thúc và tỷ lệ thất bại (`percentage`).

Với Research, các trạng thái kết thúc gồm `succeeded`, `failed`, `cancelled`. Với Ingestion, các trạng thái kết thúc gồm `ready`, `failed`. Endpoint được bảo vệ bằng header `X-Ops-Token`, sử dụng cấu hình riêng `OPS_API_TOKEN`, không dùng JWT. Nếu token chưa được cấu hình, API trả 503; nếu thiếu hoặc sai token, API trả 401.
Mọi endpoint trong contract đã chạy thật và có test integration; không còn endpoint nào trả 501. Hàm `not_implemented` vẫn được giữ cho endpoint mới thêm vào contract trước khi có logic (ví dụ FR-12).

**Hủy và chạy lại (FR-10, S3-03):** cả hai endpoint khóa dòng job (`SELECT … FOR UPDATE`) và lọc theo `owner_id`, job của người khác trả 404 như job không tồn tại.
- `cancel`: chỉ nhận job `queued` hoặc `running`, chuyển sang `cancelled`, giữ `steps` đã chạy và xóa `error` (job `queued` đang chờ RQ retry còn giữ lỗi của lượt trước, Mục 4.1). Job đã kết thúc (`succeeded`, `failed`, `cancelled`) trả 409. Worker đang chạy dừng ở ranh giới bước kế tiếp và không ghi đè vì mọi lần ghi của worker đều có điều kiện (Mục 4.1). Job còn trong hàng đợi RQ bị worker bỏ qua khi claim.
- `retry`: chỉ nhận job `failed`, đưa về `queued`, đặt `attempts = 0` để có lại đủ ngân sách 3 lượt, xóa `steps`, `error`, `report_markdown`, `citations`, rồi enqueue với `job_id` cũ. An toàn vì `failed` nghĩa là không còn worker hay lượt retry RQ nào giữ job: RQ dừng work-horse sau `job_timeout` 600 s, còn reconciler chỉ chuyển `failed` sau 700 s và khi không còn execution sống, nên không có worker cũ nào chạy song song để trùng `attempts` với lượt mới. `enqueue` xóa job RQ cũ cùng id nếu job đó đã kết thúc (`finished`, `failed`, `stopped`, `canceled`), để job mới không thừa hưởng TTL đang đếm ngược và registry cũ; job RQ còn đang chạy thì giữ nguyên. Request lặp hoặc đồng thời: chỉ request đầu được 202 và enqueue, các request sau thấy `queued` và nhận 409. Nếu Redis lỗi, API vẫn trả 202 và reconciler enqueue lại job `queued` bị treo (như `POST /v1/research`).

`GET /v1/research` (S3-02) chỉ trả tác vụ của người gọi, sắp xếp `created_at` giảm dần rồi `id` giảm dần để các trang không trùng hay sót khi nhiều tác vụ cùng thời điểm. `q` được bỏ khoảng trắng hai đầu; rỗng nghĩa là không lọc. Khi có `q`, API giữ tác vụ có `question` chứa chuỗi đó, không phân biệt hoa thường; `%` và `_` được hiểu theo nghĩa đen. Tìm kiếm vẫn phân biệt dấu tiếng Việt ("quan ly" không khớp "quản lý"). `total` đếm theo cùng bộ lọc.

Upload nhận `.pdf`, `.docx`, `.md` (S3-04) và lưu `content_type` chuẩn (`application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `text/markdown`) để worker chọn cách đọc.

PDF ingestion đã được triển khai trong Sprint 2. Markdown parsing và section-based ingestion được bổ sung ở ERA-60A. Mặc dù API tiếp nhận DOCX từ S3-04, worker chưa hỗ trợ parsing DOCX trong phạm vi ERA-60A; trước khi ERA-60B (#151) merge, document DOCX sẽ chuyển sang `failed`. PDF và Markdown sử dụng chung pipeline chunking, embedding và persistence (Mục 4.1).

Các FR không có endpoint riêng: FR-05 chạy trong worker, kết quả trả qua `GET /v1/research/{job_id}`. FR-07 áp dụng cho mọi endpoint (Mục 5.2). FR-11 là cờ `web_search` trong `POST /v1/research`; API hiện nhận cờ này nhưng chưa lưu và chưa dùng. FR-09 (ERA-70, #160) thực hiện phía frontend: Markdown tải bằng Blob UTF-8; PDF qua hộp thoại in / Save as PDF, không cần endpoint. FR-12 (đánh giá báo cáo, Could) chưa có endpoint, sẽ bổ sung contract khi triển khai.

### 5.2 Quy ước chung

- Mọi endpoint nằm dưới `/v1`. Thay đổi phá vỡ contract phải có ADR và cập nhật OpenAPI trước khi code (Requirement 9.5).
- Các endpoint nghiệp vụ, trừ `/health`, `/v1/auth/register` và `/v1/auth/login`, yêu cầu `Authorization: Bearer <JWT>`. Dependency `get_current_user` kiểm chữ ký, hạn dùng, rồi tra user trong DB: token hợp lệ của user đã bị xóa cũng trả 401. Các route cần JWT dùng dependency này (kiểm bằng `tests/integration/test_ownership.py`, ERA-35).
- Riêng `GET /v1/ops/metrics` không dùng JWT. Endpoint yêu cầu header `X-Ops-Token`, được đối chiếu với secret `OPS_API_TOKEN` bằng `secrets.compare_digest`. Nếu `OPS_API_TOKEN` chưa được cấu hình hoặc có giá trị rỗng, endpoint trả 503; nếu token gửi lên bị thiếu hoặc không khớp, endpoint trả 401.
- Dữ liệu của người khác trả **404 (không phải 403)**, để không lộ việc `id` đó có tồn tại.
- Mọi response có header `X-Request-ID`. Client có thể tự gửi header này, nếu không API tự sinh.
- Thời gian theo ISO 8601 UTC, `id` là UUID.

### 5.3 Định dạng lỗi

Mọi phản hồi không phải 2xx, kể cả lỗi validate của FastAPI và đường dẫn không tồn tại, đều có dạng (schema `ErrorResponse`):

```json
{"error": {"code": "not_found", "message": "Not found", "request_id": "3f2b9c1e8a7d4b0c9e1f2a3b4c5d6e7f"}}
```

| HTTP | `code` | Khi nào |
|---|---|---|
| 401 | `unauthorized` | Thiếu, sai hoặc hết hạn token. Đăng nhập sai email hay sai mật khẩu đều cùng một lỗi |
| 404 | `not_found` | Tài nguyên không tồn tại hoặc thuộc người khác; route không tồn tại |
| 409 | `conflict` | Email đã đăng ký; hủy tác vụ đã kết thúc; chạy lại tác vụ không ở trạng thái `failed` |
| 413 | `payload_too_large` | File lớn hơn `MAX_UPLOAD_MB` (20 MB) |
| 415 | `unsupported_media_type` | Đuôi khác `.pdf` / `.docx` / `.md`, MIME không hợp với đuôi, hoặc nội dung không đúng loại: PDF hỏng hay có mật khẩu, DOCX không phải gói Word (file `.doc` cũ, mã hóa, có macro, tổng dung lượng giải nén vượt quá 200 MiB), Markdown không phải UTF-8 hoặc có byte nhị phân |
| 422 | `validation_error` | Body, query hoặc path sai kiểu hay vượt giới hạn. Có thêm `details: [{loc, msg, type}]` |
| 429 | `rate_limited` | Vượt giới hạn tần suất trong cửa sổ 1 phút (Redis): `login`, `register` theo IP client (`RATE_LIMIT_AUTH_PER_MINUTE=10`); upload, tạo research, retry dùng chung bucket `write` theo người dùng (`RATE_LIMIT_WRITE_PER_MINUTE=60`). Có header `Retry-After`. Redis lỗi thì cho qua (fail-open) và ghi warning |
| 500 | `internal_error` | Lỗi không lường trước. Log ghi kèm `request_id` |
| 501 | `not_implemented` | Endpoint chưa làm (chỉ có trong giai đoạn scaffold) |

Quy tắc:
- `request_id` trùng với header `X-Request-ID`, để tra log khi người dùng báo lỗi.
- Client xử lý theo `code`, không so sánh `message` (câu chữ có thể đổi).
- `details` **không lặp lại giá trị người dùng gửi lên**, để không lộ mật khẩu vào log hay giao diện.
- Cài đặt: `backend/app/api/errors.py` (exception handler cho toàn app). Router chỉ cần `raise HTTPException(...)`, hoặc `ApiError(409, "...", code="...")` khi cần mã riêng.
- Lỗi không còn trường `detail` của FastAPI. `frontend/src/api/client.ts` đã đọc `body.error.message` và `details` (ERA-49).

### 5.4 Phân trang

Mọi endpoint trả danh sách nhận `?limit=` (1–100, mặc định 20) và `?offset=` (≥ 0, mặc định 0), và trả về:

```json
{"items": [ ... ], "total": 42, "limit": 20, "offset": 0}
```

`total` là tổng số phần tử khớp truy vấn, để frontend vẽ nút chuyển trang. Thứ tự: mới nhất trước, sắp theo `created_at` rồi `id` giảm dần. Thêm `id` để hai bản ghi tạo cùng thời điểm vẫn có thứ tự cố định, nên chuyển trang không bị lặp hay sót. Nhóm chọn offset thay vì cursor vì đơn giản, và mỗi người dùng chỉ có vài chục đến vài trăm bản ghi.

### 5.5 Request/response mẫu

Mỗi schema trong `openapi.yaml` có sẵn ví dụ (`examples`), Swagger UI tại `http://localhost:8000/docs` hiển thị chúng. Các API chính:

**Đăng nhập** – `POST /v1/auth/login`
```json
// request
{"email": "an.nguyen@example.com", "password": "S3cure-pass"}
// 200
{"access_token": "eyJhbGciOiJIUzI1NiJ9...", "token_type": "bearer", "expires_in": 3600}
```

**Tải tài liệu** – `POST /v1/collections/{collection_id}/documents`
```bash
curl -X POST http://localhost:8000/v1/collections/5d1e7f20-3b4a-4c8d-8e9f-0a1b2c3d4e5f/documents \
  -H "Authorization: Bearer $TOKEN" -F "file=@NIST.SP.800-53r5.pdf"
```
```json
// 202
{"id": "77c1a9e4-2f6b-4d3c-9b8a-1e2f3a4b5c6d", "collection_id": "5d1e7f20-3b4a-4c8d-8e9f-0a1b2c3d4e5f",
 "filename": "NIST.SP.800-53r5.pdf", "size_bytes": 482133, "status": "queued", "error": null,
 "created_at": "2026-11-20T09:15:00Z"}
// 415
{"error": {"code": "unsupported_media_type", "message": "Unsupported file type: .xlsx (only .pdf, .docx or .md is supported)", "request_id": "3f2b9c1e..."}}
```

**Tạo tác vụ nghiên cứu** – `POST /v1/research`
```json
// request
{"question": "NIST SP 800-53 yêu cầu gì về quản lý tài khoản người dùng?",
 "collection_id": "5d1e7f20-3b4a-4c8d-8e9f-0a1b2c3d4e5f", "web_search": false}
// 202
{"job_id": "a4b5c6d7-e8f9-4a0b-9c1d-2e3f4a5b6c7d", "status": "queued"}
```

**Xem tác vụ và báo cáo** – `GET /v1/research/{job_id}`
```json
// 200
{"job_id": "a4b5c6d7-...", "question": "NIST SP 800-53 yêu cầu gì về quản lý tài khoản người dùng?",
 "status": "succeeded",
 "steps": [{"name": "retrieve", "status": "done", "duration_ms": 95.1},
           {"name": "write", "status": "done", "duration_ms": 2841.7},
           {"name": "verify_citations", "status": "done", "duration_ms": 3.2}],
 "report_markdown": "## Tóm tắt\n\nTổ chức phải xác định các loại tài khoản được phép [1]...",
 "citations": [{"marker": "[1]", "document_id": "77c1a9e4-...", "chunk_id": "c9e0f1a2-...",
                "filename": "NIST.SP.800-53r5.pdf", "page": 18, "section": null}],
 "error": null, "created_at": "2026-11-20T09:15:00Z", "updated_at": "2026-11-20T09:15:41Z"}
```

Báo cáo chứa marker `[n]`. Với PDF, `section` là `null` vì parser tách theo trang. Với Markdown, `section` chứa đường dẫn heading hierarchy được parser bảo toàn. Frontend dùng `citations` để hiển thị trích dẫn dạng `[tên tài liệu, trang/mục]` như FR-05 yêu cầu, và gọi `GET /v1/chunks/{chunk_id}` khi người dùng bấm vào.

## 6. Data model

### 6.1 Database ERD

ERD viết bằng Mermaid để sửa cùng PR với migration. Ảnh v0 [`diagrams/ERD.drawio.png`](diagrams/ERD.drawio.png) giữ lại để đối chiếu; ERD hiện tại phản ánh các cột được bổ sung sau đó, gồm `documents.attempts`, `documents.processing_ms` và `documents.steps`.

```mermaid
erDiagram
    USERS ||--o{ COLLECTIONS : "owner_id"
    USERS ||--o{ DOCUMENTS : "owner_id"
    USERS ||--o{ RESEARCH_JOBS : "owner_id"
    COLLECTIONS ||--o{ DOCUMENTS : "collection_id"
    COLLECTIONS ||--o{ RESEARCH_JOBS : "collection_id"
    DOCUMENTS ||--o{ CHUNKS : "document_id"
    RESEARCH_JOBS }o..o{ CHUNKS : "citations[].chunk_id (JSON, không FK)"

    USERS {
        uuid id PK
        string email UK
        string password_hash
    }
    COLLECTIONS {
        uuid id PK
        uuid owner_id FK
        string name
        string description
    }
    DOCUMENTS {
        uuid id PK
        uuid owner_id FK
        uuid collection_id FK
        string filename
        string sha256 "unique cùng collection_id"
        string storage_path
        enum status
        int attempts
        int processing_ms
        json steps
        text error
    }
    CHUNKS {
        uuid id PK
        uuid document_id FK
        int ordinal
        text text
        int page
        string section
        vector embedding "vector(384)"
    }
    RESEARCH_JOBS {
        uuid id PK
        uuid owner_id FK
        uuid collection_id FK
        text question
        enum status
        int attempts
        timestamptz started_at
        timestamptz finished_at
        int processing_ms
        json steps
        text report_markdown
        json citations
        text error
    }
```

*Ghi chú:* quan hệ "trích dẫn" (M–M giữa RESEARCH_JOBS và CHUNKS) là quan hệ logic. Nó được lưu trong cột JSON `research_jobs.citations`, **không có bảng trung gian và không có khóa ngoại** (xem Mục 6.3).

Chi tiết cột (khớp `backend/app/models/`). Mọi bảng đều có `id` (uuid, khóa chính); bảng trừ `chunks` còn có `created_at`, `updated_at` (timestamptz).

| Thực thể | Khóa ngoại | Cột chính và ràng buộc |
|---|---|---|
| USERS | không | `email` (unique, ≤ 320), `password_hash` (bcrypt) |
| COLLECTIONS | `owner_id` → users | `name` (≤ 200), `description` (≤ 1000, null được) |
| DOCUMENTS | `owner_id` → users, `collection_id` → collections | `filename`, `content_type`, `size_bytes`, `sha256`, `storage_path`, `status` (queued/processing/ready/failed), `attempts` (số lượt worker đã nhận, migration `0002`), `processing_ms` (thời gian worker xử lý, tính bằng ms, cộng dồn qua các attempts), `steps` (JSON chứa metrics của attempt gần nhất: `name`, `status`, `duration_ms`), `error`; unique `(collection_id, sha256)` |
| `CHUNKS` | `document_id` → documents | `ordinal`, `text`, `page` (số trang PDF, bắt đầu từ 1; null với Markdown), `section` (heading hierarchy của Markdown; null khi không có heading hoặc với PDF), `embedding` vector(384) |
| RESEARCH_JOBS | `owner_id` → users, `collection_id` → collections | `question`, `status` (queued/running/succeeded/failed/cancelled), `attempts`, `started_at`, `finished_at`, `processing_ms` (Mục 6.4), `steps` JSON, `report_markdown`, `citations` JSON, `error` |

### 6.2 Quan hệ giữa các thực thể

| Quan hệ | Kiểu | Khi xóa thực thể cha | Ý nghĩa |
|---|---|---|---|
| USERS → COLLECTIONS | 1–N (`owner_id`) | CASCADE | Mỗi bộ sưu tập thuộc đúng một người dùng |
| USERS → DOCUMENTS | 1–N (`owner_id`) | CASCADE | `owner_id` lặp lại trên document để kiểm quyền không cần join |
| USERS → RESEARCH_JOBS | 1–N (`owner_id`) | CASCADE | Tác vụ và báo cáo thuộc người tạo |
| COLLECTIONS → DOCUMENTS | 1–N | CASCADE | Một tài liệu thuộc **đúng một** bộ sưu tập |
| COLLECTIONS → RESEARCH_JOBS | 1–N | CASCADE | Xóa bộ sưu tập thì xóa luôn tác vụ và báo cáo của nó |
| DOCUMENTS → CHUNKS | 1–N | CASCADE | Chunk là đơn vị truy xuất và trích dẫn, giữ `page` / `section` |
| RESEARCH_JOBS → CHUNKS | qua JSON `citations[].chunk_id` | không có FK | Trích dẫn trỏ tới chunk, nhưng không có ràng buộc trong DB (xem 6.3) |

**Kiểm tra quyền:** ba thực thể gốc (`collections`, `documents`, `research_jobs`) đều có `owner_id`. Truy vấn luôn lọc `owner_id = user hiện tại`. `chunks` không có `owner_id` nên được kiểm tra qua join tới `documents`. Truy xuất vector trong worker cũng join `documents` để lọc theo `collection_id` của tác vụ.

### 6.3 Lý do chọn mô hình đơn giản và hệ quả

Nhóm chọn lưu tiến trình (`steps`), báo cáo (`report_markdown`) và trích dẫn (`citations`) **ngay trong `research_jobs`**, dạng JSON và text, thay vì tách thành nhiều bảng.
- **Lợi:** ít bảng và migration. Mỗi tác vụ chỉ có một báo cáo nên không cần bảng riêng. `GET /v1/research/{job_id}` trả mọi thứ trong một lần đọc.
- **Hệ quả cần biết:**
  - Không có FK từ trích dẫn tới chunk. Nếu tài liệu bị xóa, `chunk_id` trong `citations` trỏ tới chunk không còn tồn tại, nên `GET /v1/chunks/{id}` trả 404.
  - Lấy mẫu trích dẫn cho NFR-01 phải đọc JSON (vẫn làm được bằng Python hoặc `jsonb_array_elements`).
  - Nếu sau này cần truy vấn nhiều trên trích dẫn hoặc bước, có thể tách bảng bằng một migration. Sprint 2 chưa cần.

### 6.4 Vòng đời dữ liệu

- **Tải lại cùng file:** unique `(collection_id, sha256)` ngăn bản trùng. API trả document đã có.
- **Xử lý lại tài liệu:** worker chỉ nhận document đang `queued`, nên document `ready` không bị xử lý lại. Khi ghi kết quả, worker xóa chunk cũ của document rồi ghi chunk mới và `ready` trong cùng một transaction, nên một lượt retry không để lại chunk trùng hay trạng thái nửa vời.
- **Xóa bộ sưu tập** (`DELETE /v1/collections/{collection_id}`, ERA-56): API làm theo thứ tự khóa dòng → lấy danh sách file → xóa → commit → xóa file. Chưa có endpoint xóa từng tài liệu.
  - **Khóa dòng collection** (`SELECT … FOR UPDATE`, lọc `owner_id`; không phải chủ sở hữu thì 404). Upload chen ngang vì vậy chỉ có hai khả năng: đã commit trước, nên file của nó nằm trong danh sách cần xóa; hoặc phải chờ, rồi vi phạm khóa ngoại và nhận 404, file tạm được dọn. Không có file nào bị bỏ sót trên đĩa.
  - **Xóa dữ liệu:** lấy `storage_path` của các document, rồi xóa collection. CASCADE xóa documents, chunks và research_jobs của nó; trích dẫn cũ trỏ tới chunk đã xóa nhận 404 (Mục 6.3).
  - **Xóa file upload sau khi commit:** nếu transaction lỗi và rollback thì file vẫn còn, dữ liệu không mất. File đã mất sẵn hoặc xóa lỗi thì bỏ qua (`cleanup_file`), request vẫn trả 204.
  - **Job đang chạy hoặc còn trong hàng đợi:** worker ingestion không tìm thấy document thì ném `LookupError` (lỗi vĩnh viễn, không retry); worker research thấy job không còn thì dừng mà không ghi gì (Mục 4.2).
- **Migration:** Alembic (`backend/migrations/`). `0001_initial_schema` bật extension `vector` và tạo 5 bảng trên. `0002_document_attempts` thêm `documents.attempts` (dòng cũ nhận giá trị 0). `0003_research_job_timing` thêm `started_at`, `finished_at` (dòng cũ để null) và `processing_ms` (dòng cũ nhận 0) cho `research_jobs`; downgrade bỏ 3 cột này. `0004_document_ingestion_metrics` (ERA-83B, PR #221) thêm `documents.processing_ms` (integer, NOT NULL, mặc định 0) và `documents.steps` (JSON, NOT NULL, mặc định `[]`). Các dòng document đã tồn tại nhận giá trị mặc định; migration bỏ server default sau khi thêm cột. Downgrade bỏ hai cột metrics ingestion. API chạy `alembic upgrade head` khi khởi động. Số chiều vector (384) phải khớp `EMBEDDING_DIM` và model embedding.
- **Index vector:** chưa có. Theo ADR-0009, ở quy mô 50–100 tài liệu nhóm dùng tìm kiếm chính xác (quét tuần tự), vừa đủ nhanh vừa làm mốc so sánh cho đánh giá. Chỉ thêm index xấp xỉ (HNSW) khi đo thấy độ trễ truy xuất không đạt NFR-03.
- **Mốc thời gian của research job (ERA-81, migration `0003`):** 3 cột `started_at`, `finished_at` (timestamptz, cho phép null) và `processing_ms` (int, mặc định 0). Không dùng `updated_at` để đo NFR-03 vì cột này đổi ở mọi lần ghi `steps`, và reconciler còn dùng nó để giữ chỗ (Mục 4.5). Dòng có từ trước migration để null/0, không suy ra từ `updated_at`.
  - `started_at`: worker ghi ở lần claim **đầu tiên**. Retry của RQ, reconciler đưa job về `queued` và chạy lại thủ công (FR-10) đều không ghi đè.
  - `finished_at`: ghi khi job vào trạng thái cuối, cùng câu lệnh có điều kiện với trạng thái đó: worker ghi `succeeded`/`failed` (kể cả lúc claim thấy hết lượt), reconciler ghi khi chuyển job treo sang `failed`, **API** ghi khi `cancel`. `retry` thủ công xóa `finished_at` khi đưa job về `queued`. Reconciler đưa job `running` bị treo về `queued` thì không đụng tới.
  - `processing_ms`: mỗi attempt worker đo thời gian chạy của mình (đồng hồ monotonic, từ lúc claim) và cộng dồn vào cột này trong cùng câu lệnh ghi kết quả của attempt (`succeeded`, `failed` hoặc `queued` chờ retry). Attempt bị hủy, bị attempt mới thay thế hoặc worker chết giữa chừng **không được cộng**, vì worker không ghi gì sau khi dừng (Mục 4.2) và reconciler không biết attempt đó chạy bao lâu, nên giá trị này là cận dưới. Chạy lại thủ công giữ `processing_ms`.
  - Công thức cho NFR-03: chờ hàng đợi = `started_at − created_at`; tổng thời gian = `finished_at − created_at`; thời gian worker thực sự xử lý = `processing_ms`; `finished_at − started_at − processing_ms` xấp xỉ thời gian chờ giữa các lần retry RQ (10/30 s). Job đã chạy lại thủ công có `finished_at − created_at` gồm cả lúc nằm `failed` chờ người dùng, nên báo cáo NFR-03 chỉ tính job chưa retry thủ công (harness `eval/` không retry thủ công). Thời gian từng bước vẫn nằm trong `steps[].duration_ms`.
  - `ResearchOut` (`GET /v1/research`, `GET /v1/research/{job_id}`, `cancel`) trả cả 3 trường; `openapi.yaml` đổi theo.
- **Metrics ingestion document (ERA-83B, migration `0004`):**
  - `processing_ms`: tổng thời gian worker thực sự xử lý document, tính bằng mili-giây. Mỗi attempt được ghi nhận thành công hoặc thất bại sẽ cộng thời gian xử lý vào giá trị hiện tại. Thời gian chờ trong hàng đợi không được tính.
  - `steps`: danh sách metrics của attempt gần nhất. Mỗi phần tử gồm `name` (`parse`, `chunk`, `embed`, `persist`), `status` (`completed` hoặc `failed`) và `duration_ms`. Khi attempt mới được ghi nhận, danh sách được thay bằng metrics của attempt mới, không giữ lịch sử các attempt trước.
  - Worker ghi `processing_ms` và `steps` khi lưu kết quả thành công hoặc khi ghi nhận lỗi. Nếu worker chết đột ngột trước khi ghi kết quả, thời gian của attempt đó không được cộng vào `processing_ms`.
## 7. Phương án thay thế đã cân nhắc

| Phương án | Lý do không chọn |
|---|---|
| Chạy nghiên cứu **đồng bộ** trong request API | Request kéo dài tới 3 phút vượt timeout và không đạt p95 300 ms. Worker chết là mất tác vụ (NFR-04). |
| **Vector DB riêng** (Qdrant, Chroma) | Thêm một service phải vận hành. Mất transaction chung giữa `documents` và vector. Quy mô 50–100 tài liệu thì pgvector đủ. |
| **Celery hoặc arq** thay RQ | Đã so sánh trong [ADR-0002](adr/0002-job-queue.md): RQ đơn giản nhất cho nhóm trong 4 tuần. |
| **Tách nhiều bảng** cho bước, báo cáo, trích dẫn | Chặt chẽ hơn nhưng nhiều việc hơn. Chưa cần ở Sprint 2 (Mục 6.3). |
| **Một worker** cho cả hai hàng đợi | Tài liệu mới phải chờ khi một tác vụ nghiên cứu chạy khoảng 3 phút, ảnh hưởng trực tiếp NFR-03 (PDF 100 trang ≤ 2 phút; p95 tác vụ nghiên cứu tính cả thời gian chờ trong hàng đợi). Tách hai service gần như không tốn thêm: cùng image, mỗi service nghe một queue. |

## 8. Kiểm thử và đánh giá (mức Sprint 2)

Bảng dưới đây ghi nhận trạng thái kiểm thử trên `main` tại ngày 01/12/2026. Những kiểm thử hoặc benchmark được bổ sung trong các PR chưa merge không được tính vào số liệu của `main`. Test case chi tiết sẽ nằm trong Test Plan (Sprint 3). Test integration chạy với PostgreSQL và Redis thật trong CI, với `LLM_PROVIDER=mock`. Hiện có 349 test backend pass, 1 test bỏ qua (gọi Gemini thật, chỉ chạy khi đặt `ERA_RUN_GEMINI_TESTS=1`).

| Yêu cầu | Cách kiểm chứng | Loại | Trạng thái và vị trí trong repo |
|---|---|---|---|
| FR-01 | Băm/kiểm mật khẩu, JWT hết hạn. Đăng ký trùng email trả 409. Gọi API không token, token sai, hết hạn hoặc của user đã xóa trả 401 | unit + integration | Đã có: `tests/unit/test_security.py`, `tests/integration/test_auth_api.py` |
| FR-02 | Upload PDF, DOCX và Markdown; kiểm tra file rỗng, hỏng, sai MIME, sai cấu trúc hoặc lớn hơn 20 MB. Worker parse, chunk, embedding và lưu vector vào pgvector; document chỉ chuyển `ready` sau khi hoàn thành toàn bộ pipeline. | unit + integration | PDF: đã có trên main. Markdown: được triển khai và kiểm thử trong PR ERA-60A, gồm heading hierarchy, bỏ qua heading trong code fence, metadata qua chunking và process_file. DOCX: API tiếp nhận file ở S3-04 nhưng worker chưa hỗ trợ parsing trong phạm vi ERA-60A; trước khi ERA-60B (#151) merge, document DOCX sẽ chuyển sang `failed`. |
| FR-03, FR-04 | `POST /v1/research` trả 202 + `job_id`, kể cả khi Redis lỗi. Polling thấy `queued → running → succeeded` và `steps` tăng dần | unit + integration | Đã có: `test_research_api.py`, `test_research_worker.py`, `test_pipeline_runner.py`, `test_research_pipeline.py` |
| FR-05 | Báo cáo có đủ Tóm tắt / Các phát hiện / Kết luận. Mọi `citations[].chunk_id` nằm trong nguồn đã truy xuất từ bộ sưu tập của tác vụ | unit + integration | Đã có: `tests/unit/test_citations.py`, `test_hybrid_retrieval.py`, `test_research_worker.py` |
| FR-06 | Đăng ký/đăng nhập → tạo collection → tải PDF → ready → research → báo cáo → mở đúng đoạn nguồn | E2E (Playwright) | ERA-52 Part B (#131): `e2e/tests/smoke.spec.ts` chạy Chromium với Docker API/DB/Redis, E5 thật và mock LLM; nguồn bắt buộc HTTP 200, không skip/fixme. `era-e2e.yml` chạy trên PR liên quan, push main, manual và schedule; `changes` bỏ qua project khác. HTML/JSON report, ảnh và trace khi lỗi được lưu artifact. Cách ly tài khoản A/B thuộc ERA-71 follow-up |
| FR-07 | 13 route cần đăng nhập × 9 kiểu token sai. User B gọi các endpoint với `id` của user A và nhận 404 | integration | Đã có (ERA-35): `tests/integration/test_ownership.py`; `GET /v1/chunks` có thêm `tests/integration/test_chunks_api.py` (ERA-56)  ERA-71 mở rộng golden path `e2e/tests/smoke.spec.ts`: đăng nhập B không thấy collection/report A; job/document/chunk của A trả 404, không lộ nội dung; không ingest/research thêm lần hai |
| FR-08 | `GET /v1/research` chỉ trả tác vụ của người gọi, phân trang đúng `total`, thứ tự ổn định khi trùng `created_at`, tìm theo câu hỏi không phân biệt hoa thường, `%`/`_` theo nghĩa đen | integration + frontend | Đã có (S3-02): `tests/integration/test_research_history_api.py`; ERA-69 (#159) thêm `/history`, `frontend/src/pages/HistoryPage.test.tsx`: search/pagination trên URL, Back khôi phục trang cũ, empty/error, ownership, phục hồi khi trang bị xóa |
| FR-09 | Xuất báo cáo thành công ra Markdown/PDF, gồm câu hỏi, nội dung và nguồn khi có | frontend + kiểm tay | ERA-70 (#160): `frontend/src/components/ReportExport.test.tsx`; kiểm PDF nhiều trang có tiếng Việt/15–30 nguồn và báo cáo không nguồn trên Chromium; ẩn UI/lỗi khi in. Dùng afterprint để khôi phục tên file ở trình duyệt in bất đồng bộ |
| FR-10 | Hủy job `queued`/`running`; worker đang chạy không ghi đè `cancelled`. Retry job `failed` (kể cả đã hết lượt) chạy lại qua RQ thật. Hủy job đã kết thúc hoặc retry job không `failed` trả 409. Retry lặp hoặc đồng thời chỉ enqueue một lần. User khác nhận 404 | integration + frontend | Đã có (S3-03): `tests/integration/test_research_cancel_retry_api.py`, hai test `test_api_*` trong `test_research_worker.py`; ERA-69 job-control UI: `frontend/src/components/JobActions.test.tsx`, xác nhận hủy, ngăn POST trùng, retry/polling và refresh khi 404/409; chỉ hiện Worker time khi có finished_at |
| NFR-01 | Lấy mẫu ≥ 50 trích dẫn theo từng lần xuất hiện trong report, chấm tay, mục tiêu ≥ 90% đúng | thủ công | ERA-66B2b xuất `citations.csv` gồm nhận định và đoạn nguồn để lấy mẫu. Kết quả chấm tay thuộc ERA-67. |
| NFR-02 | 30 câu hỏi có ý chính tham chiếu, LLM-as-judge, 10 mẫu chấm tay, mục tiêu ≥ 70% | eval | ERA-66A thu report qua Research API và lưu checkpoint. ERA-66B1 chấm độ bao phủ bằng Judge, xác minh đoạn trích và hỗ trợ resume riêng cho pha chấm. `make eval` chạy mock offline, `make eval-live` gọi Research API và Judge thật. Kiểm thử trong `test_eval_runner.py`, `test_eval_judge.py` và `test_eval_harness_api.py`. Kết luận NFR-02 chờ đối chiếu thủ công ở ERA-67. |
| NFR-03 | Locust cho p95 API. p95 thời gian tác vụ `finished_at − created_at`, tách riêng thời gian chờ hàng đợi và thời gian xử lý (Mục 6.4). Đo PDF 100 trang qua thời gian từng bước `parse`, `chunk`, `embed`, `persist`; kiểm tra metrics được lưu vào `documents.processing_ms` và `documents.steps[].duration_ms` (Mục 6.4). | performance | **Đã đo một phần (ERA-62):** benchmark ingestion PDF 100 trang: Local E5 **34,1 s (đạt ≤ 120 s)**; Gemini **304,6 s (không đạt)** với application-level limiter 80 texts/phút. Kết quả và cách tái lập: [README benchmark](../eval/benchmarks/ingestion/README.md). **Mốc thời gian research job (ERA-81):** `started_at`, `finished_at`, `processing_ms` đã ghi và có test (`test_research_worker.py`, `test_reconciler.py`, `test_research_cancel_retry_api.py`, `test_migrations.py`). ERA-72 thêm `backend/loadtest/api.py`: đo 3 GET đã đăng nhập; gate mỗi endpoint ≥20 mẫu, không lỗi và p95 ≤300 ms. JSON ghi số mẫu/lỗi/p95, môi trường và cấu hình; chưa có bằng chứng p95 backend thật. Research load tại `backend/loadtest/research.py` ghi tổng `finished_at − created_at`, queue wait và `processing_ms`; gate ≥20 job thành công, p95 ≤180 s và HTTP p95 ≤300 ms, không lỗi; từ chối report thiếu citation/thiếu 5 bước. Số đo backend thật vẫn cần đính kèm artifact; ingestion giữ benchmark ERA-62. **Lưu ý (ERA-64B):** luồng mặc định nay gọi LLM 3 lần tuần tự (mỗi lần timeout 45 s), nên p95 research job cần đo lại sau PR này. ERA-83B (PR #221, chưa merge tại mốc thống kê `main`): bổ sung persistence của `documents.processing_ms` (cộng dồn qua các attempts) và `documents.steps[].duration_ms` cho bốn bước parse/chunk/embed/persist. Kiểm thử trong `tests/integration/test_ingestion_retry.py` và `tests/integration/test_ingestion_smoke.py`. |
 
| NFR-04 | Tải cùng file hai lần ra cùng `id`. Lỗi tạm thời 2 lần thì lần 3 thành công, lỗi lần 3 thì `failed`. Worker chết giữa tác vụ thì reconciler phục hồi | integration | Đã có: `test_reconciler.py` (gồm test với worker RQ thật), `test_ingestion_retry.py`, `test_research_worker.py`, test tải trùng trong `test_collections_documents_api.py` |
| NFR-05 | Như FR-01, FR-07 và các kiểm tra file của FR-02. Mỗi route cần đăng nhập phải có test truy cập chéo (`test_every_protected_route_has_a_cross_user_test`) | integration | Đã có (xem các dòng trên). Bằng chứng NFR-04 và NFR-05 tổng hợp kèm kết quả chạy ở `eval/reports/ERA-68-reliability-authorization.md` (chạy lại bằng `make verify-nfr`), gồm retry qua RQ thật và phục hồi worker cho cả ingestion lẫn research. Rà soát bảo mật ERA-82 (rate limit, thông báo lỗi ingestion an toàn, cấu hình JWT khi prod, lọc `X-Request-ID`, CORS): `docs/SECURITY_CHECKLIST.md`, `test_rate_limit.py`, `test_ingestion_retry.py`, `test_security.py`, `test_health_and_contract.py` |
| NFR-06 | Log của một tác vụ có `request_id` và `job_id`, được reset sau mỗi job. `research_jobs.steps` và `documents.steps` lưu `duration_ms` cho từng bước, với status theo đúng loại tác vụ. Có endpoint vận hành tổng hợp trạng thái job, thời gian từng bước và tỷ lệ lỗi cho cả Research và Ingestion. | integration | Đã có cho research: `test_research_worker.py`; ingestion: `test_ingestion_smoke.py` kiểm tra request ID đi từ upload qua RQ metadata đến worker JSON logs, đồng thời xác nhận context được reset sau mỗi job. Job do reconciler enqueue không có `request_id` (Mục 4.5). ERA-83B (PR #221): kiểm tra metrics ingestion được lưu khi attempt thành công, thất bại và retry qua `tests/integration/test_ingestion_smoke.py` và `tests/integration/test_ingestion_retry.py`. ERA-83C (PR #228): `GET /v1/ops/metrics` tổng hợp status counts, step duration (count, average, P95) và terminal error rate cho Research và Ingestion; bảo vệ bằng `X-Ops-Token` và `OPS_API_TOKEN`. Integration tests trong `tests/integration/test_ops_metrics_api.py` kiểm tra authentication, missing configuration, status counts, step durations, error rates, empty database và OpenAPI contract; `tests/integration/test_ownership.py` kiểm tra riêng JWT-protected routes và API-key-protected ops route. |
| NFR-07 | CI kiểm ruff, test backend, OpenAPI, ESLint/tsc/Vitest/build và Conventional Commits | CI | ERA-71 coverage (#161): `fail_under = 70` trong pyproject; pytest-cov chặn dưới 70%. CI unit + integration ở run `47157653502` đạt 93,68% (số đo tại run đó; xác nhận lại mỗi commit). `make test` chỉ chạy unit nên coverage local có thể thấp hơn CI, nhưng cùng áp ngưỡng 70% |
| NFR-08 | CI build image, `docker compose up --wait`, chạy smoke test đầu-cuối: đăng ký → tải PDF → `ready` (E5 thật trên CPU) → nghiên cứu (mock LLM) → báo cáo có trích dẫn | CI | Đã có (ERA-52): job `docker` trong `era-backend-ci.yml`, `scripts/smoke_stack.py` |

## 9. Vận hành

- **Đo tải thủ công (ERA-72):** workflow `.github/workflows/era-load.yml` dựng stack Docker riêng, E5/DB/Redis thật và mock LLM; thời lượng API/research chọn 5 hoặc 10 phút, tối thiểu 20 mẫu và không lỗi mới qua gate. Lưu JSON/CSV/HTML/log 14 ngày; hướng dẫn ở `LOAD_TESTING.md`. Merge research scenario trước workflow; kết quả mock không thay số đo Gemini/production hoặc chất lượng report.

- **Khởi chạy:** `make up` (tức `docker compose up -d --build`) gồm `postgres`, `redis` (bật AOF), `api` (:8000), `worker-ingestion`, `worker-research`, `frontend` (:5173). API tự chạy `alembic upgrade head` khi khởi động; hai worker chờ `api` healthy rồi mới chạy, để chắc migration đã xong. Máy có GPU NVIDIA thêm `-f docker-compose.cuda.yml` để worker dùng PyTorch bản CUDA. Lần chạy đầu, worker tải model E5 vào volume `hf_cache`.
- **Cấu hình:** biến môi trường trong `.env` (mẫu ở `.env.example`), `docker-compose.yml` ghi đè host của DB và Redis.
  - Hệ thống: `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET`, `JWT_EXPIRE_MINUTES=60`, `MAX_UPLOAD_MB=20`, `JOB_MAX_RETRIES=2`. `APP_ENV=prod` từ chối khởi động nếu `JWT_SECRET` ngắn hơn 32 byte hoặc còn chứa `change-me`; `JWT_ALGORITHM` chỉ nhận `HS256`/`HS384`/`HS512`.
  - Giới hạn tần suất: `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_AUTH_PER_MINUTE=10`, `RATE_LIMIT_WRITE_PER_MINUTE=60` (Mục 5, mã 429).
  - Operational metrics (ERA-83C): `OPS_API_TOKEN` là secret riêng để bảo vệ `GET /v1/ops/metrics` qua header `X-Ops-Token`. Tạo token ngẫu nhiên bằng `python -c "import secrets; print(secrets.token_urlsafe(32))"` và lưu trong `.env`. `.env.example` để giá trị trống; khi chưa cấu hình token, endpoint trả HTTP 503.
  - LLM: `LLM_PROVIDER` (mặc định `mock`, nên CI không cần secret), `LLM_MODEL`, `LLM_TIMEOUT_SECONDS=45`, `LLM_MAX_RETRIES=1`, `GEMINI_API_KEY`. `LLM_BASE_URL` và `LLM_API_KEY` để dành cho provider khác Gemini sau này.
  - Embedding: `EMBEDDING_PROVIDER=local`, `LOCAL_EMBEDDING_MODEL`, `EMBEDDING_MODEL` (chỉ cho `gemini`), `EMBEDDING_DIM=384`, `EMBEDDING_MAX_TEXTS_PER_MINUTE=80`.
  - Chia đoạn và truy xuất: `CHUNK_STRATEGY=advanced`, `CHUNK_SIZE=1000`, `CHUNK_OVERLAP=150`, `RETRIEVAL_TOP_K=5`, `RETRIEVAL_CANDIDATE_K=20`, `RETRIEVAL_RRF_K=60`.
  - Research evidence (ERA-61B): `RESEARCH_MAX_EVIDENCE=10` (mặc định, tối thiểu 5). Đây là số chunks tối đa sau khi aggregation và global ranking, trước khi đưa vào prompt của LLM. Giá trị tối thiểu là 5 để bảo đảm có đủ slot giữ các chunk top-1 khác nhau của tối đa 5 câu hỏi con theo thiết kế `plan` trong ADR-0010. `Settings` kiểm tra ràng buộc này khi khởi tạo; cấu hình nhỏ hơn 5 khiến ứng dụng không khởi động thay vì để research job thất bại lúc chạy.
- **Gọi Gemini:** `GEMINI_API_KEY` (chỉ nằm trong `.env`) chỉ cần khi `LLM_PROVIDER=gemini` hoặc `EMBEDDING_PROVIDER=gemini`. LLM adapter ở `workers/llm/` (ERA-43). Model `gemini-3.5-flash-lite` qua Gemini API Free Tier theo ADR-0003 (Accepted). Pipeline 5 bước gọi model tối đa ba lần mỗi lượt (`plan`, `extract`, `write`; chỉ một lần ở `plan` khi retrieval rỗng).

- **Logging:** log JSON gồm `ts`, `level`, `logger`, `msg`, `request_id`, `job_id`, `step`, `duration_ms`. API gắn `request_id` cho mỗi request. Cả ingestion và research worker khôi phục `request_id` từ RQ metadata khi có, đồng thời gắn `job_id` qua contextvars. Hai context được reset sau mỗi job (Mục 4.3). Job do reconciler enqueue không có `request_id` (Mục 4.5).
- **Health:** `GET /health` trả `{status, version}`, dùng cho healthcheck của container `api`. Healthcheck của worker kiểm có worker RQ nào đăng ký đúng hàng đợi trong Redis hay không. Cách này chậm phát hiện worker bị kill đột ngột (bản ghi worker trong Redis còn tới khi hết hạn), nên chỉ dùng để biết worker đã khởi động.

## 10. Bảo mật và quyền riêng tư

- Mật khẩu băm bằng **bcrypt**. JWT HS256 ký bằng `JWT_SECRET` (từ `.env`), hết hạn sau 60 phút. `docker-compose.yml` có giá trị dự phòng cho `JWT_SECRET` để chạy thử trên máy dev; giá trị này công khai trong repo, nên mọi môi trường khác phải đặt secret riêng trong `.env`.
- Frontend lưu token trong `localStorage` và gửi qua header `Authorization`.
- Đăng nhập sai email hay sai mật khẩu đều trả cùng một lỗi 401.
- Mọi truy vấn lọc theo `owner_id`. Dữ liệu của người khác trả 404.
- File: nhận PDF, DOCX, Markdown, tối đa 20 MB. API kiểm đuôi, MIME hợp với đuôi và nội dung thật. PDF: chữ ký `%PDF-`, mở thử, không mã hóa. DOCX: gói ZIP có phần Word, khai báo đúng loại tài liệu Word (file có macro bị từ chối). API kiểm tra cấu trúc và tổng dung lượng giải nén của các ZIP entries, từ chối file vượt quá **200 MiB** bằng HTTP 415. Ingestion worker tiếp tục kiểm tra tổng `file_size` của các ZIP entries và từ chối archive vượt cùng giới hạn trước khi gọi `python-docx`, nhằm hạn chế ZIP bomb. Cả hai sử dụng chung hằng số `MAX_DOCX_UNCOMPRESSED_BYTES` trong `backend/app/core/limits.py`, bảo đảm chính sách kiểm tra nhất quán giữa API và worker. Markdown: UTF-8, không có byte NUL, không rỗng. MIME `application/octet-stream` chỉ được chấp nhận cho DOCX và Markdown, vì nội dung luôn được kiểm sau đó. Tên file gốc được làm sạch (bỏ đường dẫn, ký tự điều khiển) trước khi lưu vào DB; file trên đĩa luôn mang tên `{document_id}` kèm đuôi `.pdf` / `.docx` / `.md` do hệ thống sinh, nên không thể ghi ra ngoài thư mục uploads.
 MIME `application/octet-stream` chỉ được chấp nhận cho DOCX và Markdown, vì nội dung luôn được kiểm sau đó. Tên file gốc được làm sạch (bỏ đường dẫn, ký tự điều khiển) trước khi lưu vào DB; file trên đĩa luôn mang tên `{document_id}` kèm đuôi `.pdf` / `.docx` / `.md` do hệ thống sinh, nên không thể ghi ra ngoài thư mục uploads.
- Research worker kiểm lại quyền sở hữu collection trước khi truy xuất, không chỉ dựa vào kiểm tra ở API.
- Chỉ dùng tài liệu công khai hoặc dữ liệu giả lập. Không commit `.env`.

## 11. Rủi ro và câu hỏi còn mở

| # | Nội dung | Ghi chú / đề xuất | Ai quyết |
|---|---|---|---|
| Q1 | Thêm trạng thái `cancelled` (ngoài 4 trạng thái của FR-04)? | **Đã chốt (20/11/2026):** mentor đồng ý giữ `cancelled` tách khỏi `failed`. Khác biệt chỉ ở giao diện và thống kê | Mentor ✓ |
| Q2 | Model embedding | **Đã chốt (ADR-0004 Accepted, 01/12/2026):** mặc định `local` (`intfloat/multilingual-e5-small`), `gemini` (`gemini-embedding-2`) là phương án thay thế để so sánh. Cả hai 384 chiều, giữ schema `vector(384)`. `docker-compose.yml` và `.env.example` đã đặt `local`; mặc định trong `config.py` đổi sang `local` ở ERA-11 (đang mở) | Mentor ✓ |
| Q3 | LLM | **Đã chốt (ADR-0003 Accepted, ERA-12):** `gemini-3.5-flash-lite` qua Gemini API Free Tier cho Sprint 2–3; CI và test dùng `LLM_PROVIDER=mock`. Cấu hình ở Mục 9 | Mentor ✓ |
| R1 | Một worker xử lý tuần tự làm tài liệu mới phải chờ tác vụ nghiên cứu | **Đã xử lý:** `docker-compose.yml` có 2 service `worker-ingestion` và `worker-research` (Mục 3.1) | R4 ✓ |
| R2 | Worker chết giữa chừng, hoặc API chết sau khi ghi DB mà chưa enqueue: job bị kẹt | **Đã xử lý (ERA-55):** reconciler ở Mục 4.5, có test với worker RQ thật | R1 ✓ |
| R3 | Requirement 9.5 yêu cầu phân trang và định dạng lỗi thống nhất | **Đã xử lý (ERA-8):** Mục 5.3, 5.4; frontend đã đọc `body.error` (ERA-49) | R1 + R4 ✓ |
| R4 | Image backend không cài nhóm `embeddings` (sentence-transformers) nên không chạy được provider `local` trong Docker | **Đã xử lý (ERA-52):** target `worker` cài PyTorch và `.[embeddings]`, CI chạy smoke test với E5 thật (Mục 3.1, 8) | R4 ✓ |
| R5 | Trích dẫn không mở được đoạn nguồn hoặc trỏ tới tài liệu đã xóa | **Đã xử lý (ERA-56 và ERA-52 Part B #131):** API đọc chunk có kiểm quyền; SourcesPanel đọc nội dung thật, bỏ nhánh 501 và hiển thị "This source is no longer available." khi 404, giữ metadata. Có unit test 404/503 và golden path yêu cầu 200 | R1 ✓, R4 ✓ |
| R6 | Coverage không có gate nên có thể tụt dưới NFR-07 mà CI vẫn xanh | **Đã xử lý (ERA-71 #161):** `fail_under = 70`; CI kiểm unit + integration. Run `47157653502` đo 93,68%; mỗi commit phải có kết quả CI riêng | R4 ✓ |
| R7 | Ingestion từng lưu `error` dạng `Tên lỗi: nội dung` từ nguyên văn exception (lộ đường dẫn file trên server, thông báo nội bộ của thư viện). Log ingestion chưa được liên kết với request upload | **Đã xử lý:** ERA-82 (#226) chuẩn hóa thông báo lỗi ingestion, không lưu nguyên văn exception. ERA-83A (#219) bổ sung truyền `request_id` từ upload API qua RQ metadata đến worker và reset context sau mỗi job. Job do reconciler enqueue không có `request_id` vì không gắn với HTTP request ban đầu (Mục 4.3, 4.5). | R1 + R2 |
| R8 | Pipeline Sprint 2 chưa có `plan` và `extract`, nên câu hỏi phức tạp chỉ được truy xuất một lần với câu hỏi gốc | **Đã xử lý phần pipeline (ERA-63, ERA-64):** bật mặc định 5 bước `plan → retrieve → extract → write → verify_citations`; còn đo trước và sau bằng `eval/` (NFR-02) | R3 |
| R9 | ADR-0007 đã Accepted nhưng bảng kết quả baseline vẫn ghi "Pending measurement", nên chưa có số liệu chứng minh hybrid tốt hơn dense hay BM25 đơn lẻ | **Sprint 3:** đo Source Hit@5 cho dense, BM25 và hybrid trên tập `eval/datasets/v0`, rồi cập nhật bảng trong ADR-0007 | R2 + R3 |
| R10 | `research_jobs` chưa có `started_at`, `finished_at`, nên chưa đo được NFR-03 tách thời gian chờ và thời gian xử lý | **Đã xong (ERA-81):** migration `0003` thêm `started_at`, `finished_at` và `processing_ms` (thời gian worker cộng qua các attempt); worker, reconciler, cancel/retry ghi theo Mục 6.4; `ResearchOut` và `openapi.yaml` có 3 trường. Còn lại: frontend cập nhật type | R1 + R4 |

**ADR** (trạng thái trên `main` ngày 01/12/2026, commit `fa38fd0`):

| ADR | Nội dung | Trạng thái | Dùng ở |
|---|---|---|---|
| [0001](adr/0001-record-architecture-decisions.md) | Ghi lại quyết định kiến trúc | Accepted, trên `main` | – |
| [0002](adr/0002-job-queue.md) | Hàng đợi Redis + RQ | Accepted, trên `main` | Mục 3, 4.1, 4.5 |
| [0003](adr/0003-llm-provider.md) | LLM provider (`gemini-3.5-flash-lite`) | Accepted, trên `main` (ERA-12) | Mục 4.2, 9, Q3 |
| [0004](adr/0004-embedding-model.md) | Model embedding | Accepted, trên `main` | Mục 3.1, Q2 |
| 0005 | Frontend framework | Mentor đã approve (ERA-53), chưa merge; trong file vẫn ghi Proposed | Mục 3.2 |
| 0006 | Cập nhật tiến trình: polling hay SSE | Chưa viết. Sprint 2 dùng polling (Mục 4) | Mục 4 |
| [0007](adr/0007-base-rag.md) | RAG baseline (chunking cấu hình được + hybrid retrieval) | Accepted, trên `main`; bảng kết quả còn chờ đo (R9) | Mục 3.2, 4.2 |
| [0009](adr/0009-use-postgresql-pgvector-for-vector-storage.md) | PostgreSQL + pgvector | Accepted, trên `main` | Mục 3, 6 |
| [0010](adr/0010-agent-design.md) | Thiết kế điều phối Research Agent | Accepted, trên `main` (ERA-46) | Mục 4.2 |


## 12. Review data model

Acceptance criteria của ERA-35: data model phải được cả nhóm review. Mỗi thành viên đọc Mục 3.2, 4, 6 rồi tick mục của mình trong checklist ở mô tả PR. So với v0, data model đã có thêm `documents.attempts`; v1 bổ sung `research_jobs.started_at`, `finished_at`, `processing_ms` và ERA-83B bổ sung `documents.processing_ms`, `documents.steps` (Mục 6.4). Các thay đổi này cần được review cùng data model.

- [x] **R1 – Backend & API:** bảng, khóa ngoại, quy tắc CASCADE, đủ trường cho các response ở Mục 5; đồng ý thêm `started_at`, `finished_at`
- [x] **R2 – Data & Retrieval:** `documents` (sha256, status, attempts, processing_ms, steps), `chunks` (page, section, vector 384)
- [x] **R3 – Agent & Evaluation:** `research_jobs.steps`, `report_markdown`, `citations` đủ cho pipeline và cho đánh giá NFR-01/02; `started_at`, `finished_at` đủ để đo NFR-03
- [x] **R4 – Frontend & DevOps/QA:** response đủ cho màn hình tiến trình và mở trích dẫn

| Người review | Vai trò | Trạng thái |
|---|---|---|
| Nguyễn Huỳnh Gia Bảo | R1 | Đã review (01/12), đồng ý thêm `started_at`, `finished_at`|
| Huỳnh Nguyễn Huy Hoàng | R2 | Đã review (01/12), đồng ý thêm `started_at`, `finished_at`|
| Nguyễn Hoàng Nhân | R3 | Đã review (01/12), đồng ý thêm `started_at`, `finished_at`|
| Nguyễn Gia Huy | R4 | Đã review (01/12), đồng ý thêm `started_at`, `finished_at`|
| Trần Phan Đăng Khôi | Mentor | Pending |
