# Evaluation Harness — ERA-66A

Harness gọi Research API để chạy bộ câu hỏi đánh giá và lưu kết quả/checkpoint.
**Judge, tính coverage và xuất `citations.csv` thuộc ERA-66B.** Không dùng chế độ mock để công bố chất lượng.

Dataset mặc định hiện là v0 (15 câu). PR merge sau giữa ERA-66A2 và [dataset v1 (#155)](https://github.com/mliotlab/task_grp_intern261/pull/155) sẽ chuyển mặc định sang v1 (30 câu) trong CLI, Makefile và các ví dụ bên dưới.

## Chạy offline (mock)

Từ `enterprise-research-agent/`:

```bash
python -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode mock --limit 3
```

*(Nếu đang đứng trong `backend/`, chạy trực tiếp `python ../eval/run_eval.py --mode mock --limit 3`; đường dẫn mặc định của dataset và output luôn neo theo `eval/`.)*

Mock chạy hoàn toàn offline (không cần Docker/DB/API key). Kết quả ghi vào `eval/results/<run-id>/` (đã `.gitignore`): `manifest.json`, `results/<question-id>.json`, `summary.json`.

## Chạy live qua Research API

Chuẩn bị tài khoản eval, collection đã ingest xong corpus và đặt `EVAL_PASSWORD` trong shell:

```bash
python -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode live \
  --email eval@example.com --collection-id <UUID> \
  --out eval/results/pilot --max-jobs 5 \
  --model-version gemini-3.5-flash-lite --prompt-version v1

# Tiếp tục chạy phần còn lại (chỉ submit thêm tối đa 5 câu mới)
python -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode live \
  --email eval@example.com --collection-id <UUID> \
  --out eval/results/pilot --resume --max-jobs 5 \
  --model-version gemini-3.5-flash-lite --prompt-version v1
```

## Quy tắc an toàn chính

- Validate toàn bộ JSONL trước khi gọi mạng; preflight kiểm tra đủ tài liệu `ready` và không trùng filename.
- Không ghi đè `--out` nếu thiếu `--resume`; resume đối chiếu fingerprint (dataset, collection, inventory, cấu hình).
- Dùng collection riêng cho eval. Giữ nguyên danh sách tài liệu và trạng thái xử lý trong suốt lượt chạy, kể cả khi tạm dừng. Nếu thêm, xóa tài liệu hoặc đổi trạng thái xử lý, `--resume` có thể từ chối vì inventory đã thay đổi.
- Có `job_id` thì chỉ poll tiếp (không gửi lại); timeout/5xx khi POST đánh dấu `submission_unknown` và dừng.
- Tự dừng gửi câu mới khi gặp `"Gemini daily quota exhausted."` hoặc chạm `--max-jobs`. Lưu ý `--max-jobs` giới hạn **số job** mỗi lượt chạy, không bảo đảm chính xác số request Gemini vì backend worker có thể tự retry.
- `client_e2e_ms` là thời gian đo từ phía client và để `null` khi poll sau resume. Các chỉ số phía server (`server_e2e_ms`, `queue_wait_ms`, `server_run_ms` = `finished_at − started_at` và `processing_ms` đọc trực tiếp từ API) hiện sẽ là `null` trên `main` cho tới khi ERA-81 (migration `0003`) bổ sung `started_at`, `finished_at` và `processing_ms` (với `created_at ≤ started_at ≤ finished_at`).

## Kiểm thử (từ `backend/`)

```bash
pytest -q tests/unit/test_eval_client.py tests/unit/test_eval_runner.py
pytest -q tests/integration/test_eval_harness_api.py
ruff check . ../eval && ruff format --check . ../eval
```
