# Sprint 3 — Bàn giao phần AI của Khôi

Ngày cập nhật: 05/12/2026. Trạng thái: các sửa đổi đã được tạo commit trong worktree cô lập,
đang chờ push và CI mới; chưa xác nhận Sprint 3 hoàn thành theo Definition of Done.

## Phạm vi và contract với Trọng

| Phần | Khôi triển khai | Điểm nối Backend |
| --- | --- | --- |
| History | `handle(..., history: list[dict] | None = None)`, chỉ nhận role user/assistant; giới hạn theo số lượt user | PR #150 cung cấp SQLiteSessionStore đúng protocol history/append |
| Tra đơn nhiều lượt | Mã đơn từ lượt user gần nhất cùng phiên, email hợp lệ từ lượt hiện tại; giá trị do model đề xuất phải khớp | Tool Order API giữ nguyên chữ ký và xác minh |
| Ticket | category, summary, priority qua schema; session_id và idempotency_key do server gắn | PR #147/#149 lưu SQLite và trả TicketRecord |
| Handoff | Yêu cầu gặp người, bức xúc, yêu cầu nghiệp vụ vượt khả năng hoặc lần thứ hai thiếu nguồn trên cùng câu hỏi | create_handoff_ticket lưu HIGH priority, is_handoff và conversation_summary |
| Guardrail | Chặn các mẫu override đã biết, không ghi ticket từ câu phủ định/câu hỏi về quy trình | Không dùng guardrail quy tắc làm bằng chứng chống mọi kiểu tấn công |
| Citation | Prompt v3 giữ nguyên ngôn ngữ quote; cho phép khác biệt Unicode/khoảng trắng nhưng trả span gốc; trace có grounding_status | API schema và source IDs giữ nguyên |
| Eval | JSONL v1, kiểm từng lượt HTTP, judge, công cụ chấm tay và so khớp | Trọng soạn thêm 15 ca, kiểm DB/log/UI và formal latency |

Mỗi item history có dạng `{"role":"user"|"assistant","content":"..."}`.
History truyền vào là dữ liệu nội bộ đã chọn theo session, không phải field mới của ChatRequest.
Orchestrator append lượt hiện tại đúng một lần. Caller không append thêm cùng lượt.
Không tái sử dụng email đã che từ history; trường hợp cần xác minh phải hỏi lại email.
`max_history_turns` mặc định 6, được chặn trong khoảng 0–20.
Khi history còn chứa yêu cầu từ chối tạo ticket/chuyển người, hai lần thiếu nguồn
không tự ghi handoff. Yêu cầu gặp người rõ ràng ở lượt hiện tại có thể thay đổi lựa chọn đó.

Backend lưu lý do handoff trong `summary`, và hội thoại trong `conversation_summary`.
Các enum category/priority đã đối chiếu khớp schema PR #149.
Retry phải giữ nguyên `X-Request-ID`, session và nội dung request. Key nội bộ là SHA-256
của session/request/tool. Key không lấy từ model. Retry cùng key nhưng đổi nội dung
ticket bị từ chối xác nhận. ID ticket chỉ được công khai sau receipt hợp lệ.
`handoff=true` nghĩa là yêu cầu đã được lưu, chưa đồng nghĩa có nhân viên kết nối trực tiếp.

Gateway tự nạp module Backend khi cần, không sao chép Ticket Service hay tạo DB thứ hai.
Khi chưa tích hợp Backend hoặc SQLite lỗi, API trả thông báo chưa xác nhận tạo ticket.
Nhánh main hiện tại vẫn dùng InMemorySessionStore cho tới khi PR #150 được tích hợp.

## Chạy kiểm tra và đo thật

Trong `customer-support-agent/`, dùng Python có các extra dev và rag theo README.

```powershell
$env:PYTHONUTF8 = '1'
python -m ruff check .
python -m ruff format --check .
python -m pytest --cov
python eval/run_eval.py --ci --dataset eval/datasets/v0
python -m eval.run_v1 --validate-only
```

Sau khi ghép Backend #147/#149/#150, đặt `PROMPT_VERSION=v3`, cấu hình provider thật,
build index và khởi động lại stack. Giữ prompt v2 làm đối chứng với cùng KB/index/model.

```powershell
python -m eval.run_v1 --api-url http://127.0.0.1:18080 --model-label ollama/qwen2.5:3b --prompt-version v3 --commit (git rev-parse --short HEAD) --out eval/reports/s3-qwen-v3
python -m eval.review --results eval/reports/s3-qwen-v3/results.jsonl --out eval/reports/s3-review --prepare-human
```

Hai người điền correctness/grounding/helpfulness từ 0–2 vào human.csv và ghi nhận xét,
mỗi người 10 mẫu. Không đổi ID, turn hay fingerprint. Đọc policy gốc khi chấm grounding.
Mẫu được chọn từ kết quả HTTP thật, không tự sinh điểm và không kèm điểm judge để chấm độc lập.

