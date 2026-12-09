# ERA-43 — LLM Adapter

Module này nhận câu hỏi và evidence đã truy xuất, trả về `LLMResponse.report_markdown`.
Không truy cập DB, Redis hay gọi retrieval. ERA-44 chịu trách nhiệm nối worker,
kiểm tra marker và ánh xạ citation sang metadata trước khi lưu kết quả.

| File | Trách nhiệm |
|---|---|
| `base.py` | `LLMEvidence`, `LLMResponse`, interface `LLMAdapter` |
| `prompts.py` | JSON evidence đánh số từ `[1]`, `ChatPromptTemplate` tạo system/human messages |
| `mock.py` | Phản hồi mẫu xác định, không cần API key hay SDK Gemini |
| `gemini.py` | Gọi `ChatGoogleGenerativeAI.invoke()`, timeout và xử lý lỗi |
| `factory.py` | Chọn provider qua settings |
| `errors.py` | Lỗi chung để worker bắt và xử lý |
| `__init__.py` | Các import công khai cho worker |

Ví dụ nối từ ERA-44:

```python
from workers.llm import LLMEvidence, LLMError, LLMRateLimitError, get_llm_adapter

evidence = [
    LLMEvidence(
        chunk_id="chunk-id",
        document_id="document-id",
        filename="nist.pdf",
        text="PEP enforces access decisions.",
        page=12,
    ),
]
try:
    response = get_llm_adapter().generate_answer("Vai trò của PEP là gì?", evidence)
    report_markdown = response.report_markdown
except LLMError as exc:
    if not exc.retryable:
        # Lỗi vĩnh viễn (thiếu key, 401/403, hết quota ngày): ERA-44 ghi status = failed
        # rồi kết thúc hàm (hoặc đặt job.retries_left = 0) để RQ không retry vô ích.
        mark_job_failed(str(exc))
        return
    # Lỗi tạm thời (timeout, 5xx, 429 theo phút): nếu còn retries_left > 0 thì đưa status
    # về queued rồi re-raise cho RQ retry (hoặc đọc exc.retry_after_seconds nếu là LLMRateLimitError).
    if isinstance(exc, LLMRateLimitError) and exc.retry_after_seconds is not None:
        ...  # Có thể dùng RQ scheduler hẹn lịch theo retry_after_seconds nếu cần.
    raise
```

Giữ nguyên thứ tự evidence khi ánh xạ `[1]` tới chunk đầu tiên. Prompt không bảo đảm
model luôn làm đúng; worker vẫn phải kiểm tra marker. Nếu không có evidence,
adapter trả lời thiếu bằng chứng và không gọi API. Mock chỉ dùng thử luồng,
không dùng kết quả mock để đo chất lượng LLM.

Luồng Gemini hiện tại:

```text
question + evidence -> ChatPromptTemplate -> ChatGoogleGenerativeAI.invoke()
                    -> AIMessage.text -> LLMResponse.report_markdown
```

Dùng package `langchain-google-genai` trong extra `.[llm]`, không cần cài toàn bộ
package `langchain`. Bên dưới integration vẫn dùng SDK `google-genai`.
Mock không cần import integration Gemini. Planning dùng structured output riêng,
giữ nguyên interface sinh Markdown của ERA-43 cho bước viết báo cáo.

### Planning Adapter (ERA-63A)

`generate_plan(question)` trả `PlanResponse(sub_questions, provider, model)` bất biến.
Gemini dùng LangChain `json_schema` + `include_raw=True`;
`PlanOutput` kiểm kiểu, chuẩn hóa Unicode/khoảng trắng, bỏ rỗng và dedupe trước khi
kiểm strict 3–5 câu (mỗi câu tối đa 500 ký tự). Không cắt bớt hoặc tự thêm câu.
Mock tạo ba câu mẫu xác định từ tối đa 400 ký tự đầu, chỉ để kiểm thử hợp đồng.

Output có nội dung nhưng sai hợp đồng ném `LLMOutputValidationError(retryable=False)`;
phản hồi rỗng ném `LLMAPIError(retryable=False)`. Adapter không fallback hay gọi thêm LLM để sửa;
pipeline chỉ bắt `LLMOutputValidationError` để quay về câu hỏi gốc (DESIGN Mục 4.2).
Đây là chính sách bổ sung cho planning của ERA-63. Timeout/429/quota ngày dùng lại
chính sách adapter bên dưới: tối đa hai request/lượt, RQ có thể chạy lại cả job.
Log chỉ ghi `schema_error`/`invalid_count`, không ghi payload gốc.

