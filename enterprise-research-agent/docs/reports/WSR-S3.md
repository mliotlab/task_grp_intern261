# Weekly Status Report – Sprint 3 (02/12–07/12/2026)

**Dự án:** Enterprise Research Agent 

**Scrum Master:** Nguyễn Hoàng Nhân 

**Trạng thái:** **Red**

**Mốc chốt số liệu CI và PR:** 11:18 ngày 04/12/2026. **Trạng thái công việc:** cập nhật đến 23:08 cùng ngày.

**Hạn WSR:** trước 12:00 ngày 04/12.

## 1. TL;DR

Đã merge API nguồn trích dẫn, lịch sử, validation DOCX/Markdown, planning và benchmark retrieval/ingestion. Pipeline 5 bước và harness vẫn đang review, còn thiếu kết quả audit chất lượng và p95 research. Cần chốt thứ tự tích hợp, corpus và lịch nghiệm thu với mentor.

## 2. Sprint goal và kết quả

**Goal:** Hoàn thành FR mức Must và Should, kiểm thử ba tầng, đo đủ các chỉ tiêu NFR.

**Kết quả tại mốc cập nhật: Đạt một phần.** 

- [ ] Toàn bộ FR Must đạt AC và E2E chạy trên main. Ingestion DOCX/Markdown, pipeline 5 bước và E2E [#131](https://github.com/mliotlab/task_grp_intern261/pull/131) chưa merge.
- [ ] `docs/EVAL_REPORT.md` có số liệu NFR-01–04 và phân tích ít nhất 5 lỗi. Đã có PR báo cáo [#172](https://github.com/mliotlab/task_grp_intern261/pull/172), còn thiếu dữ liệu nghiệm thu chất lượng và p95 research.
- [x] Coverage backend ≥70% **đạt theo số đo CI (94%)**. Gate bắt buộc chờ [#161](https://github.com/mliotlab/task_grp_intern261/pull/161). Test Plan [#162](https://github.com/mliotlab/task_grp_intern261/pull/162) đã approve và chờ merge.

## 3. Tiến độ công việc

R1: Gia Bảo · R2: Huy Hoàng · R3: Hoàng Nhân · R4: Gia Huy. **Done = đủ phạm vi đã merge**; approve/CI xanh hoặc merge một phần chưa tính Done cả task.

**Carry-over đã khép:** ERA-32–35, ERA-40, ERA-43–46, ERA-49–51 và ERA-55 đã merge phạm vi S2. ERA-41/47/53 đã merge, ERA-52 còn Part B. Xem PR tham chiếu trong [WSR-S2](WSR-S2.md) và bảng dưới.
Các mục S1 còn mở trong WSR-S2 (ERA-8/11/12/18) cũng đã khép.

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
| ERA-61 | R2 | Done | [132](https://github.com/mliotlab/task_grp_intern261/pull/132), [133](https://github.com/mliotlab/task_grp_intern261/pull/133), [136](https://github.com/mliotlab/task_grp_intern261/pull/136) | Tối ưu retrieval và benchmark đã merge. |
| ERA-62 | R2 | Done | [157](https://github.com/mliotlab/task_grp_intern261/pull/157) | Benchmark ingestion và cập nhật DESIGN đã merge. |
| ERA-64 | R3 | Một phần | [153](https://github.com/mliotlab/task_grp_intern261/pull/153), [167](https://github.com/mliotlab/task_grp_intern261/pull/167) | A merge lúc 10:20. B bật 5 bước đang review. |
| ERA-65 | R2 | Review | [155](https://github.com/mliotlab/task_grp_intern261/pull/155) | 30 câu; thiếu corpus v1 manifest/URL/license. |
| ERA-66 | R3 | Một phần | [163](https://github.com/mliotlab/task_grp_intern261/pull/163), [164](https://github.com/mliotlab/task_grp_intern261/pull/164), [169](https://github.com/mliotlab/task_grp_intern261/pull/169) → [174](https://github.com/mliotlab/task_grp_intern261/pull/174) | A1 merge, A2 cần review lại. B1/B2 đã smoke offline và chờ review. |
| ERA-67 | R3 | Chờ dependency | — | Audit chính thức chờ 64B, dataset/corpus 65 và Judge 66B. |
| ERA-68, ERA-81 | R1 | In Progress  | — | Chưa thấy PR verification S3/timing trên GitHub. |
| ERA-69 | R4 | Một phần | [159](https://github.com/mliotlab/task_grp_intern261/pull/159) | PR mới có history; job-control UI còn thiếu. |
| ERA-70 | R4 | Review | [160](https://github.com/mliotlab/task_grp_intern261/pull/160) | Markdown/PDF phía client; còn blocking DESIGN. |
| ERA-71 | R4 | Một phần | [161](https://github.com/mliotlab/task_grp_intern261/pull/161), [131](https://github.com/mliotlab/task_grp_intern261/pull/131) | Gate 70% review; chưa đủ 3 luồng Playwright. |
| ERA-72 | R4 | To Do | — | Chưa thấy PR/load-test evidence. |
| ERA-73 | R4 | Approved, chưa merge | [162](https://github.com/mliotlab/task_grp_intern261/pull/162) | Test Plan/traceability còn ngoài main. |
| ERA-74 | R2 | Review | [172](https://github.com/mliotlab/task_grp_intern261/pull/172) | Đã mở báo cáo. Chờ kết quả audit và đo hiệu năng. |
| ERA-75 | R3 | Review | [166](https://github.com/mliotlab/task_grp_intern261/pull/166) | WSR-S3 đang xử lý feedback. |

## 4. Chỉ số

- **Hoàn thành: 10/26 issue (38,5%)** theo phạm vi board tại mốc cập nhật trạng thái, gồm ERA-61 và ERA-62 đã merge sau 11:18.

- **14 PR ERA merge vào main** từ 02/12 đến mốc chốt 11:18, gồm carry-over. Thời gian từ lúc mở PR đến review đầu tiên trung bình **6,52 giờ**. Sau mốc này đã xác nhận thêm #163, #157 và #136 merge.

- **CI backend trên main đến 11:18:** 12/12 lượt push thành công. [CI tại mốc chốt](https://github.com/mliotlab/task_grp_intern261/actions/runs/47258424312) có **518 test đạt, 1 bỏ qua, coverage 94%** và smoke pipeline 3 bước.

- **NFR:** chưa đủ số liệu chất lượng và p95 API/research. Benchmark ingestion PDF 100 trang đã merge [#157](https://github.com/mliotlab/task_grp_intern261/pull/157): local **34,1 s** (đạt ≤120 s), Gemini **304,6 s** (không đạt).

- **Giờ làm của từng thành viên:** R1 **20h30**, R2 **21h**, R3 **19h**, R4 **24h45**, **tổng 85h15** cho 26 issue, gồm carry-over.

## 5. Demo

[Docker Playwright E2E #131](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145972) đã pass với mock LLM.

Ảnh chụp bằng dữ liệu mock từ các nhánh đang review: [Research History (#159)](assets/wsr-s3/history-pr159.png) và [Export Markdown/PDF (#160)](assets/wsr-s3/export-pr160.png).

## 6. Quyết định kỹ thuật

- Giữ Python Runner + LangChain ([ADR-0010](../adr/0010-agent-design.md)); plan lỗi hợp đồng fallback về câu hỏi gốc (#146). Extract adapter đã có (#153), tích hợp/fallback ở 64B.
- Multi-query BM25 reuse + global RRF/cap evidence đã merge (#132/#133). Benchmark #136 có mốc 30.000 chunks (~17,5 s BM25/5 câu con, load DB ~2,5 s), chưa dùng số này thay latency research đầu-cuối.

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng | Khả năng | Hướng xử lý | Người phụ trách | Trạng thái |
|---|---|---|---|---|---|---|
| R1 | PR còn feedback DESIGN và DoD | H | H | Khép feedback #131/#148/#159/#160/#161 và kiểm tra giới hạn giải nén DOCX. | R1/R2/R4 | Open |
| R2 | Critical path chất lượng chưa có kết quả | H | H | 64B + 65 + 66B → 67 → 74; hoàn thiện harness/mock song song, chưa chạy audit chính thức sớm | R2/R3 | Open |
| R3 | Thiếu full E2E/load/timing và bằng chứng reliability S3 | H | M | 58 → job-control UI; 131 → E2E bổ sung; đo API ngay, chốt full-job sau 64B; 81 tách queue wait | R1/R4 | Open |

## 8. Bài học từ Retrospective

**Giữ:** review có kiểm chứng, test mock/real DB và PR tách phần.

**Cần sửa:** cập nhật DESIGN trong cùng PR, tránh coi CI xanh/approve là đã merge. 

**Hành động:** mỗi owner khép feedback và gắn evidence trước 07/12; xác nhận lại tại Sprint Review.

## 9. Kế hoạch sprint tới

**Goal Sprint 4 — Hardening & Release:** Phát hành v1.0.0 an toàn, quan sát được, có tài liệu vận hành.

**Issue dự kiến chuyển tiếp:** Giữ các mục còn mở tại Sprint Review.

- Hoàn tất pipeline, dataset và đánh giá: [ERA-64](https://hoangnhanbkag.atlassian.net/browse/ERA-64) (Part B), [ERA-65](https://hoangnhanbkag.atlassian.net/browse/ERA-65), [ERA-66](https://hoangnhanbkag.atlassian.net/browse/ERA-66), [ERA-67](https://hoangnhanbkag.atlassian.net/browse/ERA-67), [ERA-74](https://hoangnhanbkag.atlassian.net/browse/ERA-74).
- Khép E2E, reliability và đo hiệu năng: [ERA-52](https://hoangnhanbkag.atlassian.net/browse/ERA-52) (Part B), [ERA-68](https://hoangnhanbkag.atlassian.net/browse/ERA-68), [ERA-71](https://hoangnhanbkag.atlassian.net/browse/ERA-71), [ERA-72](https://hoangnhanbkag.atlassian.net/browse/ERA-72), [ERA-73](https://hoangnhanbkag.atlassian.net/browse/ERA-73), [ERA-81](https://hoangnhanbkag.atlassian.net/browse/ERA-81).
- Khép tính năng còn mở: [ERA-58](https://hoangnhanbkag.atlassian.net/browse/ERA-58), [ERA-60](https://hoangnhanbkag.atlassian.net/browse/ERA-60), [ERA-69](https://hoangnhanbkag.atlassian.net/browse/ERA-69), [ERA-70](https://hoangnhanbkag.atlassian.net/browse/ERA-70).

**Issue mới đề xuất:** Rà soát bảo mật và xử lý lỗi mức cao. Bổ sung log, số liệu và theo dõi job, tối ưu rồi đo lại NFR-03. Viết Runbook và Prompt Card, kiểm tra người ngoài nhóm khởi động theo README trong 15 phút. Chốt bảng NFR, tag `v1.0.0`, Release Notes, demo cuối và Postmortem.

Phạm vi cam kết và các issue mới sẽ được cập nhật trên Jira sau Sprint Planning.

## 10. Cần hỗ trợ từ mentor

- Review/merge các PR đã khép feedback

- Xác nhận corpus v1 và kế hoạch quota Judge/benchmark; nếu không đủ thời gian trước 07/12, duyệt lại lịch nghiệm thu thay vì bỏ chỉ tiêu NFR hoặc tự đánh dấu Done.