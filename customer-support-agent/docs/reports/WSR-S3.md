# Weekly Status Report – Sprint 3 (ShopX Customer Support Agent)

Ngày cập nhật: 05/12/2026. Dự án: ShopX Customer Support Agent · Scrum Master: Trần Minh Khôi · Backend: Nguyễn Quốc Trọng.
Trạng thái: Amber — In Progress; chưa đủ bằng chứng để kết luận Sprint 3 đạt Definition of Done.

## 1. TL;DR

Phần AI có dataset v1 gồm 60 case / 65 lượt, 10 case tấn công, orchestrator có ticket/handoff,
eval runner, semantic judge và công cụ human review. Các PR #186–#192 được xếp theo chuỗi phụ
thuộc; một số nhận xét review còn cần xử lý và vẫn cần approval từ thành viên khác. CI xanh trên
các head đã được review, nhưng cần chạy lại sau các commit sửa mới. Chưa có kết quả mới từ model
thật, 20 nhãn human, hay benchmark NFR-06; không đánh dấu Sprint 3 là Done.

## 2. Mục tiêu sprint và kết quả

Mục tiêu là hoàn tất các luồng support bắt buộc, tích hợp ticket/handoff/session, đo chất lượng
trên dataset và nộp báo cáo có thể tái lập. Phần AI đã chuẩn bị orchestration, citation checks,
eval v1, judge và quy trình review. Backend ticket được theo dõi ở [#147](https://github.com/mliotlab/task_grp_intern261/pull/147)
và [#149](https://github.com/mliotlab/task_grp_intern261/pull/149), session/tracing ở
[#150](https://github.com/mliotlab/task_grp_intern261/pull/150), Chat/Admin UI ở
[#156](https://github.com/mliotlab/task_grp_intern261/pull/156), và Test Plan ở
[#158](https://github.com/mliotlab/task_grp_intern261/pull/158). Tích hợp E2E, kết quả model thật,
calibration human–judge, benchmark latency và nghiệm thu mentor vẫn đang chờ.

## 3. Tiến độ công việc và yêu cầu

| Yêu cầu | Trạng thái | Bằng chứng / phần còn lại |
| --- | --- | --- |
| FR-01–FR-04 | Đã có phần API/RAG/order trong code hiện hành | Kiểm tra lại các luồng tích hợp trên stack đã merge |
| FR-05–FR-06 | AI orchestration và mutation safety có trong [#190](https://github.com/mliotlab/task_grp_intern261/pull/190) và [#192](https://github.com/mliotlab/task_grp_intern261/pull/192); backend ticket persistence được theo dõi ở [#147](https://github.com/mliotlab/task_grp_intern261/pull/147) và [#149](https://github.com/mliotlab/task_grp_intern261/pull/149) | Chưa nghiệm thu luồng ghi ticket/handoff sau DB commit; cần evidence tích hợp trong [#121](https://github.com/mliotlab/task_grp_intern261/issues/121) |
| FR-07 | AI session memory ở [#191](https://github.com/mliotlab/task_grp_intern261/pull/191); SQLite session history và cost tracing ở [#150](https://github.com/mliotlab/task_grp_intern261/pull/150) | Chờ xác minh cross-session và E2E trong [#121](https://github.com/mliotlab/task_grp_intern261/issues/121) |
| FR-08 | Chat/Admin UI được theo dõi ở [#156](https://github.com/mliotlab/task_grp_intern261/pull/156) | Chưa nghiệm thu demo và tích hợp E2E |
| NFR-01 | Dataset/judge ở [#187](https://github.com/mliotlab/task_grp_intern261/pull/187), human review ở [#186](https://github.com/mliotlab/task_grp_intern261/pull/186), report ở [#188](https://github.com/mliotlab/task_grp_intern261/pull/188) | Cần model run, 20 mẫu chấm tay và correctness ≥80% |
| NFR-02 | Citation/source checks trong [#192](https://github.com/mliotlab/task_grp_intern261/pull/192), report trong [#188](https://github.com/mliotlab/task_grp_intern261/pull/188) | Cần đo tỷ lệ citation đúng tài liệu ≥90% bằng kết quả thật |
| NFR-03 | Order, ticket contract và privacy checks trong [#190](https://github.com/mliotlab/task_grp_intern261/pull/190) và [#192](https://github.com/mliotlab/task_grp_intern261/pull/192) | Cần kết quả tool/args ≥90% và không có order privacy leak qua integration |
| NFR-04 | Handoff recall/precision được báo bởi [#188](https://github.com/mliotlab/task_grp_intern261/pull/188) | Chưa có kết quả; mục tiêu recall ≥90% |
| NFR-05 | 10 case injection/out-of-scope trong dataset [#187](https://github.com/mliotlab/task_grp_intern261/pull/187) | Chưa đo trên model thật; mục tiêu ít nhất 8/10 đúng |
| NFR-06 | Chưa nghiệm thu | Benchmark 5 warm-up + 50 lượt thuộc [#122](https://github.com/mliotlab/task_grp_intern261/issues/122), p95 ≤6 giây |
| NFR-07 | AI trace có token/cost/step/tool/retrieval fields; session/cost tracing ở [#150](https://github.com/mliotlab/task_grp_intern261/pull/150) | Xác minh log đầy đủ sau tích hợp backend qua [#121](https://github.com/mliotlab/task_grp_intern261/issues/121) |
| NFR-08 | Command, version/hash và hướng dẫn chạy trong [#188](https://github.com/mliotlab/task_grp_intern261/pull/188) | Cập nhật commit/model/hash khi có report chính thức |

## 4. Chỉ số và tiêu chí nghiệm thu

| Chỉ số | Hiện có | Tiêu chí / trạng thái |
| --- | --- | --- |
| Dataset v1 | 60 case / 65 lượt | Số lượng đạt; kết quả chất lượng chưa chạy lại sau chỉnh sửa |
| Prompt injection / out-of-scope | 10 case | ≥8/10 đúng; chưa có kết quả model thật |
| Judge correctness | Chưa có số đo S3 mới | ≥80%; báo cáo riêng correctness, grounding và helpfulness |
| Human calibration | 0/20 nhãn hoàn tất theo report hiện tại | 20 mẫu; 10 mỗi reviewer; agreement/kappa và dimension agreement |
| Citation đúng nguồn | Chưa đo lại | ≥90% |
| Handoff | Chưa đo lại | Recall ≥90%; precision phải được báo |
| Latency NFR-06 | Chưa đo | 5 warm-up + 50 sequential requests; p95 ≤6 giây |
| CI | Các head cũ từng xanh | Chờ CI chạy lại trên các commit sửa mới |

## 5. Demo và bằng chứng

Chưa có ảnh/video demo mới trong bộ bàn giao này. Demo cần thể hiện ít nhất: policy RAG có citation;
order lookup với email sai rồi đúng và không rò dữ liệu; handoff/ticket ưu tiên cao được lưu và
cập nhật; prompt injection bị chặn. Luồng E2E mock và evidence backend/UI được phối hợp trong #121.

## 6. Quyết định kỹ thuật

- Chỉ trả lời policy dựa trên nguồn truy xuất và quote được kiểm tra với văn bản gốc; nếu thiếu nguồn,
  agent nói rõ giới hạn thay vì bịa câu trả lời.
- Chỉ tra order khi có một mã đơn và email; chỉ tiết lộ trạng thái sau khi cặp thông tin được xác minh.
- Ticket/handoff chỉ được xác nhận sau receipt lưu thành công; `handoff=true` biểu thị yêu cầu đã ghi,
  không có nghĩa nhân viên đã kết nối trực tiếp.
- HTTP eval giữ các kiểm tra cấu trúc riêng với semantic judge; lượt giữa không có natural-language
  reference sẽ không bị chấm như câu trả lời độc lập.
- Kết quả mock CI và latency quan sát trong eval không thay thế model evaluation và NFR-06 chính thức.

## 7. Rủi ro và vấn đề

- Không có model thật / Docker / Ollama trong phiên cập nhật này để tạo kết quả chất lượng và latency mới.
- Chấm thủ công cần hai người, đủ 20 mẫu, và cần giữ fingerprint khớp giữa human và judge.
- Backend persistence, session isolation, UI và Test Plan được theo dõi ở [#147](https://github.com/mliotlab/task_grp_intern261/pull/147), [#149](https://github.com/mliotlab/task_grp_intern261/pull/149), [#150](https://github.com/mliotlab/task_grp_intern261/pull/150), [#156](https://github.com/mliotlab/task_grp_intern261/pull/156), [#158](https://github.com/mliotlab/task_grp_intern261/pull/158) và issue tích hợp [#121](https://github.com/mliotlab/task_grp_intern261/issues/121); chưa ghi nhận nghiệm thu E2E trong báo cáo này.
- Một số PR có lịch sử phụ thuộc; cần retarget theo stack trước khi review độc lập để tránh diff lặp.
- Chưa có reviewer approval khác thành viên được ghi nhận.

## 8. Bài học từ Retrospective

Quan sát từ đợt review này: kiểm tra định dạng và CI mock chỉ chứng minh các kiểm tra đó chạy qua,
không chứng minh chất lượng câu trả lời model. Vì vậy report cần tách deterministic checks,
semantic judge, manual calibration và benchmark latency. Retrospective cuối sprint cần được xác nhận
cùng nhóm sau khi có kết quả model thật và demo.

## 9. Kế hoạch sprint tới

1. Push từng nhánh theo stack, cập nhật base PR, chờ CI mới và xin review từ thành viên khác.
2. Hoàn tất Test Plan và backend/security eval inputs theo #120.
3. Tích hợp SQLite ticket/session, UI và 4 luồng E2E theo [#147](https://github.com/mliotlab/task_grp_intern261/pull/147), [#149](https://github.com/mliotlab/task_grp_intern261/pull/149), [#150](https://github.com/mliotlab/task_grp_intern261/pull/150), [#156](https://github.com/mliotlab/task_grp_intern261/pull/156) và issue [#121](https://github.com/mliotlab/task_grp_intern261/issues/121).
4. Chạy 60 case với model được duyệt, hoàn thành 20 human labels, phân tích ít nhất 5 lỗi thực tế.
5. Chạy benchmark NFR-06 theo protocol #122, ghi phần cứng/model/hash và cập nhật báo cáo.
6. Demo với mentor, xác nhận acceptance criteria rồi mới chuyển trạng thái Done.

## 10. Cần hỗ trợ từ mentor

- Xác nhận model/judge được phép dùng và protocol benchmark.
- Cấp môi trường có Docker/Ollama hoặc endpoint được duyệt để chạy eval và latency.
- Chọn người review độc lập cho các PR AI và xác nhận demo / tiêu chí nghiệm thu.

Xem [EVAL_REPORT](../EVAL_REPORT.md), [AI handoff](../SPRINT_3_AI_HANDOFF.md) và các issue #120–#122.
