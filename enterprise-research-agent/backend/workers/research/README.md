# Research Worker & Pipeline

Module điều phối hàng đợi RQ và pipeline nghiên cứu cho mỗi `ResearchJob`: truy xuất hybrid
(Dense + BM25 + RRF), gọi [LLM Adapter](../llm/README.md), chuẩn hóa/kiểm chứng trích dẫn
và cập nhật kết quả vào PostgreSQL.

| File | Trách nhiệm |
|---|---|
| `tasks.py` | Entry point RQ `run_research(job_id)`: claim job, đồng bộ bước chạy, phân loại lỗi và retry |
| `pipeline.py` | `ResearchState`, runner và mặc định 5 bước `plan → retrieve → extract → write → verify_citations` (vẫn giữ `WALKING_SKELETON_STEPS` cho caller tường minh) |
| `citations.py` | Kiểm tra cấu trúc 3 tiêu đề, tách/chuẩn hóa `[n]` và `[1, 2]`, ánh xạ `CitationOut` |
| `hybrid_retrieval.py` | Kết hợp dense search (`pgvector`) + BM25 (`rank_bm25`) qua RRF |
| `retrieve.py` | `retrieve_top_k()` dense search (`pgvector`) dùng trong hybrid; kèm CLI baseline ERA-11 (`load_questions`, `run_dataset`, `main`) chạy retrieval trên tập eval (dự kiến tách sang `eval/` ở Sprint 3) |

## 1. Research Worker (`tasks.py`)

Entry point: `workers.research.tasks.run_research(job_id)` · Queue: `research`.

```text
queued → running → plan → retrieve → extract → write → verify_citations → succeeded
```

- Claim nguyên tử bằng row lock (`SELECT ... FOR UPDATE`), chỉ nhận `queued`, tối đa `1 + job_max_retries` lượt.
- Đóng DB transaction trước khi chạy retrieval/LLM; mọi lần ghi tiến trình hoặc kết quả đều guard đúng `status = running` và `attempts` đã claim.
- Nếu job bị hủy hoặc đã có lượt mới tiếp quản, pipeline dừng ở ranh giới bước; bước đã `done` không bị lỗi giữa bước ghi đè.
- Đọc `request_id` từ RQ `meta` khi bắt đầu và reset cả `request_id` lẫn `job_id` trong `finally`.

**Lỗi và phục hồi:**

- Lỗi tạm thời: đưa `status` về `queued` rồi `raise` khi DB budget và RQ đều còn retry; nếu chạy ngoài RQ thì ghi `failed`.
- Lỗi vĩnh viễn hoặc hết lượt: ghi `failed` rồi return (RQ `finished` không đồng nghĩa job nghiệp vụ thành công).
- Khi đang chờ retry, bản ghi `queued` giữ `error`/`steps` của lượt trước để UI hiển thị lý do chờ; claim lượt mới sẽ reset các trường kết quả và tiến trình cũ (xem [DESIGN.md Mục 4.1](../../../docs/DESIGN.md#41-luồng-tải-và-xử-lý-tài-liệu-fr-02)).
- Job ID không hợp lệ: log cảnh báo rồi return, không truy cập DB hay yêu cầu RQ retry.
- RQ chờ 10/30 giây; `retry_after_seconds` được log để theo dõi (chưa tự động đặt lịch theo giá trị này).
- Trường hợp commit claim/kết quả/lỗi gặp lỗi kết nối DB chưa rõ trạng thái: đọc lại để xác minh; job kẹt sau crash được `workers.reconciler.ReconcilingWorker` thu hồi.

## 2. Pipeline (`pipeline.py`)

```text
question → plan → retrieve → extract → write → verify_citations → report_markdown + citations
```

```python
from workers.research.pipeline import make_research_state, run_pipeline

# collection_id và owner_id là UUID; collection đã có tài liệu ready.
state = make_research_state(question, collection_id, owner_id)
run_pipeline(state, on_progress=lambda name, status, ms: print(name, status, ms))
print(state.report_markdown)
print(state.citations)
```

- Không truyền `steps` hoặc truyền `None` sẽ chạy mặc định đủ năm bước (`STEPS`: `plan`, `retrieve`, `extract`, `write`, `verify_citations`). Nếu muốn chạy lại luồng ba bước Sprint 2 để đối chiếu baseline, khởi tạo bằng `make_walking_skeleton_state(...)` và truyền tường minh `steps=WALKING_SKELETON_STEPS` (hoặc `steps=[]` trong unit test).
- Pipeline có thể return state dở dang nếu `is_cancelled()` báo dừng ở ranh giới bước.

**Structured planning & extraction (ERA-63, ERA-64):**
- `plan(state)` gọi `LLMAdapter.generate_plan()` và thay `state.sub_questions` bằng 3–5 câu đã chuẩn hóa/validate. Chỉ khi gặp `LLMOutputValidationError`, pipeline fallback về `[question.strip()]` và log warning `Research planning fallback: reason=invalid_output` (`step=plan`).
- `extract(state)` khử trùng `state.evidence` theo đúng thứ tự của `write`/`verify_citations`; nếu không có nguồn thì đặt `state.findings = []` mà không gọi LLM. Khi có nguồn, gọi `LLMAdapter.extract_findings(..., sub_questions=state.sub_questions)` để lấy tối đa 12 `ExtractedFinding` gắn `chunk_id` rồi truyền sang `write(state)`. Chỉ khi gặp `LLMOutputValidationError`, pipeline đặt `state.findings = []` và log warning `Research extraction fallback: reason=invalid_output` (`step=extract`) để `write` tự tổng hợp trực tiếp từ evidence gốc.
- Không gọi lại LLM để sửa output sai schema; lỗi timeout/429, phản hồi rỗng/blocked hoặc lỗi API/cấu hình vẫn truyền về worker để retry/fail theo quy tắc chung. Quyết định phục hồi và quota ghi ở DESIGN Mục 4.2 / ADR-0003 Mục 3.2–3.3.

Chạy tường minh luồng ba bước Walking Skeleton khi cần đối chiếu:

```python
from workers.research.pipeline import (
    WALKING_SKELETON_STEPS,
    make_walking_skeleton_state,
    run_pipeline,
)

state = make_walking_skeleton_state(question, collection_id, owner_id)
run_pipeline(state, on_progress=print, steps=WALKING_SKELETON_STEPS)
```

Retrieve tìm theo từng câu con (`retrieve_hybrid_many()` tái sử dụng BM25 index và gộp evidence theo `chunk_id`, ERA-61A/B); `extract` và `write` dùng chung danh sách nguồn đã khử trùng để đồng nhất chỉ số trích dẫn. Chưa lưu checkpoint giữa bước: RQ retry chạy lại từ đầu. Luồng năm bước gọi LLM tối đa ba lần trước retry (`plan` + `extract` + `write`), và chỉ một lần (`plan`) nếu không có evidence. Integration tests bên dưới dùng PostgreSQL thật, mock LLM và query embedding; không cần API key hay tải E5.

## 3. Quy tắc báo cáo và citation (`citations.py`)

- Báo cáo tiếng Việt gồm đúng 3 tiêu đề cấp 2 theo thứ tự: `## Tóm tắt`, `## Các phát hiện`, `## Kết luận`.
- Không có evidence thì không gọi LLM; hoặc khi có evidence nhưng LLM trả đúng câu `NO_EVIDENCE`, pipeline cũng chuyển sang mẫu từ chối chuẩn (`CANONICAL_NO_EVIDENCE_REPORT`, `pipeline.py`), job vẫn kết thúc `succeeded` với `citations = []` (theo `ADR-0010` Mục 3.2).
- Evidence khử trùng theo `chunk_id`, giữ lần xuất hiện đầu tiên khi đánh số `[1..n]` gửi LLM.
- Hỗ trợ `[n]` và `[1, 2]`; nhóm được chuẩn hóa thành `[1], [2]`.
- Code, inline code và link CommonMark (kể cả `[n]` trùng link reference `[n]: URL`) được giữ nguyên như literal/link; riêng phần tử tách từ nhóm `[1, 2]` nếu trùng reference label sẽ được escape thành `\[1]` để không tự biến thành shortcut link.
- Có lẫn marker hợp lệ và không hợp lệ: thay phần sai bằng `[trích dẫn không hợp lệ]` và log warning. Không có citation hợp lệ nào (và không phải mẫu từ chối chuẩn) hoặc sai tiêu đề sẽ ném `ReportContractError`.
- Kiểm tra này xác minh tham chiếu chunk hợp lệ, không kiểm định ngữ nghĩa claim (được đánh giá riêng theo NFR-01/NFR-02).

## 4. Kiểm thử & chạy thử với Gemini thật

Làm theo hướng dẫn môi trường trong [README dự án](../../../README.md). Kiểm thử unit/integration (dùng PostgreSQL/Redis + mock LLM) chọn lệnh theo thư mục làm việc tương ứng:

**Chạy từ `enterprise-research-agent/backend/`:**

```bash
python -m pytest -q tests/unit/test_citations.py tests/unit/test_pipeline_runner.py tests/unit/test_research_worker_errors.py
python -m pytest -q tests/integration/test_research_pipeline.py tests/integration/test_research_worker.py
python -m ruff check workers/research tests/unit/test_citations.py tests/unit/test_pipeline_runner.py tests/unit/test_research_worker_errors.py tests/integration/test_research_pipeline.py tests/integration/test_research_worker.py
```

**Hoặc chạy từ `enterprise-research-agent/` (`PYTHONPATH=backend`):**

```bash
PYTHONPATH=backend python -m pytest -q backend/tests/unit/test_citations.py backend/tests/unit/test_pipeline_runner.py backend/tests/unit/test_research_worker_errors.py
PYTHONPATH=backend python -m pytest -q backend/tests/integration/test_research_pipeline.py backend/tests/integration/test_research_worker.py
python -m ruff check backend/workers/research backend/tests/unit/test_citations.py backend/tests/unit/test_pipeline_runner.py backend/tests/unit/test_research_worker_errors.py backend/tests/integration/test_research_pipeline.py backend/tests/integration/test_research_worker.py
```

**Kiểm thử & chạy với Gemini thật (cần `GEMINI_API_KEY` trong `.env` local, không commit key):**

- Chạy integration test gọi Gemini embedding thật từ `backend/` (đặt `EMBEDDING_PROVIDER=gemini` vì cấu hình Docker/mặc định dùng `local` sau khi chuyển default sang E5):

```bash
ERA_RUN_GEMINI_TESTS=1 EMBEDDING_PROVIDER=gemini python -m pytest -q tests/integration/test_gemini_retrieval.py
```

- Chạy end-to-end với Gemini LLM thật: đặt `LLM_PROVIDER=gemini` và `GEMINI_API_KEY` trong `.env` local; nếu corpus được ingest bằng E5 local thì giữ `EMBEDDING_PROVIDER=local` và đúng model/số chiều khi truy vấn. Smoke toàn stack Docker Compose dùng `scripts/smoke_stack.py`.
