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
Mock không cần import integration Gemini. Chưa triển khai planning/LangGraph;
sau này planning có thể dùng structured output riêng, giữ nguyên interface sinh
Markdown của ERA-43 cho bước viết báo cáo.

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

Tài liệu integration: https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai
