# ERA-44 Part A — AI Pipeline & Citations

Sprint 2 dùng hybrid retrieval của R2 và LLM Adapter ERA-43 để sinh báo cáo có citation.
Part A trả kết quả trong memory; Part B lưu ResearchJob, ERA-34 cung cấp API.

```text
question → retrieve → write → verify_citations → report_markdown + citations
```

## Cách gọi

```python
from workers.research.pipeline import make_walking_skeleton_state, run_pipeline

# collection_id và owner_id là UUID; collection đã có tài liệu ready.
state = make_walking_skeleton_state(question, collection_id, owner_id)
run_pipeline(state, on_progress=lambda name, status, ms: print(name, status, ms))
print(state.report_markdown)
print(state.citations)
```

Không truyền `steps` hoặc truyền `None` sẽ chạy đúng ba bước trên.
Caller được truyền steps riêng, kể cả `[]`. `STEPS` năm bước chỉ là hướng mở rộng;
`plan` và `extract` chưa triển khai, không phải mặc định Sprint 2.

## Quy tắc báo cáo và citation

- Báo cáo tiếng Việt có ba mục: Tóm tắt / Các phát hiện / Kết luận.
- Không có evidence thì không gọi LLM. `NO_EVIDENCE` được bọc thành mẫu từ chối cố định.
- Evidence khử trùng theo chunk ID, giữ lần xuất hiện đầu tiên để gửi LLM và map `[n]`.
- Metadata lấy từ evidence, validate bằng `CitationOut`, serialize JSON trước khi trả.
- Hỗ trợ `[n]`, `[1, 2]`; nhóm được chuẩn hóa thành `[1], [2]`.
- Code, nguồn đã escape và mọi link CommonMark (gồm cả `[n]` đơn lẻ khi có định nghĩa `[n]: URL`)
  được ưu tiên hiểu là link/literal, không tính là citation; riêng khi tách nhóm `[1, 2]`, phần tử
  trùng reference label được escape thành `\[1]` để không tự sinh shortcut link mới.
- Có marker đúng lẫn sai: thay phần sai bằng `[trích dẫn không hợp lệ]`, log warning.
- Không có citation hợp lệ hoặc sai cấu trúc: `ReportContractError`, trừ mẫu từ chối chuẩn.
- Kiểm tra này xác minh tham chiếu, chưa chứng minh evidence hỗ trợ từng claim về ngữ nghĩa.
- Pipeline có thể return state dở dang khi bị hủy; Part B phải guard trạng thái/attempt khi lưu.

## Chạy với Gemini thật

Dùng môi trường theo [README dự án](../../../README.md), chạy từ root project với
`PYTHONPATH=backend`. Trong `.env` local, đặt `LLM_PROVIDER=gemini`,
`GEMINI_API_KEY` và `LLM_MODEL` đã được nhóm duyệt; không commit key.
Nếu corpus ingest bằng E5, giữ `EMBEDDING_PROVIDER=local` và đúng model/số chiều khi query.
Cài extra `backend[ingest,llm,embeddings]`, chuẩn bị PostgreSQL và collection có PDF ready,
rồi gọi ví dụ trên. Chi tiết adapter: [LLM Adapter](../llm/README.md).
Gemini sử dụng quota thật; nếu retrieval rỗng thì không gọi generation.

## Kiểm chứng và dependency

Bộ test Part A chuyển sang ERA-45; PR này không chứa hai file test citation/pipeline.
Đã ghi nhận 30 unit tests citation và 3 integration tests pass trước khi tách.
Smoke E5 + Gemini thật: 198 chunks, 5 evidence, 3 citations; pipeline khoảng 4,08 giây.
Đó là kết quả local một lượt, không phải cam kết hiệu năng hay bằng chứng đạt toàn bộ NFR.
NFR-01 được đánh giá bằng ít nhất 50 trích dẫn ngẫu nhiên, mục tiêu ≥90% hỗ trợ claim,
ghi nhận trong Evaluation Report Sprint 3. Phục hồi crash cần ERA-55; smoke Docker thuộc S2-18.