Planning **chưa bật trong worker/web mặc định**. Runner hỗ trợ `plan(state)` khi truyền steps;
ERA-64 tích hợp đủ năm bước, cancellation tại ranh giới bước, chưa có checkpoint.

Test từ `backend/`: `python -m pytest -q tests/unit/test_planning_adapter.py tests/unit/test_llm.py`
(LangChain + Google SDK + HTTP giả lập, không gọi mạng).
Smoke thật từ thư mục project (cần `GEMINI_API_KEY` trong `.env`, tiêu tốn quota):

```bash
python -c "import sys; sys.path.insert(0, 'backend'); from app.core.config import get_settings; from workers.llm import get_llm_adapter; s=get_settings().model_copy(update={'llm_provider': 'gemini'}); r=get_llm_adapter(s).generate_plan('Theo NIST SP 800-207, PDP và PEP khác nhau và phối hợp ra sao?'); print(r)"
```

### Extraction Adapter & Findings-aware Generation (ERA-64A)

`extract_findings(question, evidence, sub_questions=())` trả `ExtractResponse(findings, provider, model)`
bất biến với từng `ExtractedFinding(claim, chunk_id)`. Gemini dùng LangChain `json_schema` + `include_raw=True`;
`ExtractOutput` kiểm kiểu nghiêm ngặt (`source_index` nguyên `>= 1`, không nhận `bool`/`float`/`str`),
chuẩn hóa claim (≤ 600 ký tự), dedupe theo `(claim_key, source_index)` và kiểm tối đa 12 ý (`[]` hợp lệ,
vượt 12 báo `extract_invalid_count`). Nếu bất kỳ `source_index` nào vượt số nguồn, adapter từ chối toàn bộ
với `reason=invalid_source_index` (`LLMOutputValidationError(retryable=False)`); `evidence` rỗng trả `()`
không gọi API. `generate_answer(..., findings=())` ánh xạ `chunk_id` sang marker `[n]` vào prompt viết báo cáo
và giữ nguyên payload cũ khi `findings` rỗng. Nối `extract(state)` và bật pipeline 5 bước thuộc `ERA-64B`.

Test từ `backend/`: `python -m pytest -q tests/unit/test_extraction_adapter.py tests/unit/test_planning_adapter.py tests/unit/test_llm.py`.

Cấu hình trong `.env` (không commit file này):

```dotenv
LLM_PROVIDER=mock
LLM_MODEL=gemini-3.5-flash-lite
LLM_TIMEOUT_SECONDS=45
LLM_MAX_RETRIES=1
LLM_RETRY_BACKOFF_SECONDS=2
```

Đổi provider thành `gemini` và đặt `GEMINI_API_KEY` để gọi thật. Model lấy từ ADR
đã thống nhất; cần xác nhận mentor phê duyệt và project có quyền dùng model đó.
Adapter không tự đổi model hay chuyển từ Gemini sang mock khi lỗi.
`openai` và `ollama` chưa được triển khai nên `Settings` từ chối ngay khi nạp cấu hình
(và `get_llm_adapter()` cũng kiểm tra phòng thủ).

Timeout tính theo từng request, truyền cho LangChain bằng seconds. Với phiên bản
`langchain-google-genai` 4.5.x đang dùng, `max_retries=1` nghĩa là một lần gọi,
không retry ngầm; `0` lại dùng retry mặc định của Google. Adapter đặt `1` để
tránh nhân số lần gọi. Chỉ retry HTTP 429, tối đa một lần theo ADR-0003,
chờ backoff được cấu hình (tối đa 10 giây). Nếu RetryInfo yêu cầu chờ lâu hơn,
báo lỗi ngay để tránh giữ worker. Không retry tại adapter với timeout, lỗi mạng,
4xx khác hoặc 5xx; chuyển lỗi chung về worker. Thông báo lỗi không chứa API key,
prompt hay payload lỗi gốc. Retry của RQ thuộc ERA-44, tách biệt retry adapter.

Kiểm tra tại `backend/`:

```bash
python -m pytest -q tests/unit/test_llm.py
python -m ruff check workers/llm tests/unit/test_llm.py scripts/smoke_llm.py
```

Test Gemini giả lập model LangChain và thời gian chờ. Có thêm test dùng LangChain
và SDK thật với HTTP transport giả lập để kiểm tra timeout và số lần gọi; không
gọi mạng hay cần key thật.
Build và smoke test từ thư mục project (không cần GPU/PostgreSQL/Redis):

```bash
docker build -t era-llm-smoke ./backend
docker run --rm --network none --entrypoint python era-llm-smoke scripts/smoke_llm.py
```

Smoke test ép dùng mock và tắt mạng container; không kiểm chứng kết nối Gemini thật.