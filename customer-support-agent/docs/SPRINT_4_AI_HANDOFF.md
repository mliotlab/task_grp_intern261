# Sprint 4 — AI handoff của Trần Minh Khôi

**Ngày:** 15/12/2026 · **Trạng thái:** In review (Amber); release gate chưa đủ.
Kế hoạch và phân công: [SPRINT_4_WORK_PLAN](SPRINT_4_WORK_PLAN.md). Kết quả: [EVAL_REPORT](EVAL_REPORT.md). Prompt/model: [PROMPT_CARD](../prompts/PROMPT_CARD.md).

## 1. Phần AI triển khai

- Phục hồi chính xác các thay đổi S3 đã được review nhưng chưa vào main từ merge commits #187, #186 (gồm #190) và #189. Không ghi đè module SQLite/session/UI của Trọng.
- Chạy đầy đủ 60 case/65 lượt bằng Ollama qwen2.5:3b trên cùng KB, fixture, model digest và embedding revision, lưu kết quả từng lượt JSONL, báo cáo Markdown, trace đã chọn trường và comparison CSV/JSON.
- Thử prompt v4 rút gọn, structured output JSON schema (opt-in) với v3, prompt v5 quy định thiếu nguồn, và top-k 6. Giữ version prompt cũ và cấu hình mặc định; không mở rộng quyền gọi tool, không bỏ citation gate.
- Guardrail đầu ra không chấp nhận câu policy chỉ có dấu câu, câu có/không trống giải thích hay model tự báo thiếu nguồn rồi gắn quote không liên quan. Luồng fallback/handoff cũ vẫn chịu kiểm chứng.
- Cache passage embedding từ snapshot đã xuất bản, yêu cầu model và revision cố định; thay/xóa tài liệu sẽ cập nhật metadata và re-embed passage mới. Không cache câu hỏi khách hàng, không cache kết quả tra cứu đơn, không dùng cache để thay việc xác minh.
- Comparison tool ghép case/turn ID, kiểm model/dataset/KB và provenance nếu có, tách HTTP contract khỏi semantic judge và formal NFR-06.

## 2. Chạy lại AI eval

**Điều kiện:** nhiều lệnh và file dưới đây chưa có trên `main`. Merge đủ các PR sau rồi mới chạy:

