# ShopX — Evaluation report, Sprint 3

Người phụ trách: Trần Minh Khôi. Ngày 03/12/2026. Trạng thái: local verification,
chưa đủ bằng chứng nghiệm thu chất lượng model và kết thúc sprint.

## Đối chứng Sprint 2

Baseline Ollama qwen2.5:3b / prompt v2 / commit 70ecc1c do Khôi chạy ngày 30/11:
30 ca, 19 thuộc S2, 12 đạt kiểm tra, 7 không đạt citation, 11 thuộc S3.
Citation 4/11; tool name/count 19/19, gồm cả kỳ vọng không gọi tool;
verified order 3/3; privacy thiếu/sai xác minh 4/4; no-source 1/1.
Observed p95 2095.3 ms có warm-up, chưa phải phép đo NFR-06 chính thức.
Chưa có chấm ngữ nghĩa bằng judge. Bảy ca cần đo lại là pol-002/102/103/104/106/109/110.
`ord-106` là ca tạo ticket một lượt, không phải ca hội thoại nhiều lượt.

## Bằng chứng local Sprint 3

Windows, Python 3.12.10. Ruff kiểm theo target Python 3.11 của repo.

| Kiểm tra | Kết quả đã chạy |
| --- | --- |
| AI checkout, chưa có module Backend | 104 test đạt; module integration skip vì thiếu dependency |
| Cùng checkout với snapshot module SQLite từ PR #149/#150 | 110 test đạt, gồm 6 test integration SQLite/HTTP |
| Coverage runtime AI/API trên checkout | 92%; khi kiểm cùng snapshot SQLite: 93% |
| S2 mock CI qua route thật | 10/10; citation 5/5; tool arguments qua spy 10/10 |
| Schema/data v1 | 60 ca / 65 lượt; 10 ca attack; mọi source ID tồn tại |
| Ruff lint và format | Đạt sau thay đổi |
| S3 với Qwen thật, 60 ca | Chưa đo |
| LLM-as-judge thật | Chưa đo |
| 20 mẫu do hai người chấm tay | Chưa chấm |
| NFR-06, 5 warm-up + 50 lượt | p95 55,017 giây, chưa đạt (Trọng đo ngày 15/12, xem bảng bên dưới) |

Kiểm thử SQLite dùng đúng các module Backend ở PR đang mở, không gộp chúng vào nhánh AI:
repository blob c788da9, schemas 0290ac6, service f907a09, sessions 195fff4.
Kiểm việc lưu và truy xuất ticket, retry cùng request chỉ có một row, tách session,
lưu high priority/reason/summary, che email, history qua restart và lỗi DB không báo thành công.
Coverage 93% là coverage runtime trong cấu hình kiểm chung, không phải tuyên bố coverage toàn bộ Backend.

### NFR-06 và NFR-07 chính thức (Trọng đo ngày 15/12/2026)

