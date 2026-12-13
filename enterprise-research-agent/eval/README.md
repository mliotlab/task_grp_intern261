# Evaluation Harness

Harness gọi Research API, lưu checkpoint và chấm độ bao phủ ý chính. ERA-66B1 bổ sung lượt chấm
và resume riêng cho Judge. ERA-66B2a tổng hợp latency p95. ERA-66B2b xuất `citations.csv` để audit.

Dataset mặc định hiện là v1 (30 câu) trong CLI và các target `make eval` / `make eval-live`. Dataset v0 (15 câu) được giữ nguyên để làm baseline so sánh; khi cần chạy v0, truyền rõ `--dataset eval/datasets/v0/questions.jsonl`.

## Chạy offline (mock)

Từ `enterprise-research-agent/`:

```bash
python -m eval.run_eval --dataset eval/datasets/v1/questions.jsonl --mode mock --limit 3
```

*(Nếu đang đứng trong `backend/`, chạy trực tiếp `python ../eval/run_eval.py --mode mock --limit 3`; đường dẫn mặc định của dataset và output luôn neo theo `eval/`.)*

Mock dùng Research API giả lập và Judge so khớp văn bản để kiểm tra luồng offline. Chế độ này không
đo chất lượng thật. Kết quả ghi vào `eval/results/<run-id>/` (đã `.gitignore`): `manifest.json`,
`results/<question-id>.json`, `summary.json`.

## Chạy live qua Research API

Chuẩn bị tài khoản eval, collection đã ingest xong corpus và đặt `EVAL_PASSWORD` trong shell.
Để chấm bằng Gemini, đặt thêm `EVAL_JUDGE_API_KEY` hoặc dùng `GEMINI_API_KEY` trong cùng shell.
`--judge-model` mặc định là `gemini-3.8-flash` theo ADR-0003.

```bash
python -m eval.run_eval --dataset eval/datasets/v1/questions.jsonl --mode live \
  --email eval@example.com --collection-id <UUID> \
  --out eval/results/pilot --max-jobs 5 \
  --model-version gemini-3.5-flash-lite --prompt-version v1

# Tiếp tục chạy phần còn lại (chỉ submit thêm tối đa 5 câu mới)
python -m eval.run_eval --dataset eval/datasets/v1/questions.jsonl --mode live \
  --email eval@example.com --collection-id <UUID> \
  --out eval/results/pilot --resume --max-jobs 5 \
  --model-version gemini-3.5-flash-lite --prompt-version v1
```

## Thu report trước, chấm sau

Thêm `--skip-judge` khi chạy pha research. Sau đó chấm từ thư mục đã lưu:

```bash
python -m eval.run_eval --judge-only --resume --out eval/results/pilot --max-judges 5
```

Lệnh dùng câu hỏi, chế độ mock/live và report trong checkpoint. Chế độ live chỉ cần key của Judge
cho pha này. Không cần đăng nhập lại Research API hay submit job mới. Judge bỏ qua câu đã chấm và
khóa model cùng hash của prompt ngay lần chấm đầu tiên. Nếu lúc đầu dùng `--judge-model` tùy chỉnh,
truyền lại cùng model khi resume. Chạy một tiến trình tại một thời điểm cho mỗi `--out`.

`--max-judges` giới hạn số câu gọi Judge mỗi lượt (mặc định 15 ở live). Mỗi câu có thể dùng tối đa
hai request khi retry. `--judge-rpm` giới hạn tốc độ tối đa 4 request/phút trong một tiến trình,
kể cả retry; `--judge-timeout` mặc định 120 giây/request để đáp ứng độ trễ thinking của
`gemini-3.8-flash`. Khi chạm `--max-judges` hoặc hết hạn mức Judge, các câu còn lại có report được lưu là
`deferred` (lý do cụ thể ghi ở `judge_error`) và có thể chấm tiếp sau. CLI trả mã `2` khi lượt chạy
còn dở, kể cả khi đã lưu kết quả của một phần số câu.

## Đọc coverage

- `report_coverage` là điểm trung bình trên các câu đã chấm. Báo cáo từ chối chuẩn có điểm 0 cho
  dataset kỳ vọng trả lời được, không tốn lượt Judge.
- `end_to_end_coverage` tính trên toàn bộ câu hỏi. Research đã thất bại, đã hủy hoặc report rỗng
  tính 0. Nếu còn câu chưa chấm hoặc chưa biết kết quả research, chỉ số này là `null`.
- Judge giữ nguyên đoạn trích và lưu `excerpt_verified`. Vì `report_coverage` và
  `end_to_end_coverage` giữ điểm gốc của Judge để đối chiếu audit, `summary.json` xuất thêm
  `verified_report_coverage` và `verified_end_to_end_coverage` chỉ tính các ý `covered=true` có
  `excerpt_verified=true`. Luôn kiểm tra `unverified_excerpt_count` trước khi dùng điểm gốc.
