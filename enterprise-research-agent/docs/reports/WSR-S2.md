# Weekly Status Report – Sprint 2 (23/11 – 30/11/2026)

Dự án: Enterprise Research Agent (ERA) 

Scrum Master: Nguyễn Hoàng Nhân 
 
Trạng thái: **Red**

## 1. TL;DR

Nhóm đã hoàn thành các thành phần nền tảng gồm Database, JWT Authentication, Collection/Upload API, Redis Queue, Ingestion Worker, Embedding Persistence, Hybrid Retrieval và LangChain LLM Adapter.

Các công việc còn lại tập trung vào hoàn thiện Research API/Worker, tích hợp Frontend, chạy và bổ sung các kiểm thử còn thiếu, thu thập bằng chứng nghiệm thu, đồng thời hoàn thiện Agent Design ADR và DESIGN.md v1 để sớm mở PR; phần lớn tài liệu đang ở trạng thái Review do chờ mentor phản hồi và phê duyệt.

Sprint Goal chưa đạt tại thời điểm báo cáo; nhóm cam kết hoàn thiện các phần còn thiếu trong ngày Chủ nhật 29/11/2026.

## 2. Sprint goal và kết quả

**Goal:** Xây dựng luồng tối thiểu chạy xuyên suốt trong Docker: đăng nhập → upload tài liệu → gửi câu hỏi → nhận báo cáo có trích dẫn trên web.

**Kết quả: Không đạt** – Các thành phần nền tảng đã hoàn thành nhưng chưa nghiệm thu toàn bộ luồng Walking Skeleton tại thời điểm báo cáo.

**Exit criteria:**

- [ ] Demo luồng tối thiểu từ một bản clone mới bằng `docker compose up`.
- [ ] Có test cho truy cập trái phép: đã có test ownership của Collection/Document API, cần hoàn thiện và xác nhận phạm vi Research API.
- [ ] CI build image cho mọi service: chưa đủ bằng chứng kiểm thử toàn hệ thống.

## 3. Tiến độ công việc

