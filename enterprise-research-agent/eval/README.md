# Evaluation Harness — ERA-66A

Harness gọi Research API để chạy bộ câu hỏi đánh giá và lưu kết quả/checkpoint.
**Judge, tính coverage và xuất `citations.csv` thuộc ERA-66B.** Không dùng chế độ mock để công bố chất lượng.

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
- Có `job_id` thì chỉ poll tiếp (không gửi lại); timeout/5xx khi POST đánh dấu `submission_unknown` và dừng.
- Tự dừng gửi câu mới khi gặp `"Gemini daily quota exhausted."` hoặc chạm `--max-jobs`. Lưu ý `--max-jobs` giới hạn **số job** mỗi lượt chạy, không bảo đảm chính xác số request Gemini vì backend worker có thể tự retry.
- Tách riêng `client_e2e_ms` (để `null` khi poll sau resume) và `server_e2e_ms` / `queue_wait_ms` / `processing_ms` (khi API có đủ timestamps hợp lệ).

## Kiểm thử (từ `backend/`)

```bash
pytest -q tests/unit/test_eval_client.py tests/unit/test_eval_runner.py
pytest -q tests/integration/test_eval_harness_api.py
ruff check . ../eval && ruff format --check . ../eval
```
