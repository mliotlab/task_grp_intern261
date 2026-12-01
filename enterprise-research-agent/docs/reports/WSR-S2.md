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
| ERA-32 – DB/JWT | Gia Bảo | Chưa Done | [#71](https://github.com/mliotlab/task_grp_intern261/pull/71) | PR mở 28/11 01:10; merge 28/11 22:10 (S3). |
| ERA-33 – Collection/Upload API | Gia Bảo | Chưa Done | [#85](https://github.com/mliotlab/task_grp_intern261/pull/85) | PR do Hoàng Nhân thực hiện; merge 29/11 02:21 (S3). |
| ERA-34 – Research API | Gia Bảo | Chưa Done | [#86](https://github.com/mliotlab/task_grp_intern261/pull/86) | PR mở 29/11 02:36; merge 29/11 20:52 (S3). |
| ERA-35 – Auth Tests/OpenAPI/Design | Gia Bảo | Chưa Done | [#93](https://github.com/mliotlab/task_grp_intern261/pull/93) | PR authorization tests merge 30/11; không đồng nghĩa toàn bộ issue đã Done. |
| ERA-37 – Redis Queue/Ingestion Worker | Huy Hoàng | Done* | [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) | Merge 27/11 14:03; review APPROVED và CI nhánh PR/main pass. Smoke E2E theo ERA-41 còn thiếu. |
| ERA-38 – Embedding Persistence | Huy Hoàng | Done* | [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) | Implementation và test embedding dùng chung với ERA-11; Nhóm xác nhận đạt AC riêng của ERA-38, bao gồm persistence và integration test PostgreSQL/pgvector. Không có PR riêng mang mã ERA-38. |
| ERA-39 – Retrieval | Huy Hoàng | Done* (phạm vi ban đầu) | [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50); mở rộng: [#70](https://github.com/mliotlab/task_grp_intern261/pull/70), [#72](https://github.com/mliotlab/task_grp_intern261/pull/72) | Dense Top-K và test đã có trong ERA-11 theo xác nhận Scrum Master; Hybrid Retrieval (Dense + BM25 + RRF) là phần mở rộng, #72 merge 28/11 23:41 (S3). Mentor ghi nhận thay đổi và yêu cầu cập nhật ADR-0007 tại #38 sau Sprint; R2 đã phản hồi cập nhật baseline Hybrid. Không tính phần Hybrid vào kết quả S2; xem mục 6. |
| ERA-40 – Queue/Vector ADRs | Huy Hoàng | Chưa Done | [#80](https://github.com/mliotlab/task_grp_intern261/pull/80), [#83](https://github.com/mliotlab/task_grp_intern261/pull/83), [#84](https://github.com/mliotlab/task_grp_intern261/pull/84) | Các PR mở sau Sprint; #80 đóng không merge, #84 merge 30/11, #83 còn mở tại thời điểm đối chiếu. |
| ERA-41 – Ingestion Smoke Test | Huy Hoàng | Chưa Done | [#51](https://github.com/mliotlab/task_grp_intern261/pull/51), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) (ERA-37) | ERA-41 liên kết ERA-37. #51 là PR unit test ingestion, đóng không merge độc lập ngày 27/11; #52 có kiểm thử thành phần theo xác nhận của Scrum Master. Chưa có PR/evidence riêng chứng minh smoke test toàn tuyến đạt toàn bộ AC ERA-41. |
| ERA-43 – LLM Adapter | Hoàng Nhân | Chưa Done | [#82](https://github.com/mliotlab/task_grp_intern261/pull/82) | Merge 29/11 01:37 (S3). |
| ERA-44 – Research Worker | Hoàng Nhân | Chưa Done | [#89](https://github.com/mliotlab/task_grp_intern261/pull/89), [#90](https://github.com/mliotlab/task_grp_intern261/pull/90) | Cả hai phần merge 29/11 (S3). |
| ERA-45 – Worker/Citation Tests | Hoàng Nhân | Chưa Done | [#99](https://github.com/mliotlab/task_grp_intern261/pull/99) | Merge 30/11 09:23 (S3). |
| ERA-46 – Agent Design ADR | Hoàng Nhân | Chưa Done | [#92](https://github.com/mliotlab/task_grp_intern261/pull/92) | PR mở 29/11 (S3). |
| ERA-47 – WSR-S2/Demo | Hoàng Nhân | Chưa Done | [#87](https://github.com/mliotlab/task_grp_intern261/pull/87) | WSR PR mở 29/11 04:14, nộp trễ; chưa có demo E2E tại mốc chốt. |
| ERA-49 – Login UI | Gia Huy | Chưa Done | [#96](https://github.com/mliotlab/task_grp_intern261/pull/96) | Merge 30/11 20:32 (S3). |
| ERA-50 – Upload UI | Gia Huy | Chưa Done | [#97](https://github.com/mliotlab/task_grp_intern261/pull/97) | PR mở 29/11 (S3). |
| ERA-51 – Research/Citation UI | Gia Huy | Chưa Done | [#98](https://github.com/mliotlab/task_grp_intern261/pull/98) | PR mở 29/11 (S3). |
| ERA-52 – Compose/CI Smoke | Gia Huy (assignee); Hoàng Nhân (thực hiện Part A) | Chưa Done | [#111](https://github.com/mliotlab/task_grp_intern261/pull/111) | Part A do Hoàng Nhân thực hiện, PR mở 30/11 (S3); đã kiểm thử luồng backend bằng Docker theo review, chưa kiểm thử luồng frontend và chưa nghiệm thu full Walking Skeleton. |
| ERA-53 – Frontend ADR | Gia Huy | Chưa Done | [#95](https://github.com/mliotlab/task_grp_intern261/pull/95) | PR mở 29/11 (S3). |


**Issue phát sinh ngoài commitment ban đầu:** ERA-55 (Reconciler/Retry Status), Gia Bảo; chưa Done tại mốc chốt, [#94](https://github.com/mliotlab/task_grp_intern261/pull/94) merge 30/11. Ghi riêng, không cộng vào mẫu số 19.

**Công việc chuyển tiếp Sprint 1 (theo danh sách trong WSR cũ):**

- ERA-8: API contract [#49](https://github.com/mliotlab/task_grp_intern261/pull/49) merge 26/11; Design Doc PR [#65](https://github.com/mliotlab/task_grp_intern261/pull/65) còn mở tại mốc chốt.
- ERA-11: implementation [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50) merge 23/11 và 27/11; ADR [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) chưa hoàn tất, đang chờ nhóm xử lý feedback từ 23/11.
- ERA-12: ADR LLM [#67](https://github.com/mliotlab/task_grp_intern261/pull/67) mở 27/11, chưa merge.
- ERA-18: WSR-S1 [#35](https://github.com/mliotlab/task_grp_intern261/pull/35) còn mở, cần xử lý feedback.
- ERA-13 và ERA-14: [#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69) đã merge và có peer approval ngày 27/11; ghi nhận deliverable đã merge, không cộng vào tỷ lệ hoàn thành commitment Sprint 2.

## 4. Chỉ số

- **Issue hoàn thành / cam kết lúc Planning: 3/19 (15,79%).** Tử số gồm ERA-37, ERA-38 và ERA-39 theo phạm vi Dense Top-K ban đầu, dựa trên PR/CI và xác nhận AC của Scrum Master (mục 3); mốc chốt cuối ngày 27/11. Phần Hybrid đã được mentor approve theo ADR004. Không tính issue phát sinh, carry-over S1 hoặc PR merge sau Sprint.
- **Pull Request merged vào main:** 10 PR của ERA trong khoảng 23–27/11 : [#37](https://github.com/mliotlab/task_grp_intern261/pull/37), [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#27](https://github.com/mliotlab/task_grp_intern261/pull/27), [#34](https://github.com/mliotlab/task_grp_intern261/pull/34), [#30](https://github.com/mliotlab/task_grp_intern261/pull/30), [#49](https://github.com/mliotlab/task_grp_intern261/pull/49), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50), [#52](https://github.com/mliotlab/task_grp_intern261/pull/52), [#68](https://github.com/mliotlab/task_grp_intern261/pull/68), [#69](https://github.com/mliotlab/task_grp_intern261/pull/69). Trong đó #52 mang mã issue S2; #32/#50 mang mã ERA-11 nhưng cũng là evidence dùng chung cho ERA-38 và phạm vi Dense ban đầu của ERA-39. Các PR còn lại thuộc công việc chuyển tiếp hoặc bổ sung. Số PR merge không đồng nghĩa số issue đạt DoD.
- **Thời gian review trung bình:** 23,47 giờ (từ lúc mở PR đến review đầu tiên của người thật trước merge; 9/10 PR có review trong dữ liệu xuất, loại #37 không có review ghi nhận). Bao gồm PR mở trước Sprint nhưng merge trong Sprint; không phải thời gian đến final approval.
- **CI pass rate trên main:** 100% (6/6 workflow runs: Backend 5/5, Frontend 1/1). Tính trên các run được xuất trong kỳ, gồm cả các lần chạy liên quan carry-over. Tổng mọi nhánh: Backend 17/19, Frontend 3/3. Bằng chứng main:
  - Backend: [#52](https://github.com/mliotlab/task_grp_intern261/actions/runs/45955861312), [#50](https://github.com/mliotlab/task_grp_intern261/actions/runs/45953579662), [#49](https://github.com/mliotlab/task_grp_intern261/actions/runs/45772063821), [#32](https://github.com/mliotlab/task_grp_intern261/actions/runs/45195465551), [#37](https://github.com/mliotlab/task_grp_intern261/actions/runs/45189360995).
  - Frontend: [#34](https://github.com/mliotlab/task_grp_intern261/actions/runs/45211459476).
- **Test coverage tại mốc S2:** Chưa xác minh được giá trị từ log CI trong kỳ. Số 82% (174 passed, 3 skipped theo WSR cũ) gắn với [CI run 46180733024](https://github.com/mliotlab/task_grp_intern261/actions/runs/46180733024) khởi chạy 29/11 lúc 02:21, thuộc S3. Metadata xác nhận workflow thành công.
- **Chỉ số sản phẩm:** Eval v0 15 câu hỏi và RAG Spike đã merge; chưa đủ bằng chứng nghiệm thu Walking Skeleton và các NFR ở mốc S2.
- **Giờ làm theo thành viên :** Gia Bảo 11h; Huy Hoàng 11h; Hoàng Nhân 11h; Gia Huy 10h45; tổng 43h45. 

## 5. Demo

RAG Spike [#69](https://github.com/mliotlab/task_grp_intern261/pull/69) và Ingestion Worker [#52](https://github.com/mliotlab/task_grp_intern261/pull/52) đã merge tại mốc chốt. Đây là bằng chứng thành phần, chưa thay thế demo Walking Skeleton.

**Demo Walking Skeleton tại mốc S2:** Chưa có bằng chứng kiểm thử full skeleton từ bản clone mới. 

**Cập nhật sau Sprint (S3, không tính vào S2):** ERA-52 Part A [#111](https://github.com/mliotlab/task_grp_intern261/pull/111) do Hoàng Nhân thực hiện đã kiểm thử luồng backend đầy đủ bằng Docker: đăng nhập qua API → upload PDF → ingestion → gửi câu hỏi → nhận báo cáo có citation; reviewer xác nhận chạy với API và hai worker thật thành công. PR còn mở tại thời điểm xuất dữ liệu. Frontend chưa tích hợp đầy đủ (#97/#98 chưa merge), chưa chạy kiểm thử frontend end-to-end và chưa có bằng chứng full Walking Skeleton trên web.

## 6. Quyết định kỹ thuật

- Redis RQ và PostgreSQL + pgvector là hướng thiết kế đã xác định; ADR của ERA-40 chưa merge tại mốc chốt.
- Embedding và Dense Top-K baseline của ERA-11 đã merge qua [#32](https://github.com/mliotlab/task_grp_intern261/pull/32), [#50](https://github.com/mliotlab/task_grp_intern261/pull/50); ADR-0004 và ADR-0007 tại [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) chưa hoàn tất review.
- **Thay đổi phạm vi ERA-39:** WSR-S1 và ADR-0007 ban đầu ưu tiên Dense Retrieval Top-K cho Walking Skeleton, để Hybrid/BM25 sau Sprint 2. Phạm vi Dense ban đầu đã hoàn thành qua PR dùng chung của ERA-11 theo xác nhận của Scrum Master. R2 sau đó mở rộng implementation thành Hybrid Retrieval (Dense + BM25 + RRF); PR [#70](https://github.com/mliotlab/task_grp_intern261/pull/70) mở 28/11, sau đó được thay bằng [#72](https://github.com/mliotlab/task_grp_intern261/pull/72), merge 28/11. Người thực hiện: R2 – Huy Hoàng. Lý do kỹ thuật: bổ sung truy xuất từ khóa cho mã/thuật ngữ NIST và hợp nhất với semantic retrieval. R1 – Gia Bảo review và approve implementation #72 sau Sprint. Trong phản hồi tại PR [#38](https://github.com/mliotlab/task_grp_intern261/pull/38) sau Sprint, mentor Trần Phan Đăng Khôi ghi nhận phạm vi Hybrid đã thay đổi và yêu cầu cập nhật ADR-0007 cho khớp với code; R2 phản hồi đã cập nhật Hybrid Retrieval (Dense + BM25 + RRF) thành retrieval baseline của Walking Skeleton. Đây là bằng chứng mentor ghi nhận thay đổi và yêu cầu đồng bộ tài liệu. Hướng triển khai hiện tại và kế hoạch S3 sử dụng Hybrid Retrieval; giữ Dense Top-K trong báo cáo chỉ để phản ánh phạm vi Planning ban đầu.
- LangChain LLM Adapter và Python Pipeline Runner là hướng triển khai; PR tương ứng ERA-43/44/46 mở hoặc merge sau mốc chốt nên được theo dõi ở S3.
- ERA-55 phát sinh để hoàn thiện Reconciler và retry status theo NFR-04; ghi riêng ngoài commitment ban đầu.

**Bổ sung sau Sprint (S3):** Tại #38, R2 đã phản hồi cập nhật ADR-0004 và ADR-0007 theo góp ý mentor, trong đó ADR-0007 mô tả Hybrid Retrieval là baseline hiện tại. Cần xác nhận approval/merge sau cập nhật; không thay đổi trạng thái R5 tại mốc S2.

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng | Khả năng | Hướng xử lý | Người phụ trách | Trạng thái |
|---|---|---|---|---|---|---|
| R1 | Chưa nghiệm thu Walking Skeleton E2E | H | H | Ưu tiên API/Worker/UI và Docker integration | Cả nhóm | Open |
| R2 | Job có nguy cơ kẹt hoặc mất khi worker crash | H | M | ERA-55, regression tests và kiểm tra recovery | Gia Bảo + R2/R3 | Open |
| R3 | Thiếu bằng chứng tích hợp Redis thật, phân quyền và Docker E2E | H | M | ERA-35/41/45/52; lưu log/CI evidence | Cả nhóm | Open |
| R4 | Quota LLM và chất lượng citation chưa được đánh giá đủ | M | M | Bounded retry, quota evidence, đánh giá NFR-01/02/03 | Hoàng Nhân | Open |
| R5 | ADR chưa hoàn tất; #38 còn feedback từ 23/11 chưa xử lý | M | H | Owner sửa feedback, request review lại; phân biệt chờ nhóm sửa với chờ mentor | Huy Hoàng và owner từng ADR | Open |
| R6 | NFR-03: Hybrid Retrieval dựng lại corpus/BM25 cho mỗi truy vấn/câu hỏi con, tăng latency khi corpus lớn (rủi ro được xác nhận trong review #72 sau Sprint) | H | M | Benchmark trên corpus NIST; đo p95, tái sử dụng index trong từng job, đánh giá cache theo collection/version | Huy Hoàng | Open |
| R7 | NFR-03: Gemini embedding giới hạn client 80 đoạn/phút; PDF 100 trang ước khoảng 300 chunk có thể mất khoảng 3,75 phút chỉ để embed, chưa tính parse/chunk; không đạt mục tiêu ingestion 120 giây trong kịch bản ước tính | H | H | Đo thực tế PDF ~100 trang, CPU/RAM/throughput; xác minh quota TPM/RPM/RPD, đánh giá local e5 và rate limiter | Huy Hoàng | Open |

R7 là ước tính theo feedback #38 ngày 23/11, không phải benchmark đã đo. R6 ảnh hưởng research latency; R7 chủ yếu ảnh hưởng ingestion và có thể ảnh hưởng query embedding khi dùng chung tài nguyên/quota. Hai rủi ro cần đo riêng.

## 8. Bài học từ Retrospective

**Giữ:** PR review, CI, liên kết Jira–GitHub và phối hợp tích hợp.

**Cần sửa:** Tích hợp sớm theo critical path; kiểm soát scope change; xử lý feedback tồn đọng; thu thập evidence ngay khi merge; chốt báo cáo đúng kỳ và nộp đúng hạn.

**Action items đề xuất cho Sprint 3 (owner và deadline cần nhóm xác nhận):**

| Hành động | Owner | Deadline (UTC+7) | Kết quả cần đạt |
|---|---|---|---|
| Chốt commitment, carry-over và ghi nhận người đồng ý thay đổi scope ERA-39 | Hoàng Nhân (Scrum Master) + Huy Hoàng | 01/12 | Danh sách issue, scope change log; đối chiếu ADR-0007 đã được R2 cập nhật theo feedback mentor với Design Doc và xác nhận trạng thái review |
| Rà soát API contract, authorization tests, OpenAPI/Design và feedback tồn | Gia Bảo | 02/12 | PR và test evidence rõ ràng; xác nhận AC của ERA-35 |
| Hoàn tất review #38 sau khi R2 cập nhật ADR-0004/0007, bổ sung đối chiếu test với AC ERA-38, benchmark Hybrid Retrieval và embedding PDF ~100 trang | Huy Hoàng | 03/12 | Bảng AC/evidence, throughput và latency; PR cập nhật ADR |
| Rà soát Research Worker/citation tests và chuẩn bị evaluation | Hoàng Nhân | 03/12 | Test evidence, eval plan và kết quả đo theo NFR |
| Tích hợp UI và chạy fresh-clone Docker E2E | Gia Huy + Hoàng Nhân + cả nhóm | 03/12 | Demo/video và CI evidence của toàn tuyến |
| Cập nhật PR, CI, trạng thái issue và worklog ngay khi thay đổi | Mỗi thành viên; Scrum Master kiểm tra | Cuối mỗi ngày làm việc | Evidence và trạng thái đúng DoD |
| Chốt snapshot WSR-S3 và nộp đúng hạn | Hoàng Nhân (Scrum Master) | 12:00, 04/12 | Báo cáo theo cutoff đã thống nhất, không trộn kết quả khác kỳ |

## 9. Kế hoạch sprint tới

**Goal:** Hoàn thiện Walking Skeleton còn thiếu trước khi mở rộng pipeline; thực hiện các FR Must/Should theo Sprint 3 Planning, kiểm thử unit/integration/E2E và đo NFR.

**Carry-over:** 16 issue cam kết S2 chưa Done tại mốc chốt theo mục 4; phần mở rộng Hybrid của ERA-39 được ghi nhận riêng trong S3; các issue S1 còn mở và ERA-55 được theo dõi riêng. Rà soát lại backlog và capacity trước khi cam kết.

**Tiến độ sau mốc S2 (chỉ ghi nhận cho S3):** Database/JWT [#71](https://github.com/mliotlab/task_grp_intern261/pull/71), Hybrid Retrieval [#72](https://github.com/mliotlab/task_grp_intern261/pull/72), LLM Adapter [#82](https://github.com/mliotlab/task_grp_intern261/pull/82), Upload API [#85](https://github.com/mliotlab/task_grp_intern261/pull/85), Research API [#86](https://github.com/mliotlab/task_grp_intern261/pull/86), Research Pipeline/Worker [#89](https://github.com/mliotlab/task_grp_intern261/pull/89), [#90](https://github.com/mliotlab/task_grp_intern261/pull/90), authorization tests [#93](https://github.com/mliotlab/task_grp_intern261/pull/93), Reconciler [#94](https://github.com/mliotlab/task_grp_intern261/pull/94), Login UI [#96](https://github.com/mliotlab/task_grp_intern261/pull/96), Worker/Citation Tests [#99](https://github.com/mliotlab/task_grp_intern261/pull/99), Vector Store ADR [#84](https://github.com/mliotlab/task_grp_intern261/pull/84) đã merge từ 28–30/11. Ngoài ra, ERA-52 Part A [#111](https://github.com/mliotlab/task_grp_intern261/pull/111) do Hoàng Nhân thực hiện đã có kiểm thử Docker backend; PR chưa merge tại thời điểm xuất dữ liệu và FE chưa nghiệm thu. 

Danh sách cam kết Sprint 3 và deadline chính thức cần được nhóm xác nhận tại Planning: [ERA Backlog](https://hoangnhanbkag.atlassian.net/jira/software/projects/ERA/boards/2/backlog).

## 10. Cần hỗ trợ từ mentor

- Xác nhận mốc kết thúc Sprint nếu khác cuối ngày 27/11; xác nhận việc phê duyệt scope change ERA-39 tại thời điểm triển khai nếu có. Mentor đã ghi nhận Hybrid và yêu cầu đồng bộ ADR-0007 tại #38 sau Sprint.
- Góp ý thứ tự ưu tiên và phạm vi Sprint 3 sau khi nhóm đối chiếu carry-over/capacity.
- Review các PR tài liệu sau khi nhóm xử lý feedback và gửi lại; không coi các PR chưa xử lý feedback là đang chờ mentor.
- Xác nhận cách nghiệm thu NFR-03 và bộ benchmark để đo ingestion/research latency riêng.

Scrum Master chịu trách nhiệm về việc nộp WSR trễ và trộn số liệu sau Sprint trong bản đầu. Nhóm sẽ áp dụng các action items đã thống nhất để tránh lặp lại ở WSR-S3.
