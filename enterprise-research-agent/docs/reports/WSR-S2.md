# Weekly Status Report – Sprint 2 (23/11–27/11/2026)

**Dự án:** Enterprise Research Agent (ERA)  
**Scrum Master:** Nguyễn Hoàng Nhân  
**Trạng thái:** **Red**  
**Mốc chốt:** Cuối ngày 27/11/2026.  
**Hạn nộp:** 12:00 thứ Sáu, 27/11/2026.  
**Tình trạng nộp:** Nộp trễ. PR WSR-S2 [#87](https://github.com/mliotlab/task_grp_intern261/pull/87) được mở lúc 04:14 ngày 29/11/2026.  
**Cập nhật:** 01/12/2026.

## 1. TL;DR

Sprint 2 không đạt Sprint Goal. Tại mốc chốt 27/11, nhóm đã hoàn thành ERA-37 (Ingestion Worker), ERA-38 (Embedding Persistence) và phạm vi Dense Retrieval Top-K ban đầu của ERA-39, đồng thời merge các deliverable chuyển tiếp từ Sprint 1 (embedding/retrieval baseline, API contract, eval dataset, RAG spike). Các phần Database/JWT, Upload API, Research API/Worker, LLM Adapter, Hybrid Retrieval và Frontend chưa có PR tương ứng merge vào main tại mốc chốt. Chưa có demo Walking Skeleton end-to-end và chưa đáp ứng đủ exit criteria.

Scrum Master chưa nộp WSR đúng hạn. Các kết quả thực hiện từ 28/11 trở đi được ghi nhận vào Sprint 3, không tính ngược vào Sprint 2.

## 2. Sprint goal và kết quả

**Goal:** Xây dựng luồng tối thiểu chạy xuyên suốt trong Docker: đăng nhập → upload tài liệu → gửi câu hỏi → nhận báo cáo có trích dẫn trên web.

**Kết quả: Không đạt (Red).**

**Exit criteria:**

- [ ] Demo luồng tối thiểu từ một bản clone mới bằng `docker compose up`: chưa có bằng chứng.
- [ ] Test người dùng A không đọc được dữ liệu của B: chưa có bằng chứng nghiệm thu đầy đủ các API bảo vệ tại mốc chốt.
- [ ] CI build image cho mọi service: CI thành phần đã xanh trên main, nhưng chưa có bằng chứng đầy đủ cho toàn bộ service.

## 3. Tiến độ công việc

Bảng phản ánh kết quả tại cuối ngày 27/11. PR sau mốc chốt chỉ là tham chiếu để theo dõi carry-over, không phải bằng chứng Done của Sprint 2. Trạng thái dưới đây là phân loại theo bằng chứng PR/CI, không phải bản sao trạng thái Jira lịch sử.

| Issue | Người phụ trách | Kết quả tại mốc S2 | PR tham chiếu | Ghi chú |
|---|---|---|---|---|
| ERA-32 – DB/JWT | Gia Bảo | Chưa Done | [#71](https://github.com/mliotlab/task_grp_intern261/pull/71) | PR mở và merge sau mốc (28/11). |
| ERA-33 – Collection/Upload API | Gia Bảo | Chưa Done | [#85](https://github.com/mliotlab/task_grp_intern261/pull/85) | Hoàng Nhân thực hiện; merge sau mốc (29/11). |
| ERA-34 – Research API | Gia Bảo | Chưa Done | [#86](https://github.com/mliotlab/task_grp_intern261/pull/86) | PR mở và merge sau mốc (29/11). |
| ERA-35 – Auth Tests/OpenAPI/Design | Gia Bảo | Chưa Done | [#93](https://github.com/mliotlab/task_grp_intern261/pull/93) | Auth tests merge 30/11; phần OpenAPI/Design theo dõi tiếp ở S3. |
| ERA-37 – Redis Queue/Ingestion Worker | Huy Hoàng | Done | [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) | Merge 27/11, review APPROVED và CI pass; smoke E2E theo dõi riêng ở ERA-41. |
| ERA-38 – Embedding Persistence | Huy Hoàng | Done | [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) | Dùng chung implementation/test với ERA-11, đạt AC persistence và integration test pgvector. |
| ERA-39 – Retrieval | Huy Hoàng | Done (Dense) | [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50); mở rộng: [#72](https://github.com/mliotlab/task_grp_intern261/pull/72) | Dense Top-K đạt trong kỳ qua #32/#50; phần mở rộng Hybrid (#72) merge 28/11 thuộc S3. |
| ERA-40 – Queue/Vector ADRs | Huy Hoàng | Chưa Done | [#80](https://github.com/mliotlab/task_grp_intern261/pull/80), [#83](https://github.com/mliotlab/task_grp_intern261/pull/83), [#84](https://github.com/mliotlab/task_grp_intern261/pull/84) | Các PR mở sau mốc (#84 merge 30/11, #83 còn mở). |
| ERA-41 – Ingestion Smoke Test | Huy Hoàng | Chưa Done | [#51](https://github.com/mliotlab/task_grp_intern261/pull/51), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) | Đã có test thành phần ở #52, chưa có PR/bằng chứng smoke E2E toàn tuyến. |
| ERA-43 – LLM Adapter | Hoàng Nhân | Chưa Done | [#82](https://github.com/mliotlab/task_grp_intern261/pull/82) | Merge sau mốc (29/11). |
| ERA-44 – Research Worker | Hoàng Nhân | Chưa Done | [#89](https://github.com/mliotlab/task_grp_intern261/pull/89), [#90](https://github.com/mliotlab/task_grp_intern261/pull/90) | Merge sau mốc (29/11). |
| ERA-45 – Worker/Citation Tests | Hoàng Nhân | Chưa Done | [#99](https://github.com/mliotlab/task_grp_intern261/pull/99) | Merge sau mốc (30/11). |
| ERA-46 – Agent Design ADR | Hoàng Nhân | Chưa Done | [#92](https://github.com/mliotlab/task_grp_intern261/pull/92) | PR mở sau mốc (29/11). |
| ERA-47 – WSR-S2/Demo | Hoàng Nhân | Chưa Done | [#87](https://github.com/mliotlab/task_grp_intern261/pull/87) | WSR nộp trễ (29/11); chưa có demo E2E tại mốc chốt. |
| ERA-49 – Login UI | Gia Huy | Chưa Done | [#96](https://github.com/mliotlab/task_grp_intern261/pull/96) | Merge sau mốc (30/11). |
| ERA-50 – Upload UI | Gia Huy | Chưa Done | [#97](https://github.com/mliotlab/task_grp_intern261/pull/97) | PR mở sau mốc (29/11). |
| ERA-51 – Research/Citation UI | Gia Huy | Chưa Done | [#98](https://github.com/mliotlab/task_grp_intern261/pull/98) | PR mở sau mốc (29/11). |
| ERA-52 – Compose/CI Smoke | Gia Huy (Hoàng Nhân làm Part A) | Chưa Done | [#111](https://github.com/mliotlab/task_grp_intern261/pull/111) | PR Part A (Docker backend) mở 30/11; FE và full Walking Skeleton chưa nghiệm thu. |
| ERA-53 – Frontend ADR | Gia Huy | Chưa Done | [#95](https://github.com/mliotlab/task_grp_intern261/pull/95) | PR mở sau mốc (29/11). |

**Issue phát sinh ngoài cam kết:** ERA-55 (Reconciler/Retry Status, Gia Bảo) — chưa Done tại mốc chốt, [#94](https://github.com/mliotlab/task_grp_intern261/pull/94) merge 30/11 (không tính vào mẫu số 19).

**Carry-over Sprint 1:** ERA-8 ([#49](https://github.com/mliotlab/task_grp_intern261/pull/49) merge 26/11; [#65](https://github.com/mliotlab/task_grp_intern261/pull/65) còn mở); ERA-11 ([#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50) merge 23–27/11; ADR [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) còn feedback); ERA-12 ([#67](https://github.com/mliotlab/task_grp_intern261/pull/67) còn mở); ERA-18 ([#35](https://github.com/mliotlab/task_grp_intern261/pull/35) còn mở); ERA-13 & ERA-14 ([#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69) merge 27/11).

## 4. Chỉ số

- **Issue hoàn thành / cam kết lúc Planning: 3/19 (15,79%).** Gồm ERA-37, ERA-38 và ERA-39 (phạm vi Dense Top-K ban đầu); phần mở rộng Hybrid thuộc S3, ở [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) mentor mới ghi nhận thay đổi và yêu cầu cập nhật ADR-0007 (chưa phải approval hoàn tất). Không tính issue phát sinh, carry-over S1 hoặc PR merge sau 27/11.
- **PR merged vào main (23–27/11): 10 PR** ([#27](https://github.com/mliotlab/task_grp_intern261/pull/27), [#30](https://github.com/mliotlab/task_grp_intern261/pull/30), [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#34](https://github.com/mliotlab/task_grp_intern261/pull/34), [#37](https://github.com/mliotlab/task_grp_intern261/pull/37), [#49](https://github.com/mliotlab/task_grp_intern261/pull/49), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52), [#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69)); thời gian tới review đầu tiên trung bình **23,47 giờ** (9/10 PR).
- **CI pass rate trên main: 100% (6/6 runs)** — Backend 5/5 ([#52](https://github.com/mliotlab/task_grp_intern261/actions/runs/45955861312), [#50](https://github.com/mliotlab/task_grp_intern261/actions/runs/45953579662), [#49](https://github.com/mliotlab/task_grp_intern261/actions/runs/45772063821), [#32](https://github.com/mliotlab/task_grp_intern261/actions/runs/45195465551), [#37](https://github.com/mliotlab/task_grp_intern261/actions/runs/45189360995)) và Frontend 1/1 ([#34](https://github.com/mliotlab/task_grp_intern261/actions/runs/45211459476)); mọi nhánh: Backend 17/19, Frontend 3/3.
- **Test coverage & chất lượng tại mốc S2:** Coverage không xác minh được trong kỳ (số 82% ở WSR cũ thuộc [CI run 46180733024](https://github.com/mliotlab/task_grp_intern261/actions/runs/46180733024) ngày 29/11); Eval v0 15 câu và RAG Spike đã merge nhưng chưa có bằng chứng NFR-01/02/03.
- **Giờ làm theo thành viên:** Gia Bảo 11h; Huy Hoàng 11h; Hoàng Nhân 11h; Gia Huy 10h45; **tổng 43h45**.

## 5. Demo

RAG Spike ([#69](https://github.com/mliotlab/task_grp_intern261/pull/69)) và Ingestion Worker ([#52](https://github.com/mliotlab/task_grp_intern261/pull/52)) đã merge tại mốc chốt nhưng chỉ là bằng chứng thành phần; **chưa có demo Walking Skeleton E2E từ bản clone mới** tại mốc 27/11.

## 6. Quyết định kỹ thuật

- **Queue & Vector Store (ERA-40):** Chọn Redis + RQ và PostgreSQL + pgvector; ADR còn mở tại [#83](https://github.com/mliotlab/task_grp_intern261/pull/83) / merge sau mốc [#84](https://github.com/mliotlab/task_grp_intern261/pull/84).
- **Embedding & Retrieval (ERA-11 / ERA-39):** Mở rộng từ Dense Top-K sang Hybrid Retrieval (`Dense + BM25 + RRF`, [#72](https://github.com/mliotlab/task_grp_intern261/pull/72) merge 28/11) để hỗ trợ truy xuất từ khóa NIST; ở [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) mentor ghi nhận thay đổi và yêu cầu đồng bộ ADR-0007 (R2 đang cập nhật ADR-0004/0007 chờ duyệt lại).
- **LLM & Agent Pipeline (ERA-12 / ERA-43 / ERA-46):** Dùng LangChain `gemini-3.5-flash-lite` và Python Pipeline Runner; theo dõi ở [#67](https://github.com/mliotlab/task_grp_intern261/pull/67), [#82](https://github.com/mliotlab/task_grp_intern261/pull/82), [#92](https://github.com/mliotlab/task_grp_intern261/pull/92).
- **Reliability (ERA-55):** Tách issue phát sinh cho Reconciler và retry status theo NFR-04 ([#94](https://github.com/mliotlab/task_grp_intern261/pull/94) merge 30/11).

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng / Khả năng | Hướng xử lý | Phụ trách | Trạng thái |
|---|---|---|---|---|---|
| R1 | Chưa nghiệm thu Walking Skeleton E2E | H / H | Hoàn thiện `GET /v1/chunks/{chunk_id}`, ghép UI và chạy Docker E2E | Cả nhóm | Open |
| R2 | Job có nguy cơ kẹt/mất khi worker crash | H / M | Hoàn thiện và kiểm thử recovery với `ReconcilingWorker` (ERA-55) | Gia Bảo + R2/R3 | Open |
| R3 | Thiếu bằng chứng tích hợp Redis thật, phân quyền và Docker E2E | H / M | ERA-35/41/45/52; lưu log/CI evidence | Cả nhóm | Open |
| R4 | Quota LLM và chất lượng citation chưa được đánh giá đủ | M / M | Bounded retry, kiểm chứng quota AI Studio, đo NFR-01/02/03 | Hoàng Nhân | Open |
| R5 | Tài liệu ADR tồn đọng feedback (#38 từ 23/11, #65, #67) | M / H | Owner xử lý dứt điểm feedback và request review lại | Huy Hoàng, Gia Bảo, Hoàng Nhân | Open |
| R6 | NFR-03: Hybrid Retrieval dựng lại corpus/BM25 mỗi lần truy vấn (review #72) | H / M | Benchmark corpus NIST, đo p95 và tái sử dụng/cache index | Huy Hoàng | Open |
| R7 | NFR-03: Gemini embedding giới hạn 80 đoạn/phút (ước tính #38: PDF 100 trang ~300 chunks mất ~3,75 phút) | H / H | Đo thực tế PDF 100 trang và đánh giá local `e5` | Huy Hoàng | Open |

## 8. Bài học từ Retrospective

**Giữ:** PR review, CI, liên kết Jira–GitHub và phối hợp tích hợp.  
**Cần sửa:** Tích hợp sớm theo critical path; kiểm soát scope change; xử lý feedback tồn đọng; thu thập evidence ngay khi merge; chốt báo cáo đúng kỳ và nộp đúng hạn.

**Action items Sprint 3:**

| Hành động | Owner | Deadline (UTC+7) | Kết quả cần đạt |
|---|---|---|---|
| Chốt commitment S3 và đối chiếu đồng bộ ADR-0007 với Design Doc | Hoàng Nhân + Huy Hoàng | 01/12 | Danh sách cam kết S3 và đối chiếu scope change ERA-39 |
| Implement `GET /v1/chunks/{chunk_id}` (FR-06) và xử lý tồn đọng API/Design (#65, ERA-35) | Gia Bảo | 02/12 | PR endpoint chunks và test evidence phân quyền |
| Xử lý feedback #38 (ADR-0004/0007), bổ sung AC ERA-38, benchmark R6/R7 | Huy Hoàng | 03/12 | PR ADR đạt duyệt và số liệu benchmark p95/throughput |
| Hoàn tất ADR-0003 (#67), ADR-0010 (#92) và chạy đánh giá NFR-01/02/03 | Hoàng Nhân | 03/12 | ADR được duyệt và báo cáo kết quả eval 30 câu |
| Hoàn thiện UI (#97/#98/#95) và chạy fresh-clone Docker E2E (#111 Part A/B) | Gia Huy + Hoàng Nhân | 03/12 | Video/log demo Walking Skeleton trên web và CI xanh |
| Cập nhật PR, CI, Jira và nộp WSR-S3 đúng hạn | Cả nhóm; Hoàng Nhân chốt WSR | 12:00, 04/12 | Evidence đồng bộ DoD; WSR-S3 nộp đúng cutoff |

## 9. Kế hoạch sprint tới (Sprint 3)

**Goal:** Hoàn thiện đầy đủ Walking Skeleton end-to-end trên Docker (gồm cả `GET /v1/chunks/{chunk_id}` và giao diện citation), hoàn tất các PR tài liệu tồn đọng và nghiệm thu bộ tiêu chí chất lượng/hiệu năng NFR-01/02/03.

**Issue cam kết Sprint 3** ([ERA Backlog](https://hoangnhanbkag.atlassian.net/jira/software/projects/ERA/boards/2/backlog)):

| Phạm vi / Issue cam kết | Người phụ trách | Mục tiêu hoàn thành |
|---|---|---|
| API Backend còn thiếu (`GET /v1/chunks/{chunk_id}` – FR-06 Must; `ERA-35`; `ERA-8` #65) | Gia Bảo (R1) | Bỏ stub `501` để UI mở đoạn nguồn trích dẫn; hoàn tất Design Doc v1 và test phân quyền |
| Retrieval, Ingestion & ADRs (`ERA-38/40/41`, `ERA-11` #38, benchmark R6/R7) | Huy Hoàng (R2) | Hoàn tất ADR-0002/0004/0007/0009, smoke ingestion và đo p95/throughput |
| Research Worker, ADRs & Evaluation (`ERA-43/44/45/46`, `ERA-12` #67, `ERA-18` #35, Eval NFR-01/02/03) | Hoàng Nhân (R3) | Merge toàn bộ pipeline/tests/ADR và hoàn tất đánh giá 30 câu + WSR-S3 |
| Frontend UI & Docker E2E (`ERA-50` #97, `ERA-51` #98, `ERA-53` #95, `ERA-52` #111 Part A & Part B) | Gia Huy (R4) + Hoàng Nhân (hỗ trợ ERA-52) | Merge Upload/Research UI và nghiệm thu fresh-clone `docker compose up` trên web |

## 10. Cần hỗ trợ từ mentor

- Góp ý thứ tự ưu tiên và phạm vi Sprint 3 sau khi nhóm chốt danh sách cam kết trên.
- Review lại các PR tài liệu sau khi nhóm xử lý xong feedback (#35, #38, #65, #67, #92, #95).
- Xác nhận phương pháp đo và ngưỡng nghiệm thu benchmark cho R6/R7 (NFR-03).
