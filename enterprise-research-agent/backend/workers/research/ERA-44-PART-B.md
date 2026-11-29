# ERA-44 Part B — Research Worker

Nối RQ với [pipeline Part A](ERA-44-PART-A.md), lưu kết quả vào PostgreSQL.
Entry point: `workers.research.tasks.run_research(job_id)`; queue: `research`.

```text
queued → running → retrieve → write → verify_citations → succeeded
```

- Claim nguyên tử bằng row lock, chỉ nhận `queued`, tối đa `1 + job_max_retries` lượt.
- Đóng transaction trước retrieval/LLM; mỗi lần ghi phải đúng `running` và attempt đã claim.
- Job hủy hoặc có lượt mới tiếp quản thì dừng; bước đã `done` không bị lỗi giữa bước ghi đè.
- Dùng `StepOut`/`CitationOut`, serialize JSON và gán list mới trước khi lưu.
- Đọc `request_id` từ RQ meta nếu có; reset request/job context trong `finally`.

**Lỗi và phục hồi**

- Lỗi tạm thời: lưu `queued` rồi raise khi cả DB budget và RQ còn retry; ngoài RQ thì lưu `failed`.
- Lỗi vĩnh viễn/hết lượt: lưu `failed` rồi return. RQ `finished` không đồng nghĩa nghiệp vụ thành công.
- Khi chờ retry, `queued` giữ `error`/`steps` lượt trước; FE tiếp tục polling theo status của job. Claim lượt mới reset kết quả và tiến trình cũ (DESIGN §4.1).
- Job ID không hợp lệ: log cảnh báo rồi return, không truy cập DB hay yêu cầu RQ retry.
- RQ chờ 10/30 giây; `retry_after_seconds` chỉ được log, chưa điều khiển lịch chờ.
- Claim commit chưa rõ kết quả: đọc lại; nếu `running` thì dừng, không suy đoán quyền sở hữu.
- Commit kết quả/lỗi chưa rõ: đọc lại và cập nhật có guard; không xác minh được thì báo execution error.
- Job kẹt sau crash/DB outage cần ERA-55 phục hồi; worker không tự reclaim `running`.

**Kiểm thử và dependency**

Bộ test worker chuyển sang ERA-45; không thuộc commit code/tài liệu Part B.
Trước khi tách: 265 tests pass, 2 skip, 1 deselected, dùng PostgreSQL/Redis thật và mock embedding/LLM.
Một smoke test E5 + Gemini thật: DB `succeeded`, 1 attempt, 4 citations; worker khoảng 4,44 giây.
Luồng API cần ERA-34; smoke toàn stack Docker/CI thuộc S2-18. Các kết quả trên là kiểm chứng local.
