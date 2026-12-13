# Weekly Status Report – Sprint 4 (08/12–13/12/2026)

**Dự án:** Enterprise Research Agent

**Scrum Master:** Nguyễn Hoàng Nhân

**Trạng thái:** **Red**

**Mốc chốt số liệu CI và PR:** 11:19 ngày 11/12/2026.

**Hạn WSR:** trước 12:00 ngày 11/12/2026.

## 1. TL;DR

Đã khép toàn bộ carry-over chức năng, E2E Playwright (gồm cách ly người dùng), coverage gate ≥70% (93%) và khung đo tải của Sprint 3 lên `main` với 9 PR merge từ 08/12, đồng thời mở đủ 16 PR cho hardening, observability, Runbook, Prompt Card, Release Notes và tối ưu RAG/reranker. Hiện chưa có issue mới của Sprint 4 nào merge lên `main` và chỉ tiêu NFR-02 mới đạt 44,89% (chưa đạt ≥70%, đang thử nghiệm thêm `ERA-91`). Cần mentor ưu tiên duyệt hàng đợi 16 PR và xác nhận hướng chốt nghiệm thu trước khi đóng băng bản phát hành `v1.0.0`.

## 2. Sprint goal và kết quả

**Goal:** Hardening & Release — hoàn thiện bảo mật, quan sát vận hành, tối ưu chất lượng RAG và phát hành `v1.0.0` kèm đầy đủ tài liệu vận hành.

**Kết quả tại mốc cập nhật: Đạt một phần.**

- [x] Khép toàn bộ FR Must/Should, E2E Playwright (gồm cách ly người dùng A/B), backend coverage gate ≥70% (`93%`) và kịch bản đo tải lên `main`.
- [ ] Hardening bảo mật (`ERA-82`), observability (`ERA-83`), Runbook (`ERA-84`), Prompt Card (`ERA-85`), Release Notes (`ERA-86`) và tối ưu RAG (`ERA-90`) đã mở PR nhưng chưa merge vào `main`.
- [ ] Chốt bảng NFR cuối, `docs/POSTMORTEM.md`, kiểm chứng Runbook ≤15 phút, tag `v1.0.0` và demo cuối: chờ merge hàng đợi PR, artifact đo tải backend thật (`#215`) và kết quả `ERA-91`.

## 3. Tiến độ công việc

R1: Gia Bảo · R2: Huy Hoàng · R3: Hoàng Nhân · R4: Gia Huy. **Done = đủ phạm vi đã merge vào `main`**; PR đang mở hoặc CI xanh chưa tính Done.