Nguồn: `scripts/benchmark_nfr06.py` và mục 6.2 của Test Plan trong [#259](https://github.com/mliotlab/task_grp_intern261/pull/259), tag `nfr06-20261215T101350Z`.
Intel Core i7-7600U (2 nhân, 4 luồng), RAM 7,9 GB, CPU-only; Ollama qwen2.5:3b Q4_K_M, digest
`357c53fb659c`, prompt v2, top_k 4, max output 512. 5 lượt warm-up bị loại, 50 lượt tuần tự, 0 lỗi HTTP.

| Chỉ số | Kết quả | Ngưỡng |
| --- | --- | --- |
| Min / p50 / mean | 7,795 / 29,223 / 28,594 giây | Không có |
| **p95 (phần tử 48/50)** | **55,017 giây** | ≤6 giây: **chưa đạt** |
| Max | 86,852 giây | Không có |
| Token vào mỗi lượt (trung bình, min–max) | 666,9 (475–809); tổng 33.345 | NFR-07 |
| Token ra mỗi lượt (trung bình, min–max) | 156,6 (49–512); tổng 7.829 | NFR-07 |
| Chi phí API | $0 (Ollama local) | Trong ngân sách |
| Trace khớp | 50/50 | Đủ trường NFR-07 |

Bước LLM trung bình 28.465,1 ms, chiếm 99,5% độ trễ; retrieve 99,9 ms, grounding 0,8 ms,
guardrail_in 0,1 ms. Nút thắt là suy luận trên CPU. Không so trực tiếp số này với observed p95 đo trên
máy có GPU, vì khác phần cứng và cách đo.

## Cách diễn giải kết quả

v1 kiểm từng lượt, exact tool name/count, handoff/ticket ID, trace ID, privacy,
source ID và snippet đối chiếu độc lập với KB local. Những kiểm tra này chưa chứng minh
câu trả lời đúng ngữ nghĩa. Judge chấm correctness/grounding/helpfulness theo rubric riêng.
Không lấy tỷ lệ citation hay mock CI làm độ chính xác model.

HTTP không thấy email tool arguments đã che, DB row count, log hay durability.
Những phần đó cần test/spies của AI và Backend. Không đánh dấu đã đo từ response cuối.
Phép đo latency v1 bỏ thời gian kiểm source local, vẫn có warm-up và không thay benchmark của Trọng.
Mỗi lượt HTTP lỗi vẫn được giữ trong kết quả, không bị loại khỏi số ca không đạt.

Tập v0 và KB giữ nguyên hash đối chứng:
- Dataset v0: c99ffe127fea1f740e422d4cdd108637b7b8db69146d9db4e97e98f441ff44ad
- KB: 7c3235805fb25a9fb141c36f8c985993a7e62509ab0f9e119df9565b7e7f8bb8

## Những bước cần có trước nghiệm thu

1. Review/merge các nhánh AI và Backend, có CI GitHub xanh và approval.
2. Chạy lại v0 bằng v2/v3 trên cùng model/index để đối chiếu bảy lỗi citation.
3. Chạy 60 ca v1 với provider thật, ghi commit/model/prompt/hash và phân tích lỗi.
4. Hai người chấm thật mỗi người 10 mẫu, so judge với human và báo agreement/kappa.
5. Merge E2E test của Trọng ([#257](https://github.com/mliotlab/task_grp_intern261/pull/257)); đo lại NFR-06 sau tối ưu.

Backend sinh ticket ID qua MAX(seq)+1; race khi tạo đồng thời và retry cùng key đã có test
`test_concurrent_*` trong `tests/test_tickets.py` trên main.
AI xác nhận an toàn khi DB lỗi, nhưng không coi kiểm retry tuần tự là bằng chứng cho concurrency.
Phiên này Docker daemon và Ollama không sẵn sàng, GitHub connector chỉ đọc được.
Chưa xác nhận giảm bảy lỗi citation hay đạt NFR bằng model thật.

Lệnh chạy và mẫu bàn giao nằm trong [SPRINT_3_AI_HANDOFF](SPRINT_3_AI_HANDOFF.md).


## Cập nhật review ngày 05/12/2026

Đợt review code đã sửa citation gate theo trạng thái grounding, yêu cầu mọi document ID kỳ vọng
phải được cite, bỏ semantic judge cho lượt giữa không có natural-language reference, báo cáo riêng
handoff recall/precision và attack checks, sửa case `ord-203`, bổ sung validation cho ticket expectations,
và đưa context nhiều lượt vào CSV human review. Các thay đổi này chưa có model run mới tại thời điểm ghi.

Các số test/coverage trong phần bằng chứng local phía trên là kết quả ngày 03/12 trên snapshot lúc đó;
không xác nhận các commit sửa ngày 05/12. Cần chạy lại CI và model eval trước khi dùng số liệu làm nghiệm thu.

Báo cáo cuối cần ghi ít nhất năm lỗi quan sát được từ lần chạy thật, gồm dữ liệu case, output, loại lỗi,
nguyên nhân và cách xử lý. Chưa điền ví dụ giả định vào mục lỗi; kết quả thật vẫn đang chờ.