| Issue | Người phụ trách | Trạng thái | PR | Ghi chú |
|---|---|---|---|---|
| ERA-32 – DB & JWT Authentication | Gia Bảo | Done | [#71](https://github.com/mliotlab/task_grp_intern261/pull/71) | Đã merge |
| ERA-33 – Collection & Upload API | Gia Bảo | Done | [#85](https://github.com/mliotlab/task_grp_intern261/pull/85) | Đã merge; Hoàng Nhân thực hiện PR |
| ERA-34 – Research API | Gia Bảo | Review | TBD | Chờ review và merge |
| ERA-35 – Auth Tests, OpenAPI & Design | Gia Bảo | To Do | — | Hoàn thiện kiểm thử, DESIGN.md v1 và OpenAPI |
| ERA-37 – Redis Queue & Ingestion Worker | Huy Hoàng | Done | [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) | Đã triển khai và merge |
| ERA-38 – Embedding Persistence | Huy Hoàng | Done | [#32](https://github.com/mliotlab/task_grp_intern261/pull/32) | Đã triển khai và merge chung với Embedding Baseline |
| ERA-39 – Retrieval | Huy Hoàng | Done | [#72](https://github.com/mliotlab/task_grp_intern261/pull/72) | Hybrid Retrieval: Dense + BM25 + RRF |
| ERA-40 – Queue & Vector Store ADRs | Huy Hoàng | Review | [#83](https://github.com/mliotlab/task_grp_intern261/pull/83), [#84](https://github.com/mliotlab/task_grp_intern261/pull/84) | Chờ mentor duyệt |
| ERA-41 – Ingestion Smoke Test | Huy Hoàng | In Progress | [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69), [#85](https://github.com/mliotlab/task_grp_intern261/pull/85) | Đã có test thành phần; bổ sung smoke test qua Redis RQ thực tế |
| ERA-43 – LLM Adapter | Hoàng Nhân | Done | [#82](https://github.com/mliotlab/task_grp_intern261/pull/82) | LangChain, Gemini/Mock, retry và error handling |
| ERA-44 – Research Worker | Hoàng Nhân | In Progress | TBD | Đã lập implementation plan, đang triển khai |
| ERA-45 – Worker & Citation Tests | Hoàng Nhân | To Do | — | Phụ thuộc ERA-44 |
| ERA-46 – Agent Design ADR | Hoàng Nhân | In Progress | TBD | Đang hoàn thiện, sẽ sớm mở PR |
| ERA-47 – WSR-S2 & Demo | Hoàng Nhân | In Progress | TBD | Đã soạn WSR, chuyển Review khi mở PR |
| ERA-49 – Login UI | Gia Huy | In Progress | TBD | Đã có thiết kế UI nội bộ |
| ERA-50 – Upload UI | Gia Huy | To Do | — | Tích hợp Upload API |
| ERA-51 – Research & Citation UI | Gia Huy | In Progress | TBD | Đã có thiết kế UI nội bộ |
| ERA-52 – Docker Compose & CI Smoke | Gia Huy | To Do | — | Chạy smoke test và xác nhận CI |
| ERA-53 – Frontend ADR | Gia Huy | To Do | — | Hoàn thiện tài liệu ADR |
| ERA-55 – Reconciler & Retry Status | Gia Bảo | To Do | — | Task phát sinh nhằm hoàn thiện NFR-04 |

**Công việc chuyển tiếp từ Sprint 1:**

- ERA-8: API Contract đã merge tại [#49](https://github.com/mliotlab/task_grp_intern261/pull/49); vẫn ở Review, chờ xác nhận các tiêu chí còn lại.
- ERA-11: Implementation đã merge tại [#32](https://github.com/mliotlab/task_grp_intern261/pull/32) và [#50](https://github.com/mliotlab/task_grp_intern261/pull/50); ADR đang Review tại [#38](https://github.com/mliotlab/task_grp_intern261/pull/38).
- ERA-12 và ERA-18 đang Review, chờ mentor phản hồi và phê duyệt.
- ERA-13 và ERA-14 đã Done ([#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69)).

Các issue ở Review chưa được tính Done theo Definition of Done.

## 4. Chỉ số

- **Issue hoàn thành / cam kết:** 6/19 theo backlog Sprint 2 ban đầu; 6/20 (30%) nếu tính cả ERA-55 phát sinh.
- **Carry-over Sprint 1:** 2/6 Done, 4/6 Review.
- **Tiến độ tổng thể trên Sprint 2 Board:** 8/26 issue Done (30,77%).
- **Phân bố trạng thái:** 8 Done, 6 Review, 6 In Progress, 6 To Do. Trong đó, 5/6 issue đang Review là tài liệu, ADR và WSR đang chờ mentor phản hồi hoặc phê duyệt.
- **Pull Request merged:** 8 PR ghi nhận trong kỳ ([#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52), [#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69), [#71](https://github.com/mliotlab/task_grp_intern261/pull/71), [#72](https://github.com/mliotlab/task_grp_intern261/pull/72), [#82](https://github.com/mliotlab/task_grp_intern261/pull/82), [#85](https://github.com/mliotlab/task_grp_intern261/pull/85)). Trong đó, #32, #68 và #69 thuộc công việc chuyển tiếp từ Sprint 1.
- **Thời gian review trung bình:** 13,85 giờ (Thời gian review trực tiếp từ dữ liệu GitHub CLi) .
- **CI pass rate trên main:** 100% (23/11–29/11/2026, theo kết quả workflow đã kiểm tra).
- **Test coverage (Backend):** 82% (Unit + Integration), vượt mục tiêu Sprint 2 (≥ 40%).
- **Kết quả kiểm thử:** 174 passed, 3 skipped, 0 failed.
- **Test evidence:** [ERA Backend CI #46](https://github.com/mliotlab/task_grp_intern261/actions/runs/46180733024/job/141089443439).
- **Chỉ số sản phẩm:** NFR-07 đạt 82% backend coverage; Eval v0 gồm 15 câu hỏi và RAG Spike đã hoàn thành. Các NFR còn lại sẽ được đánh giá đầy đủ trong Sprint 3; chưa đủ số liệu cùng phạm vi để so sánh định lượng với Sprint 1.
- **Giờ làm theo thành viên (ước tính):** Gia Bảo: 11h; Huy Hoàng: 11h; Hoàng Nhân: 11h; Gia Huy: 10h45. Tổng: **43h45** 
## 5. Demo

Đã có RAG Spike tại [PR #69](https://github.com/mliotlab/task_grp_intern261/pull/69) và các PR triển khai thành phần nền tảng tại mục 3.

Các thành phần Database, Authentication, Upload API, Redis Queue, Ingestion Worker, Embedding Persistence, Hybrid Retrieval và LLM Adapter đã được triển khai.

ERA-41 đang bổ sung bằng chứng kiểm thử luồng:

`PDF Upload → Redis RQ → Ingestion Worker → Parsing → Chunking → Embedding → PostgreSQL → READY`

**Demo Walking Skeleton:** Chưa hoàn thành tại thời điểm báo cáo; nhóm sẽ bổ sung ảnh demo sau khi hoàn tất tích hợp và kiểm thử E2E trong ngày 29/11/2026.

## 6. Quyết định kỹ thuật

- Sử dụng Redis RQ để quản lý tác vụ bất đồng bộ và PostgreSQL + pgvector để lưu trữ dữ liệu/vector. ADR đang Review tại [#83](https://github.com/mliotlab/task_grp_intern261/pull/83), [#84](https://github.com/mliotlab/task_grp_intern261/pull/84).
- Sử dụng Hybrid Retrieval kết hợp Dense Search, BM25 và RRF ([#72](https://github.com/mliotlab/task_grp_intern261/pull/72)).
- Sử dụng LangChain LLM Adapter với Gemini và Mock Provider, hỗ trợ bounded retry và error handling ([#82](https://github.com/mliotlab/task_grp_intern261/pull/82)).
- Agent Design ADR (ERA-46): định hướng Python Pipeline Runner kết hợp LangChain, triển khai Retrieve → Write → Verify Citations trong Sprint 2 và mở rộng Plan/Extract/Verify trong Sprint 3.
- Bổ sung ERA-55 để triển khai Reconciler và chuẩn hóa trạng thái retry của Ingestion Worker theo DESIGN.md §4.1, §4.5.

Agent Design ADR và DESIGN.md v1 đang được hoàn thiện, nhóm sẽ sớm mở PR để mentor review.

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng (H/M/L) | Khả năng (H/M/L) | Hướng xử lý | Người phụ trách | Trạng thái |
|---|---|---|---|---|---|---|
| R1 | Chưa nghiệm thu Walking Skeleton E2E; UI đã có thiết kế nội bộ nhưng chưa ghi nhận code push | H | H | Ưu tiên hoàn thiện Research API/Worker, Frontend và Docker integration | Cả nhóm | Open |
| R2 | Queue và retry đã triển khai; còn edge case khi mất hoặc kẹt job | H | M | ERA-55 triển khai Reconciler, chuẩn hóa retry status và phối hợp ERA-44 | Gia Bảo + R2/R3 | Mitigating |
| R3 | Đã có kiểm thử thành phần; còn thiếu bằng chứng tích hợp Redis thật và Docker E2E | H | M | Chạy và bổ sung test ERA-35/41/45/52, lưu log và CI evidence | Cả nhóm | Mitigating |
| R4 | Đã có bounded retry và Mock Adapter; còn rủi ro quota và chất lượng citation khi tích hợp | M | M | Hoàn thiện ERA-44/45, kiểm tra citation và đo NFR ở Sprint 3 | Hoàng Nhân | Mitigating |
| R5 | Tài liệu, ADR và WSR đang chờ mentor review | M | H | Ưu tiên review theo dependency, xử lý feedback | Cả nhóm | Open |

## 8. Bài học từ Retrospective

**Giữ:** Quy trình Pull Request, Code Review, CI và liên kết giữa Jira với GitHub; phối hợp giữa các thành viên để hoàn thành các module nền tảng.

**Cần sửa:** Tích hợp các module sớm hơn, bổ sung bằng chứng kiểm thử ngay khi hoàn thành chức năng và cập nhật trạng thái Jira kịp thời.

**Hành động:** Ưu tiên các task nằm trên critical path, thực hiện smoke test sớm, hạn chế trùng lặp kiểm thử và cập nhật đầy đủ PR/test evidence theo Definition of Done.



## 9. Kế hoạch sprint tới

**Goal:** Hoàn thành các FR mức Must và Should; thực hiện kiểm thử ba tầng (Unit Test, Integration Test và End-to-End Test); đo đầy đủ các chỉ tiêu NFR theo Requirement Specification.

**Issue cam kết:** Cập nhật danh sách issue và link Jira sau khi hoàn tất Sprint 3 Planning, thống nhất phạm vi công việc và capacity của từng thành viên.

Nhóm ưu tiên hoàn thiện các phần Sprint 2 còn thiếu trong ngày Chủ nhật 29/11/2026 trước khi chuyển sang Sprint 3.

## 10. Cần hỗ trợ từ mentor

- Review và phê duyệt các tài liệu, ADR và WSR còn đang mở: ERA-8, ERA-11, ERA-12, ERA-18 và ERA-40.
- Review WSR-S2, Agent Design ADR và DESIGN.md v1 sau khi nhóm mở PR.
- Góp ý phạm vi Sprint 3 sau khi nhóm hoàn tất Sprint Planning.

Nhóm cam kết bổ sung các phần Sprint 2 còn thiếu trong ngày 29/11/2026 và tiếp tục xử lý feedback từ mentor.