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
| ERA-40 – Queue/Vector ADRs | Huy Hoàng | Chưa Done | [#80](https://github.com/mliotlab/task_grp_intern261/pull/80), [#83](https://github.com/mliotlab/task_grp_intern261/pull/83), [#84](https://github.com/mliotlab/task_grp_intern261/pull/84) | Các PR #80/#83/#84 mở sau mốc chốt (tại 27/11 chưa merge trên main). |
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

**Carry-over Sprint 1 (trạng thái tại mốc 27/11):** ERA-8 ([#49](https://github.com/mliotlab/task_grp_intern261/pull/49) merge 26/11; [#65](https://github.com/mliotlab/task_grp_intern261/pull/65) chưa merge tại mốc); ERA-11 ([#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50) merge 23–27/11; [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) chưa merge tại mốc); ERA-12 ([#67](https://github.com/mliotlab/task_grp_intern261/pull/67) mở 27/11, chưa merge); ERA-18 ([#35](https://github.com/mliotlab/task_grp_intern261/pull/35) chưa merge tại mốc); ERA-13 & ERA-14 ([#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69) merge 27/11).

## 4. Chỉ số

- **Issue hoàn thành / cam kết lúc Planning: 3/19 (15,79%).** Gồm ERA-37, ERA-38 và ERA-39 (phạm vi Dense Top-K ban đầu); phần mở rộng Hybrid thuộc S3, ở [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) mentor mới ghi nhận thay đổi và yêu cầu cập nhật ADR-0007 (chưa phải approval hoàn tất). Không tính issue phát sinh, carry-over S1 hoặc PR merge sau 27/11.
- **PR merged vào main (23–27/11): 10 PR** ([#27](https://github.com/mliotlab/task_grp_intern261/pull/27), [#30](https://github.com/mliotlab/task_grp_intern261/pull/30), [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#34](https://github.com/mliotlab/task_grp_intern261/pull/34), [#37](https://github.com/mliotlab/task_grp_intern261/pull/37), [#49](https://github.com/mliotlab/task_grp_intern261/pull/49), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52), [#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69)); thời gian tới review đầu tiên trung bình **23,47 giờ** (9/10 PR).
- **CI pass rate trên main: 100% (6/6 runs)** — Backend 5/5 ([#52](https://github.com/mliotlab/task_grp_intern261/actions/runs/45955861312), [#50](https://github.com/mliotlab/task_grp_intern261/actions/runs/45953579662), [#49](https://github.com/mliotlab/task_grp_intern261/actions/runs/45772063821), [#32](https://github.com/mliotlab/task_grp_intern261/actions/runs/45195465551), [#37](https://github.com/mliotlab/task_grp_intern261/actions/runs/45189360995)) và Frontend 1/1 ([#34](https://github.com/mliotlab/task_grp_intern261/actions/runs/45211459476)); mọi nhánh: Backend 17/19, Frontend 3/3.
- **Test coverage & chất lượng tại mốc S2:** Coverage không xác minh được trong kỳ (số 82% ở WSR cũ thuộc [CI run 46180733024](https://github.com/mliotlab/task_grp_intern261/actions/runs/46180733024) ngày 29/11); Eval v0 15 câu và RAG Spike đã merge nhưng chưa có bằng chứng NFR-01/02/03.
- **Giờ làm theo thành viên:** Gia Bảo 11h; Huy Hoàng 11h; Hoàng Nhân 11h; Gia Huy 10h45; **tổng 43h45**.

## 5. Demo

RAG Spike ([#69](https://github.com/mliotlab/task_grp_intern261/pull/69)) và Ingestion Worker ([#52](https://github.com/mliotlab/task_grp_intern261/pull/52)) đã merge tại mốc chốt nhưng chỉ là bằng chứng thành phần; **chưa có demo Walking Skeleton E2E từ bản clone mới** tại mốc 27/11.

## 6. Quyết định kỹ thuật

- **Queue & Vector Store (ERA-40):** Chọn Redis + RQ ([#83](https://github.com/mliotlab/task_grp_intern261/pull/83)) và PostgreSQL + pgvector ([#84](https://github.com/mliotlab/task_grp_intern261/pull/84)); hoàn tất sau mốc 27/11.
- **Embedding & Retrieval (ERA-11 / ERA-39):** Chọn local E5 mặc định (ADR-0004) và mở rộng từ Dense Top-K sang Hybrid Retrieval (`Dense + BM25 + RRF`, [#72](https://github.com/mliotlab/task_grp_intern261/pull/72)), đồng bộ trong ADR-0007 ([#38](https://github.com/mliotlab/task_grp_intern261/pull/38)).
- **LLM & Agent Pipeline (ERA-12 / ERA-43 / ERA-46):** Dùng LangChain `gemini-3.5-flash-lite` ([#67](https://github.com/mliotlab/task_grp_intern261/pull/67), [#82](https://github.com/mliotlab/task_grp_intern261/pull/82)) và Python Pipeline Runner ([#92](https://github.com/mliotlab/task_grp_intern261/pull/92)).
- **Reliability (ERA-55):** Bổ sung Reconciler và retry status theo NFR-04 ([#94](https://github.com/mliotlab/task_grp_intern261/pull/94)).

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng / Khả năng | Hướng xử lý | Phụ trách | Trạng thái |
|---|---|---|---|---|---|
| R1 | Chưa nghiệm thu Walking Skeleton E2E trên web | H / H | Hoàn tất `ERA-56` (`GET /v1/chunks/{chunk_id}`) và chạy Docker web E2E (`ERA-52` Part B) | Cả nhóm | Open |
| R2 | Thiếu bằng chứng E2E Playwright 3 luồng chính & kiểm thử độ tin cậy | H / M | Thực hiện `ERA-68` và `ERA-71` (Playwright E2E + nâng `fail_under = 70`) | Gia Bảo, Gia Huy | Open |
| R3 | Chưa đo đầy đủ NFR-01/02/03 & thiếu `started_at`/`finished_at` tách queue wait | M / M | Tập 30 câu + Eval (`ERA-65..67`), migration `started_at`/`finished_at` (R10) & load test (`ERA-72`) | Hoàng Nhân, Huy Hoàng, Gia Bảo | Open |
| R4 | PR còn mở từ cuối Sprint 2 chưa khép (`#95` ADR-0005, `#126` ERA-41) | M / M | R4/R2 xử lý review và merge đầu Sprint 3 | Gia Huy, Huy Hoàng | Open |
| R5 | NFR-03: Hybrid Retrieval dựng lại corpus/BM25 mỗi lần truy vấn | H / M | Tối ưu batch & tái sử dụng/cache index BM25 (`ERA-61`), benchmark trước/sau | Huy Hoàng | Open |
| R6 | Quota Gemini embedding 80 đoạn/phút (ước tính cũ cho PDF 100 trang) | L / L | Đã đóng theo ADR-0004 (mặc định E5 local); chuyển sang đo benchmark ingestion E5 thật (`ERA-62`) | Huy Hoàng | Closed |

## 8. Bài học từ Retrospective

**Giữ:** PR review, CI, liên kết Jira–GitHub và phối hợp tích hợp.  
**Cần sửa:** Tích hợp sớm theo critical path; kiểm soát scope change; xử lý feedback tồn đọng; thu thập evidence ngay khi merge; chốt báo cáo đúng kỳ và nộp đúng hạn.

**Action items Sprint 3:**

| Hành động | Owner | Deadline (UTC+7) | Kết quả cần đạt |
|---|---|---|---|
| Hoàn tất `GET /v1/chunks/{chunk_id}`, `ERA-57/58/59` và migration `started_at`/`finished_at` (R10) | Gia Bảo | 03/12 | Các API FR-02/06/08/10 và migration R10 merge |
| Hoàn tất `ERA-41` (`#126`), `ERA-60/61/62/65/74` (DOCX/MD, tối ưu BM25, 30 câu, Eval Report) | Huy Hoàng | 04/12 | Pipeline ingestion mở rộng, index BM25 tối ưu & số liệu benchmark |
| Hoàn tất `ERA-63/64/66/67` (`plan`/`extract`, Eval Harness, Audit 30 câu) | Hoàng Nhân | 04/12 | Full 5-step pipeline & kết quả audit NFR-01/02 |
| Hoàn tất `#95` (`ADR-0005`), `ERA-52` Part B, `ERA-69..73` (UI, Export, Playwright, `fail_under=70`, Test Plan) | Gia Huy | 04/12 | E2E Playwright 3 luồng xanh, CI `fail_under=70` & Test Plan |
| Cập nhật Jira/PR/worklog cuối ngày và nộp `WSR-S3` (`ERA-75`) đúng hạn | Cả nhóm; Hoàng Nhân chốt WSR | 12:00, 04/12 | Evidence đồng bộ DoD; `WSR-S3` nộp đúng cutoff |

## 9. Kế hoạch sprint tới (Sprint 3 – Feature & Evaluate)

**Goal:** Hoàn thiện đầy đủ các FR mức Must & Should theo spec Mục 7, triển khai full Research Pipeline (`plan`/`extract`), kiểm thử 3 tầng (unit/integration/Playwright E2E) và đo lường NFR-01/02/03 (dựa trên Jira Sprint 3 gồm 20 work items mới và carry-over chưa merge).

| Mã issue | Hạng mục công việc | Phụ trách | Phạm vi / Ghi chú |
|---|---|---|---|
| `ERA-53` ([#95](https://github.com/mliotlab/task_grp_intern261/pull/95)), `ERA-41` ([#126](https://github.com/mliotlab/task_grp_intern261/pull/126)), `ERA-52` (Part B) | Carry-over S2 còn mở: ADR-0005, Ingestion Smoke & Docker Web E2E | Gia Huy, Huy Hoàng (+ Nhân) | Khép dứt điểm phần còn lại của Walking Skeleton |
| `ERA-56` | Citation Source (`GET /v1/chunks/{chunk_id}`) & Collection DELETE API | Gia Bảo (R1) | FR-06 (Must); bỏ stub `501` |
| `ERA-59`, `ERA-60` | Upload validation & Ingestion cho `.docx`, `.md` | Gia Bảo (R1), Huy Hoàng (R2) | FR-02 (Must) |
| `ERA-61`, `ERA-63`, `ERA-64` | Hybrid Retrieval batch + tối ưu BM25; `plan` & `extract` 5 bước | Huy Hoàng (R2), Hoàng Nhân (R3) | FR-05 (Must, R8 trong DESIGN v1) |
| `ERA-57`, `ERA-58`, `ERA-69` | Research History & Search API (`GET /v1/research`), Cancel/Retry API & UI | Gia Bảo (R1), Gia Huy (R4) | FR-08, FR-10 (Should) |
| `ERA-70` | Export báo cáo Markdown & PDF | Gia Huy (R4) | FR-09 (Should) |
| `ERA-68` | Reliability & Authorization Verification + cột `started_at`/`finished_at` | Gia Bảo (R1) | NFR-04, R10 trong DESIGN v1 |
| `ERA-62`, `ERA-72` | Ingestion 100-trang benchmark & API/Research Load Testing | Huy Hoàng (R2), Gia Huy (R4) | NFR-03 |
| `ERA-71`, `ERA-73` | Playwright E2E (3 luồng chính) & CI (`fail_under = 70` PR riêng, R6), Test Plan | Gia Huy (R4) | NFR-07, 3-tier testing |
| `ERA-65`, `ERA-66`, `ERA-67`, `ERA-74` | Dataset 30 câu, Eval Harness, Citation Audit & Evaluation Report | Huy Hoàng (R2), Hoàng Nhân (R3) | NFR-01, NFR-02 |
| `ERA-75` | WSR-S3 & Sprint Review | Hoàng Nhân *(cập nhật assignee trên Jira)* | Tổng kết Sprint 3 (04/12) |

## 10. Cần hỗ trợ từ mentor

- **Duyệt kế hoạch & phương án giảm tải (nếu cần):** Nhóm cam kết làm đủ toàn bộ **FR Must** (`FR-01` → `FR-07`), kiểm thử 3 tầng và đo NFR. Với tổng khối lượng lớn (20 task mới + carry-over đến 04/12), nếu đến 03/12 thiếu capacity cho tất cả mục **Should**, nhóm ưu tiên giữ `FR-10` (hủy/chạy lại) và `FR-08` (lịch sử), xin anh duyệt trước phương án dự phòng **dời `FR-09` (`ERA-70` – Export)** nếu không kịp *(nhóm không tự cắt bất kỳ mục Must nào)*.
- Review các PR còn đang mở (`#95` ADR-0005, `#126` ERA-41) khi nhóm xử lý xong feedback.
- Xác nhận tiêu chí nghiệm thu benchmark cho `R5` (`ERA-61`) và load test `NFR-03` (`ERA-72`).
