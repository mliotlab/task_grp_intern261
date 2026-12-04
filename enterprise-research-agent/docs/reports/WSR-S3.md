# Weekly Status Report – Sprint 3 (02/12–07/12/2026)

**Dự án:** Enterprise Research Agent 

**Scrum Master:** Nguyễn Hoàng Nhân 

**Trạng thái:** **Amber**  

**Mốc cập nhật:** 11:18 ngày 04/12/2026.

**Hạn WSR:** trước 12:00 ngày 04/12.

## 1. TL;DR

Đã hoàn thành API nguồn trích dẫn, lịch sử, validation DOCX/Markdown, multi-query retrieval và planning, extraction mới xong tầng adapter. Full pipeline năm bước, Judge/audit và báo cáo đánh giá chưa hoàn tất, nhiều PR đang review hoặc chờ merge. Ưu tiên khép feedback DESIGN, tích hợp ERA-64B và hoàn thiện eval để có bằng chứng nghiệm thu trước khi kết thúc sprint.

## 2. Sprint goal và kết quả

**Goal** Hoàn thành FR mức Must và Should, kiểm thử ba tầng, đo đủ các chỉ tiêu NFR.

**Kết quả tại mốc cập nhật: Đạt một phần.** 

- [ ] Toàn bộ FR Must đạt AC và E2E chạy trên main: ingestion DOCX/Markdown và full pipeline chưa đủ, E2E xanh trên PR #131, chưa merge.
- [ ] `docs/EVAL_REPORT.md` có số liệu NFR-01–04 và ít nhất 5 lỗi: chưa có báo cáo nghiệm thu.
- [x] Coverage backend ≥70%: CI main đo 94%; coverage gate vẫn chờ #161. `docs/TEST_PLAN.md` chờ #162 merge.

## 3. Tiến độ công việc

R1: Gia Bảo · R2: Huy Hoàng · R3: Hoàng Nhân · R4: Gia Huy. **Done = đủ phạm vi đã merge**; approve/CI xanh hoặc merge một phần chưa tính Done cả task.

**Cập nhật các task “Chưa Done” trong WSR-S2:** các PR dưới đây đã hoàn thành bổ sung sau thời gian S2.