| Lệnh hoặc file | Cần merge trước |
| --- | --- |
| `eval/datasets/v1`, `python -m eval.run_v1` trên đủ 60 ca | [#247](https://github.com/mliotlab/task_grp_intern261/pull/247), [#249](https://github.com/mliotlab/task_grp_intern261/pull/249) |
| `python -m eval.review` (`--prepare-human`, `--compare-human`) | [#248](https://github.com/mliotlab/task_grp_intern261/pull/248) |
| `configs/agent.s4-structured.yaml`, prompt v4 và v5 | [#252](https://github.com/mliotlab/task_grp_intern261/pull/252) |
| `python -m scripts.ingest_kb --reuse-embeddings` | [#253](https://github.com/mliotlab/task_grp_intern261/pull/253) |
| `python -m eval.compare_runs`, cờ `--judge-structured` | [#254](https://github.com/mliotlab/task_grp_intern261/pull/254) |
| Kết quả trong `eval/reports/s4/` | [#255](https://github.com/mliotlab/task_grp_intern261/pull/255); riêng `cache-benchmark.json` ở [#253](https://github.com/mliotlab/task_grp_intern261/pull/253) |
| `docs/EVAL_REPORT.md`, `prompts/PROMPT_CARD.md` | [#250](https://github.com/mliotlab/task_grp_intern261/pull/250), [#256](https://github.com/mliotlab/task_grp_intern261/pull/256) |

Checkout candidate cần có cả code S3 phục hồi và code S4. Không ghi secret vào repo.
Trong `customer-support-agent/`, cài các extra `.[dev,rag,llm]` theo môi trường hiện hành.
Dùng chính model qwen2.5:3b được chốt ở ADR-0002; xác nhận model digest và revision trong
[evidence](../eval/reports/s4/). Mọi dữ liệu phải là giả lập.

PowerShell (local Windows, hai terminal server và một terminal eval; chọn cổng trống):

```powershell
$env:PYTHONUTF8 = '1'
$env:EMBEDDING_REVISION = '614241f622f53c4eeff9890bdc4f31cfecc418b3'
python -m scripts.ingest_kb
python -m scripts.generate_orders --n 100 --seed 42 --today 2026-11-30
python -m eval.run_v1 --validate-only
```

Terminal Order API: `python -m uvicorn services.order_api.main:app --host 127.0.0.1 --port 8001`.
Terminal Chat API (baseline v3 dùng `configs/agent.yaml`; candidate dùng file cấu hình tương ứng):

```powershell
$env:PYTHONUTF8 = '1'
$env:LLM_PROVIDER = 'ollama'
$env:LLM_MODEL = 'qwen2.5:3b'
$env:LLM_BASE_URL = 'http://127.0.0.1:11434/v1'
$env:LLM_TIMEOUT_SECONDS = '120'
$env:LLM_INPUT_COST_PER_1K = '0'
$env:LLM_OUTPUT_COST_PER_1K = '0'
$env:EMBEDDING_REVISION = '614241f622f53c4eeff9890bdc4f31cfecc418b3'
$env:PROMPT_VERSION = 'v3'
$env:AGENT_CONFIG = 'configs/agent.s4-structured.yaml'
$env:ORDER_API_URL = 'http://127.0.0.1:8001'
# Dùng SQLite riêng cho mỗi lần thử, đường dẫn mới trong var/.
$env:TICKETS_DB_PATH = 'var/s4-candidate-tickets.db'
$env:SESSIONS_DB_PATH = 'var/s4-candidate-sessions.db'
python -m uvicorn services.chat_api.main:app --host 127.0.0.1 --port 8000
```

Kiểm `GET /health`, warm-up cùng câu policy trước mỗi lần đo; chạy full v1:

```powershell
$env:PYTHONUTF8 = '1'
python -m eval.run_v1 --api-url http://127.0.0.1:8000 --model-label ollama/qwen2.5:3b --prompt-version v3 --commit (git rev-parse HEAD) --out var/s4-new-eval
```

Exit 1 có nghĩa còn ca fail; đọc `results.jsonl` và `report.md`, không xóa ca lỗi.
Dùng log JSON theo trace_id để đối chiếu token/cost/step. Nếu muốn truyền log đã lọc,
đặt `traces.jsonl` trong thư mục kết quả, mỗi dòng là object có field `trace`. Không đưa log thô
hoặc database lên Git. Hãy chạy mỗi experiment với cùng fixture/hash, revision, model và protocol,
restart server và dùng DB mới; chỉ đổi đúng một biến. Ví dụ so sánh:

```powershell
python -m eval.compare_runs eval/reports/s4/baseline eval/reports/s4/structured-v3-final --out var/s4-comparison
```

Thí nghiệm local không thay formal benchmark 5 warm-up + 50 sequential requests của #122.

## 3. Rebuild index nhanh và an toàn

Sau khi pin revision thực, thêm/sửa/xóa Markdown hoặc PDF trong KB rồi chạy:

```powershell
$env:EMBEDDING_REVISION = '614241f622f53c4eeff9890bdc4f31cfecc418b3'
python -m scripts.ingest_kb --reuse-embeddings
```

Bỏ flag reuse để full rebuild khi đổi model/revision, thay đổi quy tắc embed hoặc cần xử lý
sự cố. Cache chỉ tái sử dụng passage y hệt trong index cùng model/revision/version; index được
publish atomically, không dùng cache nếu snapshot hỏng. Restart Chat API để load snapshot mới.
Cùng Trọng cập nhật Runbook/README chính thức về thao tác này.

Với Docker Compose, `services/chat_api/Dockerfile` copy `kb/` vào image. Sau khi thêm hoặc sửa tài liệu,
phải build lại image trước khi nạp index, nếu không container vẫn dùng KB cũ:

```powershell
docker compose build kb-ingest chat-api
docker compose run --rm kb-ingest python -m scripts.ingest_kb
docker compose up -d --force-recreate chat-api
```

Quy trình đầy đủ nằm ở `docs/RUNBOOK.md`, mục 3 ([#268](https://github.com/mliotlab/task_grp_intern261/pull/268)).

## 4. Judge và 20 mẫu mù

Dùng `eval.review --prepare-human` từ đúng kết quả ứng viên, tạo CSV 20 hàng không có điểm judge.
Khôi và Trọng tự điền 10 hàng mang tên mình, kiểm câu trả lời và KB, chấm mỗi dimension 0/1/2
và ghi lý do. Không đổi fingerprint, case ID, turn; không mở file judge trước khi chấm.
Model judge Qwen local chạy tự chấm chỉ là **exploratory**; cần mentor duyệt judge độc lập
hoặc chấp thuận phương pháp và xác nhận agreement.

```powershell
python -m eval.review --results var/s4-new-eval/results.jsonl --out var/s4-human --prepare-human
python -m eval.review --results var/s4-new-eval/results.jsonl --out var/s4-judge --judge-model '<approved-judge>' --judge-base-url 'http://127.0.0.1:11434/v1' --judge-structured
python -m eval.review --results var/s4-new-eval/results.jsonl --out var/s4-judge --human-csv var/s4-human/human.csv --compare-human
```

Đặt `JUDGE_API_KEY` qua môi trường nếu endpoint yêu cầu. Judge error không phải điểm 0.
Đọc `judge_summary.json` và `calibration.json`, báo cả số lượt đủ điều kiện, graded, error và
agreement/kappa. NFR-01 chỉ được nghiệm thu sau khi đủ 60 đánh giá và 20 mẫu người thật.
Mẫu cuối đã tạo: [human.csv](../eval/reports/s4/structured-v3-final/human-review-template/human.csv).
Chỉ dùng `--judge-structured` với endpoint hỗ trợ JSON schema.

## 5. Phần giao Trọng cho release

| Việc | Bằng chứng cần quay về |
| --- | --- |
| #118/#121 tích hợp | 4 E2E mock qua API + DB/UI, private tool arg spy, concurrency/idempotency, restart và isolation; Design v2 |
| #122 benchmark | 5 warm-up + 50 lượt, min/p50/p95/max, trace/cost theo model, hardware, commit, fixture; Test Plan section 6 |
| 10 mẫu do Trọng chấm | Cùng CSV mù, 10 điểm và lý do; phối hợp để đủ 20 rồi compare |
| Runbook / clean clone | 15 phút thực tế, cấu hình/rebuild index, xử lý lỗi/quota, lock phụ thuộc |
| Release Notes / WSR / Postmortem | Dùng bảng NFR & thí nghiệm trong report; không ghi đã đạt khi chưa có số liệu |
| Demo | 4 hội thoại bắt buộc, ticket thật trong admin, full eval và cost, video ≤5 phút |

Khôi cung cấp phần AI của demo: trả lời policy đổi trả + quote; xác minh order email sai/đúng; giải thích
guardrail, policy/handoff và hiện trạng fail của model. Trọng chạy Docker và UI, chứng minh DB lưu ticket.
Hai người phối hợp nộp tài liệu qua PR review độc lập, mỗi người ít nhất 2 PR merge và 2 review thực chất.

## 6. Giới hạn và quyết định release

Chất lượng phải được kiểm chứng bằng eval, không chọn prompt chỉ vì latency thấp. Kết quả cục bộ
chưa đại diện cho Docker hoặc máy mentor; cost local không chứa điện/thiết bị. Không tạo v1.0.0,
không đánh dấu issue Done khi thiếu acceptance/CI/approval hoặc tiêu chí NFR. Các nhánh thử nghiệm
và file report là đầu vào cho Sprint Review, không phải GitHub Release đã phát hành.

## 7. Nội dung Khôi cung cấp cho WSR-S4 / Release Notes / Postmortem

- **WSR — Tiến độ:** Khôi phục phần S3 còn thiếu trên main, full v1 model thật và các thử nghiệm
  có đối chứng, cache embedding, schema response/judge, hardening grounding; xem commit và bằng
  chứng trong Evaluation Report. Trạng thái Amber vì citation/correctness chưa đạt và human
  calibration chưa hoàn tất. Giờ làm cá nhân và link PR thực tế cập nhật khi Planning/review, không
  dùng giờ ước lượng như giờ thực hiện.
- **Release Notes — AI:** Những thay đổi đề xuất: đánh giá 60 ca/65 lượt, trace/CSV matched comparison,
  cache snapshot với pinned revision, cấu hình structured output opt-in, guardrail kiểm quote và
  đại lượng. Nêu model license Qwen Research License Agreement, E5 MIT và dữ liệu tự tạo;
  bảng NFR có mốc S2 và S4 trong Evaluation Report. Known limitations: độ chính xác/citation,
  judge cùng model chưa được xác nhận, formal latency và Docker pending. Trọng hoàn thiện cùng
  số liệu platform sau release gate.
- **Postmortem — AI (đóng góp, chờ retro):** Giữ versioned dataset, CI mock, kiểm receipt và quote;
  cần sửa việc merge PR stack mà base trung gian chưa vào main (nguyên nhân quy trình: thiếu bước
  verify file/commit trên main sau squash). Hành động: trước release, đối chiếu merge commit và
  acceptance trên main, chạy CI và dataset validation. Lỗi model phổ biến là chọn sai nguồn,
  quote không hợp lệ và trả số liệu không có căn cứ; giữ gate bảo thủ và lên kế hoạch thử trên dev set
  riêng. Cả nhóm chốt 5 Whys và hành động/người hạn thực tế trong buổi retro.