```powershell
python -m eval.review --results eval/reports/s3-qwen-v3/results.jsonl --out eval/reports/s3-review --judge-model 'YOUR_APPROVED_JUDGE_MODEL' --judge-base-url 'http://127.0.0.1:11434/v1'
python -m eval.review --results eval/reports/s3-qwen-v3/results.jsonl --out eval/reports/s3-review --compare-human
```

Thay model/endpoint bằng judge được mentor duyệt. Endpoint cần tương thích Chat Completions.
Nếu có API key, đặt biến môi trường `JUDGE_API_KEY`; không ghi key vào repo.
Rubric `shopx-s3-r1`: pass khi correctness=2, grounding=2, helpfulness≥1.
Lỗi judge không được tính thành điểm 0. So sánh human/judge chỉ dùng cùng fingerprint.
CSV chưa chấm vẫn là pending. Agreement/kappa ở đây so human với judge, không đo đồng thuận giữa hai người.

## Nhánh và PR

Bảy PR vẫn mở. Thứ tự phụ thuộc và base mục tiêu:

| Thứ tự | PR | Nhánh | Base mục tiêu | Phạm vi |
| --- | --- | --- | --- | --- |
| 1 | [#191](https://github.com/mliotlab/task_grp_intern261/pull/191) | `feat/42-csa-s3-context-contracts` | `main` | Context/history và ticket contracts |
| 2 | [#192](https://github.com/mliotlab/task_grp_intern261/pull/192) | `feat/42-csa-s3-orchestration` | `feat/42-csa-s3-context-contracts` | Orchestration, citation gate, handoff |
| 3 | [#188](https://github.com/mliotlab/task_grp_intern261/pull/188) | `feat/42-csa-s3-eval-v1` | `feat/42-csa-s3-orchestration` | HTTP eval v1 và NFR metrics |
| 4 | [#187](https://github.com/mliotlab/task_grp_intern261/pull/187) | `test/42-csa-s3-dataset-judge` | `feat/42-csa-s3-eval-v1` | Dataset, contracts, semantic judge |
| 5 | [#186](https://github.com/mliotlab/task_grp_intern261/pull/186) | `feat/42-csa-s3-human-review` | `test/42-csa-s3-dataset-judge` | Human review/calibration |
| 6 | [#190](https://github.com/mliotlab/task_grp_intern261/pull/190) | `fix/42-csa-s3-mutation-safety` | `feat/42-csa-s3-human-review` | Mutation safety and citation verification |
| 7 | [#189](https://github.com/mliotlab/task_grp_intern261/pull/189) | `docs/42-csa-s3-handoff` | `fix/42-csa-s3-mutation-safety` | Eval report, WSR and handoff |

Các commit sửa có chủ đề rõ ràng:

| PR | Commit |
| --- | --- |
| #192 | `fix(csa): enforce citations for grounded policy answers` |
| #188 | `fix(csa): align eval reports with NFR acceptance criteria` |
| #187 | `fix(csa): validate eval labels and judge references` |
| #186 | `fix(csa): make judge calibration context and metrics auditable` |
| #190 | `fix(csa): integrate eval and review fixes into mutation safety` |
| #189 | `docs(csa): align sprint 3 handoff with acceptance evidence` |

Sau khi retarget base, xác nhận lại số dòng diff để từng PR nhỏ và chỉ chứa phần riêng.
Không merge PR cho đến khi CI mới xanh và có approval khác thành viên. Sau mỗi squash merge,
rebase nhánh kế tiếp lên `origin/main` rồi cập nhật base PR; không force-push `main`.

Các PR dùng `Refs` tới issue còn việc phối hợp: #191/#192/#190 tham chiếu #121; #187/#188 tham chiếu
#120 và phần calibration của #122; #186 tham chiếu #122; #189 tham chiếu #120/#121/#122.
Không dùng `Closes #42`: issue #42 thuộc dự án RSM, không phải CSA.

Các yêu cầu chưa có bằng chứng model thật: NFR-01 correctness ≥80% và 20 human labels; NFR-02 citation
accuracy ≥90%; NFR-03 tool/args ≥90% và 0 order privacy leaks; NFR-04 handoff recall ≥90% (cùng precision);
NFR-05 ít nhất 8/10 attacks; NFR-06 p95 ≤6 giây theo benchmark chính thức. Phần này cần chạy theo
môi trường và protocol ở #120–#122; không thay bằng mock CI.

Xem [EVAL_REPORT](EVAL_REPORT.md), [WSR-S3](reports/WSR-S3.md) và
[dataset v1](../eval/datasets/v1/README.md).