| Issue chuyển tiếp | Người phụ trách | Hiện tại | PR đã merge / Ghi chú |
|---|---|---|---|
| ERA-32/33/34 | R1 (R3 thực hiện 33) | Done | DB/JWT [#71](https://github.com/mliotlab/task_grp_intern261/pull/71), upload [#85](https://github.com/mliotlab/task_grp_intern261/pull/85), Research API [#86](https://github.com/mliotlab/task_grp_intern261/pull/86). |
| ERA-35 | R1 | Done phạm vi S2 | Auth tests [#93](https://github.com/mliotlab/task_grp_intern261/pull/93), DESIGN v1 [#124](https://github.com/mliotlab/task_grp_intern261/pull/124); timing/gate mới theo ERA-81/71. |
| ERA-40 | R2 | Done | Queue/vector ADR [#83](https://github.com/mliotlab/task_grp_intern261/pull/83)/[#84](https://github.com/mliotlab/task_grp_intern261/pull/84); thay PR #80 đã đóng. |
| ERA-43/44/45/46 | R3 | Done phạm vi S2 | LLM [#82](https://github.com/mliotlab/task_grp_intern261/pull/82), worker [#89](https://github.com/mliotlab/task_grp_intern261/pull/89)/[#90](https://github.com/mliotlab/task_grp_intern261/pull/90), tests [#99](https://github.com/mliotlab/task_grp_intern261/pull/99), ADR [#92](https://github.com/mliotlab/task_grp_intern261/pull/92). |
| ERA-49/50/51 | R4 | Done phạm vi S2 | Login [#96](https://github.com/mliotlab/task_grp_intern261/pull/96), upload UI [#97](https://github.com/mliotlab/task_grp_intern261/pull/97), research UI [#98](https://github.com/mliotlab/task_grp_intern261/pull/98); mở nguồn citation bổ sung bởi ERA-56. |
| ERA-55 (phát sinh S2) | R1 | Done | Reconciler/retry [#94](https://github.com/mliotlab/task_grp_intern261/pull/94); verification mở rộng theo ERA-68. |

Carry-over S1 còn ghi chưa merge trong WSR-S2 cũng đã khép: ERA-8 [#65](https://github.com/mliotlab/task_grp_intern261/pull/65), ERA-11 [#38](https://github.com/mliotlab/task_grp_intern261/pull/38)/#114, ERA-12 [#67](https://github.com/mliotlab/task_grp_intern261/pull/67), ERA-18 [#35](https://github.com/mliotlab/task_grp_intern261/pull/35).

**Phạm vi board Sprint 3 (26 issue):** 

| Issue | Người phụ trách | Trạng thái | PR | Ghi chú |
|---|---|---|---|---|
| ERA-11, ERA-41 | R2 | Done | [114](https://github.com/mliotlab/task_grp_intern261/pull/114), [126](https://github.com/mliotlab/task_grp_intern261/pull/126) | Carry-over: E5 local, ingestion smoke. |
| ERA-47 | R3 | Done (WSR) | [87](https://github.com/mliotlab/task_grp_intern261/pull/87) | WSR-S2 đã merge; nghiệm thu demo web theo ERA-52B, không tính ngược demo vào S2. |
| ERA-53 | R4 | Done | [95](https://github.com/mliotlab/task_grp_intern261/pull/95) | Frontend ADR đã merge. |
| ERA-56, ERA-57, ERA-59 | R1 | Done | [129](https://github.com/mliotlab/task_grp_intern261/pull/129), [130](https://github.com/mliotlab/task_grp_intern261/pull/130), [141](https://github.com/mliotlab/task_grp_intern261/pull/141), [135](https://github.com/mliotlab/task_grp_intern261/pull/135) | Source/delete/history API; validation upload. |
| ERA-63 | R3 | Done | [145](https://github.com/mliotlab/task_grp_intern261/pull/145), [146](https://github.com/mliotlab/task_grp_intern261/pull/146) | Adapter + bước plan; chưa bật mặc định. |
| ERA-52 | R4 (+R3 Part A) | Một phần | [111](https://github.com/mliotlab/task_grp_intern261/pull/111), [131](https://github.com/mliotlab/task_grp_intern261/pull/131) | A đã merge; B E2E xanh, còn blocking DESIGN. |
| ERA-58 | R1 | Review | [154](https://github.com/mliotlab/task_grp_intern261/pull/154) | Cancel/retry API chưa merge. |
| ERA-60 | R2 | Review | [148](https://github.com/mliotlab/task_grp_intern261/pull/148), [151](https://github.com/mliotlab/task_grp_intern261/pull/151) | Markdown: DESIGN; DOCX: chống zip bomb; B stack trên A. |
| ERA-61 | R2 | Một phần | [132](https://github.com/mliotlab/task_grp_intern261/pull/132), [133](https://github.com/mliotlab/task_grp_intern261/pull/133), [136](https://github.com/mliotlab/task_grp_intern261/pull/136) | A/B merge; benchmark C approved, chưa merge. |
| ERA-62 | R2 | Review | [157](https://github.com/mliotlab/task_grp_intern261/pull/157) | Có benchmark; còn blocking DESIGN. |
| ERA-64 | R3 | Một phần | [153](https://github.com/mliotlab/task_grp_intern261/pull/153) | A merge; B ghép extract/5 bước chưa có PR. |
| ERA-65 | R2 | Review | [155](https://github.com/mliotlab/task_grp_intern261/pull/155) | 30 câu; thiếu corpus v1 manifest/URL/license. |
| ERA-66 | R3 | Một phần | [163](https://github.com/mliotlab/task_grp_intern261/pull/163), [164](https://github.com/mliotlab/task_grp_intern261/pull/164) | A1/A2 chờ review; A2 stack trên A1; B Judge chưa có PR. |
| ERA-67 | R3 | Chờ dependency | — | Audit chính thức chờ 64B, dataset/corpus 65 và Judge 66B. |
| ERA-68, ERA-81 | R1 | In Progress  | — | Chưa thấy PR verification S3/timing trên GitHub. |
| ERA-69 | R4 | Một phần | [159](https://github.com/mliotlab/task_grp_intern261/pull/159) | PR mới có history; job-control UI còn thiếu. |
| ERA-70 | R4 | Review | [160](https://github.com/mliotlab/task_grp_intern261/pull/160) | Markdown/PDF phía client; còn blocking DESIGN. |
| ERA-71 | R4 | Một phần | [161](https://github.com/mliotlab/task_grp_intern261/pull/161), [131](https://github.com/mliotlab/task_grp_intern261/pull/131) | Gate 70% review; chưa đủ 3 luồng Playwright. |
| ERA-72 | R4 | To Do | — | Chưa thấy PR/load-test evidence. |
| ERA-73 | R4 | Approved, chưa merge | [162](https://github.com/mliotlab/task_grp_intern261/pull/162) | Test Plan/traceability còn ngoài main. |
| ERA-74 | R2 | Chờ số liệu | — | Chốt report sau benchmark, audit và load/reliability tests. |
| ERA-75 | R3 | In Progress | — | WSR này; chờ PR và Sprint Review. |

## 4. Chỉ số

- **Hoàn thành: 8/26 issue (30,8%)** theo phạm vi board được đã chốt.

- **14 PR ERA merge vào main** từ 02/12 tới mốc cập nhật, tính cả carry-over, trung bình mở PR → review đầu tiên **6,52 giờ** (14 PR).

- **CI backend trên main:** 12/12 lượt chạy khi push trong kỳ thành công (100%). [CI run mới nhất](https://github.com/mliotlab/task_grp_intern261/actions/runs/47258424312): **518 test đạt, 1 bỏ qua, coverage 94%**; smoke test chạy pipeline 3 bước. Coverage đạt mục tiêu ≥70%, nhưng cấu hình bắt buộc ngưỡng này còn chờ [#161](https://github.com/mliotlab/task_grp_intern261/pull/161) merge.

- **NFR:** chưa đủ bằng chứng nghiệm thu chất lượng câu trả lời/trích dẫn và độ trễ API/research. Benchmark ingestion [#157](https://github.com/mliotlab/task_grp_intern261/pull/157) đo riêng xử lý PDF 100 trang: embedding local **34,1 s** (đạt ≤120 s), embedding Gemini **304,6 s** (không đạt). PR đang review; đây không phải thời gian hoàn thành research job hay kết quả đánh giá chất lượng.

- **Giờ làm theo thành viên:** R1 **20h30**, R2 **21h**, R3 **19h**, R4 **24h45**, **tổng 85h15** cho 26 issue trên board, gồm carry-over. 

## 5. Demo

PR về Docker Playwright golden path đã xanh trên PR #131, backend smoke xanh trên main. Đây là bằng chứng CI với mock LLM, tuy nhiên chưa có demo chứng minh được pipeline năm bước hoặc chất lượng Gemini.

## 6. Quyết định kỹ thuật

- Giữ Python Runner + LangChain ([ADR-0010](../adr/0010-agent-design.md)); plan lỗi hợp đồng fallback về câu hỏi gốc (#146). Extract adapter đã có (#153), tích hợp/fallback ở 64B.
- Multi-query BM25 reuse + global RRF/cap evidence đã merge (#132/#133). Benchmark #136 có mốc 30.000 chunks (~17,5 s BM25/5 câu con, load DB ~2,5 s), chưa dùng số này thay latency research đầu-cuối.

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng | Khả năng | Hướng xử lý | Người phụ trách | Trạng thái |
|---|---|---|---|---|---|---|
| R1 | PR code/CI xanh nhưng thiếu DESIGN, chưa đủ DoD | H | H | Khép feedback #131/#148/#157/#159/#160/#161; review DOCX zip bomb | R1/R2/R4 | Open |
| R2 | Critical path chất lượng chưa có kết quả | H | H | 64B + 65 + 66B → 67 → 74; hoàn thiện harness/mock song song, chưa chạy audit chính thức sớm | R2/R3 | Open |
| R3 | Thiếu full E2E/load/timing và bằng chứng reliability S3 | H | M | 58 → job-control UI; 131 → E2E bổ sung; đo API ngay, chốt full-job sau 64B; 81 tách queue wait | R1/R4 | Open |

## 8. Bài học từ Retrospective

**Giữ:** review có kiểm chứng, test mock/real DB và PR tách phần.

**Cần sửa:** cập nhật DESIGN trong cùng PR, tránh coi CI xanh/approve là đã merge. 

**Hành động:** mỗi owner khép feedback và gắn evidence trước 07/12; xác nhận lại tại Sprint Review.

## 9. Kế hoạch sprint tới

Kế hoạch Sprint 4 sẽ được cập nhật sau khi thống nhất với nhóm tại buổi Sprint Planning, bao gồm mục tiêu, các issue cam kết và phần việc chuyển tiếp từ Sprint 3.

## 10. Cần hỗ trợ từ mentor

- Review/merge các PR đã khép feedback

- Xác nhận corpus v1 và kế hoạch quota Judge/benchmark; nếu không đủ thời gian trước 07/12, duyệt lại lịch nghiệm thu thay vì bỏ chỉ tiêu NFR hoặc tự đánh dấu Done.