- `automated_coverage_passed` chỉ so với ngưỡng 70% khi lượt live đủ điều kiện chấm tự động (gồm
  `unverified_excerpt_count == 0`). `nfr02_passed` để `null` cho đến khi nhóm nghiệm thu riêng
  với mẫu chấm tay. Khi chạy chính thức, xác nhận provider và commit thực tế của research worker,
  dataset và corpus được dùng.

## Đọc latency p95

`summary.json` có khối `latency_ms`. Mỗi metric gồm `count` (số mẫu hợp lệ) và `p95` (mili giây),
tính theo nearest-rank. Chỉ lấy job `succeeded` và số đo hữu hạn, không âm. Khi thiếu dữ liệu
cho một metric, `count` là `0` và `p95` là `null`. Các job không ở trạng thái `succeeded` bị loại
khỏi mẫu p95 và được đếm theo từng trạng thái trong `latency_ms.excluded_by_status` (đồng thời hiện
trong `research_counts`). Khi so với ngưỡng 180 s của NFR-03, **phải đọc p95 kèm
`excluded_by_status`**, vì job `polling_timeout` (quá 600 s) hoặc `failed` vì timeout bị loại khỏi
mẫu có thể làm p95 thấp hơn thực tế.

| Metric | Khoảng thời gian |
|---|---|
| `client_e2e_ms` | Từ lúc harness gửi job đến lúc poll được kết quả. Một job được poll tiếp sau resume không có mẫu client. |
| `server_e2e_ms` | Từ khi API tạo job đến khi hoàn tất, gồm cả thời gian chờ hàng đợi. Đối chiếu với mục tiêu research p95 ≤ 180.000 ms trên lượt chạy live. |
| `queue_wait_ms` | Từ khi tạo job đến khi bắt đầu xử lý. |
| `server_run_ms` | Từ khi bắt đầu xử lý đến khi hoàn tất. |
| `processing_ms` | Chỉ số phía server do API trả trực tiếp. |

Các metric phía server chỉ có mẫu khi API cung cấp đủ dữ liệu tương ứng. Số liệu mock dùng để
kiểm tra cách tổng hợp. Kết quả lượt chạy tuần tự của harness có phạm vi riêng với load test API.

## Xuất citation để chấm tay

```bash
python -m eval.export --out eval/results/pilot
```

Mỗi lần marker xuất hiện trong report tạo một dòng `citations.csv` kèm `claim_context` và đoạn
nguồn. Lệnh đọc report đã lưu. Với lượt live, đặt `EVAL_PASSWORD` cho tài khoản eval đã lưu và
truyền `--api-url` nếu dùng URL khác localhost mặc định. Mỗi chunk chỉ được fetch một lần.
Mock xuất đoạn nguồn giả lập offline. Lỗi lấy đoạn nguồn nằm ở cột `source_fetch_error`.
Nếu `occurrence_warning` có giá trị `escaped_reference_candidate`, xác nhận marker đó khi chấm.

CSV dùng UTF-8 BOM. Ghi kết quả chấm tay vào `supported_manual` và `reviewer_notes`.
Dùng `--csv-out` để xuất ra file mới nếu `citations.csv` đã tồn tại.

## Quy tắc an toàn chính

- Validate toàn bộ JSONL trước khi gọi mạng; preflight kiểm tra đủ tài liệu `ready` và không trùng filename.
- Không ghi đè `--out` nếu thiếu `--resume`; resume đối chiếu fingerprint (dataset, collection, inventory, cấu hình).
- Dùng collection riêng cho eval. Giữ nguyên danh sách tài liệu và trạng thái xử lý trong suốt lượt chạy, kể cả khi tạm dừng. Nếu thêm, xóa tài liệu hoặc đổi trạng thái xử lý, `--resume` có thể từ chối vì inventory đã thay đổi.
- Có `job_id` thì chỉ poll tiếp (không gửi lại); timeout/5xx khi POST đánh dấu `submission_unknown` và dừng.
- Tự dừng gửi câu mới khi gặp `"Gemini daily quota exhausted."` hoặc chạm `--max-jobs`. Lưu ý `--max-jobs` giới hạn **số job** mỗi lượt chạy, không bảo đảm chính xác số request Gemini vì backend worker có thể tự retry.
- `client_e2e_ms` là thời gian đo từ phía client và để `null` khi poll sau resume. Các chỉ số phía server lấy từ `started_at`, `finished_at` và `processing_ms` của API (ERA-81, migration `0003`): `server_e2e_ms` = `finished_at − created_at`, `queue_wait_ms` = `started_at − created_at`, `server_run_ms` = `finished_at − started_at` (gồm cả thời gian chờ RQ retry 10/30 s), `processing_ms` = thời gian worker thực sự chạy cộng qua các attempt (đọc trực tiếp từ API). Các chỉ số này là `null` khi job chưa kết thúc, bị hủy trước khi worker nhận, hoặc được tạo trước migration `0003`.

## Kiểm thử (từ `backend/`)

```bash
pytest -q tests/unit/test_eval_client.py tests/unit/test_eval_runner.py tests/unit/test_eval_judge.py
pytest -q tests/unit/test_eval_citation_export.py
pytest -q tests/integration/test_eval_harness_api.py
ruff check . ../eval && ruff format --check . ../eval
```