**Carry-over Sprint 3 đã khép trên `main` (xem thêm [WSR-S3](WSR-S3.md)):**
- Merge giai đoạn 05/12–07/12 (sau mốc chốt WSR-S3): ERA-58 ([#154](https://github.com/mliotlab/task_grp_intern261/pull/154)), ERA-60 ([#148](https://github.com/mliotlab/task_grp_intern261/pull/148), [#151](https://github.com/mliotlab/task_grp_intern261/pull/151)), ERA-64B ([#167](https://github.com/mliotlab/task_grp_intern261/pull/167)), ERA-65 ([#155](https://github.com/mliotlab/task_grp_intern261/pull/155)), ERA-66 ([#164](https://github.com/mliotlab/task_grp_intern261/pull/164), [#169](https://github.com/mliotlab/task_grp_intern261/pull/169)–[#171](https://github.com/mliotlab/task_grp_intern261/pull/171), [#173](https://github.com/mliotlab/task_grp_intern261/pull/173), [#174](https://github.com/mliotlab/task_grp_intern261/pull/174)), ERA-68 ([#194](https://github.com/mliotlab/task_grp_intern261/pull/194)), ERA-73 ([#162](https://github.com/mliotlab/task_grp_intern261/pull/162)), ERA-75 ([#166](https://github.com/mliotlab/task_grp_intern261/pull/166)), ERA-81 ([#193](https://github.com/mliotlab/task_grp_intern261/pull/193)).
- Merge trong Sprint 4 (08/12–09/12): ERA-52B ([#131](https://github.com/mliotlab/task_grp_intern261/pull/131)), ERA-69 ([#159](https://github.com/mliotlab/task_grp_intern261/pull/159), [#208](https://github.com/mliotlab/task_grp_intern261/pull/208)), ERA-70 ([#160](https://github.com/mliotlab/task_grp_intern261/pull/160)), ERA-71 ([#161](https://github.com/mliotlab/task_grp_intern261/pull/161), [#213](https://github.com/mliotlab/task_grp_intern261/pull/213)), ERA-72 ([#209](https://github.com/mliotlab/task_grp_intern261/pull/209), [#214](https://github.com/mliotlab/task_grp_intern261/pull/214)), ERA-73 ([#210](https://github.com/mliotlab/task_grp_intern261/pull/210)).

**Phạm vi đang theo dõi trong Sprint 4:**

| Issue | Người phụ trách | Trạng thái | PR | Ghi chú |
|---|---|---|---|---|
| ERA-52 (Part B), ERA-70, ERA-71 | R4 | Done | [131](https://github.com/mliotlab/task_grp_intern261/pull/131), [160](https://github.com/mliotlab/task_grp_intern261/pull/160), [161](https://github.com/mliotlab/task_grp_intern261/pull/161), [213](https://github.com/mliotlab/task_grp_intern261/pull/213) | E2E Playwright + cách ly user A/B, export MD/PDF, gate coverage 70% đã merge. |
| ERA-69 | R4 | Một phần | [159](https://github.com/mliotlab/task_grp_intern261/pull/159), [208](https://github.com/mliotlab/task_grp_intern261/pull/208), [216](https://github.com/mliotlab/task_grp_intern261/pull/216) | History và cancel/retry UI đã merge; `#216` polish UI đang review. |
| ERA-72 | R4 | Một phần | [209](https://github.com/mliotlab/task_grp_intern261/pull/209), [214](https://github.com/mliotlab/task_grp_intern261/pull/214), [215](https://github.com/mliotlab/task_grp_intern261/pull/215) | Script load API và research đã merge; `#215` workflow đo tải stack thật đang review. |
| ERA-73 | R4 | Một phần | [210](https://github.com/mliotlab/task_grp_intern261/pull/210), [217](https://github.com/mliotlab/task_grp_intern261/pull/217) | Test Plan đã merge; `#217` cập nhật bằng chứng nghiệm thu đang review. |
| ERA-67 | R3 | Review | [220](https://github.com/mliotlab/task_grp_intern261/pull/220) | Baseline 30 câu + audit 52 trích dẫn; đã khép 6/6 nhận xét (16 báo cáo mù) và xử lý conflict `DESIGN.md`. |
| ERA-74 | R2 | Changes Requested | [172](https://github.com/mliotlab/task_grp_intern261/pull/172) | Báo cáo đánh giá tổng hợp; chờ đồng bộ số liệu sau `#220` và `#225`. |
| ERA-82 | R1 | Review | [226](https://github.com/mliotlab/task_grp_intern261/pull/226), [227](https://github.com/mliotlab/task_grp_intern261/pull/227) | Hardening lỗi ingestion/JWT/CORS/request-id và rate limiting + security checklist. |
| ERA-83 | R2 | Review | [219](https://github.com/mliotlab/task_grp_intern261/pull/219), [221](https://github.com/mliotlab/task_grp_intern261/pull/221), [228](https://github.com/mliotlab/task_grp_intern261/pull/228) | Request tracing ingestion, lưu ingestion metrics và operational metrics endpoint. |
| ERA-84 | R4 | Review | [230](https://github.com/mliotlab/task_grp_intern261/pull/230) | Runbook vận hành và danh mục license; chưa kiểm chứng clone mới ≤15 phút và backup/restore. |
| ERA-85 | R3 | Review | [229](https://github.com/mliotlab/task_grp_intern261/pull/229) | Prompt Card (`docs/PROMPT_CARD.md`) cho pipeline v2. |
| ERA-86 | R4 | Review | [231](https://github.com/mliotlab/task_grp_intern261/pull/231) | Bản nháp Release Notes và readiness checklist cho `v1.0.0`. |
| ERA-88 | R3 | In Progress | — | PR hiện tại nộp WSR-S4 (`docs/reports/WSR-S4.md`). |
| ERA-90 | R3 | Review | [223](https://github.com/mliotlab/task_grp_intern261/pull/223), [224](https://github.com/mliotlab/task_grp_intern261/pull/224), [225](https://github.com/mliotlab/task_grp_intern261/pull/225) | ADR-0011 reranker, tối ưu RAG (`bge-reranker-v2-m3` + prompt v2) và báo cáo eval sau tối ưu. |
| ERA-91 | R3 | In Progress | — | Neighbor Chunk Expansion (`ordinal + 1`) đã hoàn tất code + 455 unit test local; chuẩn bị chạy eval 30 câu. |

## 4. Chỉ số

- **Hoàn thành:** đã khép hoàn toàn `3/3` carry-over hoàn chỉnh trong S4 (`ERA-52B`, `ERA-70`, `ERA-71`), `0` issue mới của Sprint 4 đã merge lên `main` tại mốc 11:19 ngày 11/12 (còn 16 PR ERA đang mở chờ review).
- **9 PR ERA merge vào `main`** từ 08/12 đến mốc chốt 11:19 ngày 11/12 (`#131, #159, #160, #161, #208, #209, #210, #213, #214`). Thời gian từ lúc mở PR đến review đầu tiên trung bình **3,69 giờ** (giảm so với 6,52 giờ ở Sprint 3).
- **CI trên `main` từ 08/12:** ERA Backend CI **4/4 lượt thành công (100%)**; [run mới nhất #48249165430](https://github.com/mliotlab/task_grp_intern261/actions/runs/48249165430) (`e477f75`) đạt **658 test đạt, 1 bỏ qua, coverage 93%** (vượt gate ≥70%). ERA E2E (Playwright) **7/7 lượt hoàn tất thành công (100%)** (4 lượt trung gian `cancelled` do merge liên tiếp); [run mới nhất #48501190458](https://github.com/mliotlab/task_grp_intern261/actions/runs/48501190458) (`563d435`).
- **NFR (số liệu từ các PR đang review `#220` Baseline và `#225` sau tối ưu RAG, chưa merge lên `main`):**
  - **NFR-01 (Trích dẫn đúng ≥90%):** Baseline `42/52 (80,77%)` → Sau tối ưu: theo đúng định nghĩa `DESIGN.md` Mục 8 (tính theo từng lần xuất hiện marker — Cách 1) đạt **`45/54 (83,33%, chưa đạt ≥90%)`** (riêng đơn nguồn `45/48 = 93,75%`); chỉ số phụ chẩn đoán Joint Support không bịa ngoài nguồn: `49/54 (90,74%, không dùng để kết luận đạt NFR-01)`.
  - **NFR-02 (Độ bao phủ ≥70%):** Baseline `15,56%` (12/30 câu trả lời; đối chiếu mù 16 báo cáo đạt `43/44 = 97,73%`, `κ = 0,950` trên 12 báo cáo trả lời) → Sau tối ưu (cấu hình CUDA bật reranker) đạt **44,89%** (`+29,33 pp`, `2,89×`, 27/30 câu trả lời) — **chưa đạt ≥70%**, đang tối ưu tiếp ở `ERA-91`.
  - **NFR-03 (Độ trễ):** Ingestion PDF 100 trang theo JSON gốc `ERA-62` (local E5) đạt **`23,447 s`** (`≤120 s`). Eval tuần tự 30 câu `server_e2e` p95 giảm từ `166,6 s` xuống **129,0 s** (`≤180 s`, không thay thế gate tải đồng thời `ERA-72` đang chờ artifact thật ở `#215`).
  - **NFR-04 / NFR-05:** Đã xác minh trên `main` (`#194`, `#213`); hardening bổ sung đang review ở `#226`/`#227`.
- **Giờ làm của từng thành viên:** R1 **4h30**, R2 **4h30**, R3 **5h**, R4 **6h**, **tổng 20h**.

## 5. Demo

- E2E Playwright kiểm chứng luồng đầy đủ và cách ly user A/B chạy xanh trên `main`: [Run #48501190458](https://github.com/mliotlab/task_grp_intern261/actions/runs/48501190458).
- Ảnh chụp chạy thật trên giao diện web (80 tài liệu NIST `ready`, pipeline `v2` + reranker trên GPU):

  **Quản lý bộ sưu tập 80 tài liệu NIST (`ready`):**

  ![Quản lý bộ sưu tập 80 tài liệu NIST](assets/wsr-s4/collections-nist-80docs.png)

  **Tiến trình tác vụ và nút hủy `Cancel job` (FR-04, FR-10):**

  ![Tiến trình tác vụ và nút hủy Cancel job](assets/wsr-s4/job-running-cancel.png)

  **Báo cáo hoàn tất kèm `Worker time 54.7 s` và nguồn trích dẫn (FR-05):**

  ![Báo cáo hoàn tất và nguồn trích dẫn](assets/wsr-s4/report-citations-v2.png)

  **Xem trước xuất PDF tiếng Việt ẩn UI điều khiển (FR-09):**

  ![Xem trước xuất PDF tiếng Việt](assets/wsr-s4/export-pdf-preview.png)

- Chưa quay video demo cuối khóa (≤ 3 phút); dự kiến quay sau khi merge hàng đợi PR và chốt bản phát hành `v1.0.0`.

## 6. Quyết định kỹ thuật

- **Bổ sung Stage-2 Cross-Encoder Reranker (`BAAI/bge-reranker-v2-m3`)** (`ADR-0011` tại PR `#223`, bổ sung tham chiếu superseding một phần trên [ADR-0007](../adr/0007-base-rag.md)): tại mốc chốt 11/12, PR đang đề xuất bật mặc định trong code & Compose CUDA và tắt trên Compose CPU/CI. *Cập nhật sau mốc chốt (12/12):* mentor đã chốt duyệt `ADR-0011` với điều kiện **`reranker_enabled=False` mặc định trong `Settings` và Compose CPU**, chỉ bật ở `docker-compose.cuda.yml`.
- **Tối ưu truy xuất đa ngôn ngữ & tổng hợp bằng chứng (`#224`):** cập nhật prompt `v2` (tạo từ khóa song ngữ Việt–Anh ở bước `plan`, tổng hợp bán phần có trích dẫn ở bước `write`), nâng `RESEARCH_MAX_EVIDENCE` từ `10` lên `15`, nạp model embedding local ưu tiên cache.
- **Mở rộng ngữ cảnh liền kề không cần ingest lại (`ERA-91`, đang hoàn thiện local):** bổ sung Neighbor Chunk Expansion (`ordinal + 1`, tối đa `6` chunk nối thêm) để khắc phục lỗi cắt cụt danh sách/định nghĩa ở ranh giới `CHUNK_SIZE = 1000` mà vẫn giữ nguyên `chunk_id` gốc cho trích dẫn.

## 7. Rủi ro và vấn đề

| ID | Mô tả | Ảnh hưởng | Khả năng | Hướng xử lý | Người phụ trách | Trạng thái |
|---|---|---|---|---|---|---|
| R1 | Hàng đợi 16 PR Sprint 4 đang mở chưa merge, nguy cơ dồn conflict (đặc biệt trên `DESIGN.md`) | H | H | Chốt thứ tự merge theo dependency (`#220` → `#223` → `#224` → `#225`, `#219` → `#221` → `#228`, `#226` → `#227`), xử lý feedback trong ngày | R1/R2/R3/R4 | Open |
| R2 | NFR-02 mới đạt `44,89%`, còn cách mục tiêu `≥70%` dù đã tăng `2,89×` | H | H | Chạy đánh giá `ERA-91` (Neighbor Chunk Expansion); nếu vẫn dưới `70%`, ghi nhận trung thực nguyên nhân và giới hạn trong `EVAL_REPORT.md` và `POSTMORTEM.md` | R2/R3 | Open |
| R3 | Chưa có artifact load test đồng thời `ERA-72` trên stack thật, chưa kiểm chứng Runbook backup/restore & clone mới ≤15 phút, và giới hạn quota Judge (20 RPD/project) | M | M | Chạy workflow `#215` lấy p95 thật; diễn tập Runbook `#230` trên môi trường sạch; dùng `--skip-judge` tách pha research và chấm Judge theo lô `--resume` | R3/R4 | Open |

## 8. Bài học từ Retrospective

**Giữ:** tách PR nhỏ `<400` dòng (như `ERA-82A/B`, `ERA-83A/B/C`, `ERA-90A/B/C`), tốc độ review đầu tiên cải thiện rõ (`3,69 giờ` so với `6,52 giờ`), giữ báo cáo eval trung thực kèm số liệu tái lập.

**Cần sửa:** tránh dồn quá nhiều PR vào hai ngày cuối sprint gây nghẽn hàng đợi review và phát sinh conflict chéo nhánh trên `DESIGN.md`.

**Hành động:** mỗi owner ưu tiên khép feedback PR đang mở trước khi tạo nhánh mới; đóng băng code theo mốc chốt để hoàn thiện `POSTMORTEM.md`, kiểm chứng Runbook ≤15 phút, gắn tag `v1.0.0` và diễn tập demo cuối.

## 9. Kế hoạch chặng cuối Sprint 4 (chốt phát hành `v1.0.0`)

**Goal:** Đóng băng code, hoàn tất nghiệm thu NFR, phát hành tag `v1.0.0`, bàn giao Postmortem và demo cuối khóa.

- **Hoàn tất review & merge 16 PR đang mở** theo thứ tự dependency (`ERA-67`, `ERA-90`, `ERA-82`, `ERA-83`, `ERA-84`, `ERA-85`, `ERA-86`, `ERA-74`, các PR bổ sung của `ERA-69/72/73`).
- **Chạy đánh giá `ERA-91`** (Neighbor Chunk Expansion) để đo mức cải thiện NFR-02 & NFR-01, chốt số liệu cuối vào `docs/EVAL_REPORT.md` và `docs/DESIGN.md`.
- **Kiểm chứng Runbook ≤15 phút từ clone mới**, hoàn thiện `docs/POSTMORTEM.md`, gắn tag `v1.0.0` và quay/diễn tập demo cuối.

## 10. Cần hỗ trợ từ mentor

- Ưu tiên review/merge cụm PR lõi đang mở (trước hết `#220` `ERA-67` đã khép 6/6 nhận xét, `#223`–`#225` `ERA-90`, `#226`–`#227` `ERA-82`, `#219`/`#221`/`#228` `ERA-83`, `#229`–`#231`).
- Xác nhận tiêu chí nghiệm thu NFR-01 và hướng chốt nếu NFR-02 sau `ERA-91` vẫn dưới `70%` trước mốc đóng Sprint 4. *(Đã nhận quyết định chốt của mentor ngày 12/12: NFR-01 chấm theo Cách 1 `45/54 = 83,33%` — chưa đạt; `ERA-91` có hạn tới 12:00 ngày 13/12, sau đó đóng băng `v1.0.0` và ghi nhận trung thực "Không đạt" cho NFR-02 nếu vẫn dưới `70%` kèm phân biệt cấu hình CUDA vs CPU mặc định.)*
