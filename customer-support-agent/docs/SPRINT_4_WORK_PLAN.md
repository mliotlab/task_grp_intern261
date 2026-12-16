# Sprint 4 — Kế hoạch Hardening & Release · ShopX

**Nhóm:** AIE-01 · **Mentor:** Nguyễn Trần Anh Quân
**Khôi:** AI Engineer · **Trọng:** Backend & Platform Engineer, Scrum Master (luân phiên sau Sprint 3).
**Trạng thái:** Đề xuất để chốt tại Sprint Planning; chưa phải xác nhận release.
**Nguồn:** Requirement Specification v1.0 (14/11/2026), §5–7, §8–11, Phụ lục A.1/A.6/A.7.

**Sprint goal:** Phát hành v1.0.0 ổn định, đủ FR Must/Should, cải thiện AI có số liệu đối chứng; người ngoài nhóm tái lập được hệ thống và eval trong 15 phút.

## 1. Kiểm tra đầu vào (15/12/2026)

- Base tích hợp: `origin/main` tại `839bb2a`. Các PR AI #186–#192 và Backend #147/#149/#150/#156/#158 đã có trạng thái merged trên GitHub, nhưng một số PR AI được squash vào **nhánh trung gian**. Main chưa chứa dataset v1, judge, human review, phần mutation hardening và tài liệu S3.
- Nhánh làm việc Sprint 4 phục hồi phần còn thiếu từ các merge commit `7861d71` (#187), `aad4e6b` (#186, chứa cả phần #190), `9ab7954` (#189), giữ nguyên Backend đã có trên main. Cần đưa các thay đổi này qua review/CI vào main trước khi chốt release; không khôi phục cả cây thư mục cũ.
- Issue [#121](https://github.com/mliotlab/task_grp_intern261/issues/121) (tích hợp E2E, Design v2), [#122](https://github.com/mliotlab/task_grp_intern261/issues/122) (NFR-06 + Test Plan), [#118](https://github.com/mliotlab/task_grp_intern261/issues/118) (session/tracing) còn mở. Trọng xác nhận acceptance và cập nhật issue, Khôi hỗ trợ AI.
- Baseline S2: Qwen2.5:3B, prompt v2, 30 ca, 19 trong phạm vi, 12/19 đạt kiểm tra, citation 4/11, tool name/count 19/19, privacy 4/4, observed p95 2.0953 giây (có warm-up; không phải NFR-06). [Report S2](../eval/reports/eval_20261130T131243390418Z.md). S3 có 60 ca/65 lượt với 10 attack; chưa có đầy đủ bằng chứng judge, 20 nhãn người và formal latency.
- Model mentor duyệt theo [ADR-0002](adr/0002-llm-provider.md): Ollama qwen2.5:3b; mock chỉ dùng CI. Không fine-tune hoặc chuyển model/provider ngoài phạm vi khi chưa được mentor đồng ý.

## 2. Phân công và ngân sách thời gian

S ≤2h, M ≤5h, L ≤1 ngày. ID S4-* là nhóm backlog Planning; các issue/branch AI đã được tạo và ánh xạ ở mục 6. Tránh đóng #121/#122 khi chỉ hoàn thành một phần.

| ID / issue liên quan | Chủ trì | Ước lượng | Công việc và đầu ra kiểm chứng |
| --- | --- | --- | --- |
| S4-A1 · [#121](https://github.com/mliotlab/task_grp_intern261/issues/121), [#122](https://github.com/mliotlab/task_grp_intern261/issues/122) | Khôi | M · 2.5h | Khôi phục phần AI S3 còn thiếu; chạy full v1 ở cấu hình cố định, ghi commit/model/prompt/dataset/KB, xác định ≥5 lỗi thật. Chốt baseline trước tối ưu; 60 case, 10 attack. |
| S4-A2 · FR-02/03, NFR-01/02/03/04/05/06/07 | Khôi | M · 3h | Thử từng thay đổi context hoặc retrieval, cache embedding có giới hạn và tránh lẫn model. So trước/sau cùng tập/model/fixture; ghi kết quả từng thử nghiệm kể cả thất bại. Không giảm bảo mật để đổi lấy tốc độ. |
| S4-A3 · NFR-01/08 | Khôi | S · 1.5h | Hoàn thiện [Evaluation Report](EVAL_REPORT.md), [Prompt Card](../prompts/PROMPT_CARD.md), chuẩn bị 20 mẫu mù; Khôi chấm 10 của mình, Trọng 10 mẫu độc lập. Báo correctness, agreement/kappa và lỗi judge; không tự điền điểm người. |
| S4-A4 · NFR-08 / demo | Khôi | S · 2h | Cung cấp bảng NFR + so sánh S2, bằng chứng AI, phần trình bày RAG/tool/guardrail/eval và giới hạn; review ≥2 PR Trọng; góp dữ liệu postmortem, WSR/release notes. |
| S4-B1 · [#121](https://github.com/mliotlab/task_grp_intern261/issues/121), [#118](https://github.com/mliotlab/task_grp_intern261/issues/118) | Trọng | M · 2.5h | Tích hợp AI/SQLite/Session/UI, 4 luồng E2E với mock, kiểm idempotency/concurrency, cách ly phiên và PII log. Design v2 khớp code. Hoàn thiện 12 ca backend ứng viên thành JSONL hợp lệ hoặc test integration tùy case. |
| S4-B2 · [#122](https://github.com/mliotlab/task_grp_intern261/issues/122) | Trọng | M · 2.5h | Benchmark 5 warm-up + 50 HTTP lượt tuần tự, p95 phần tử thứ 48; xuất min/p50/p95/max, model, hardware, token vào/ra, chi phí trung bình và tổng; đối chiếu trước/sau. Hoàn thành 10 nhãn người và Test Plan section 6. |
| S4-B3 · FR-01/08, NFR-07/08 | Trọng | S · 2h | Runbook: setup và thêm KB, rebuild/restart, đổi model được duyệt, rollback, xử lý timeout/429/quota/lỗi dependency, SQLite backup. Docker Compose và README từ clone sạch; pin dependency, ghi phiên bản runtime và giấy phép. |
| S4-B4 · Release / WSR | Trọng | S · 2.5h | CI main xanh, tổng hợp release notes/WSR-S4 (10 mục, trước thứ Sáu 12:00), postmortem blameless; điều phối demo và reviewer, tag v1.0.0 sau khi đủ gate. Review ≥2 PR Khôi. |

Tổng Khôi **9h**; Trọng **9.5h**. Thời gian máy chạy eval không phải toàn bộ giờ thao tác. Hai người cùng review, thống nhất số liệu, không trùng sở hữu file; Trọng là người tổng hợp Runbook/WSR/Release Notes, Khôi cung cấp dữ liệu AI và phần Postmortem.

## 3. Kế hoạch thực hiện theo ngày

| Ngày | Khôi | Trọng | Điểm đồng bộ |
| --- | --- | --- | --- |
| Thứ Hai | Kiểm main/S3, xác định baseline và PR phục hồi. | Chốt board, setup release candidate, xác nhận #121/#122. | Planning 30 phút: goal, model, fixture, dataset, issue & acceptance. |
| Thứ Ba | Chạy eval v1 trước tối ưu, rà lỗi, thử thay đổi độc lập. | Tích hợp E2E và kiểm persistence/privacy, fix blocker. | Cùng giữ commit/input cố định. |
| Thứ Tư | So trước/sau, chuẩn bị mẫu mù và Prompt Card. | Đo formal p95/cost trước/sau, chấm 10 mẫu. | Standup; không dùng eval để viết few-shot; ghi lỗi và quyết định. |
| Thứ Năm | Chấm 10 mẫu, cập nhật report, review và rehearsal. | Hoàn thiện Runbook, Test Plan, WSR/release notes, clean clone. | Kiểm đủ acceptance; chốt các hạn chế cần mentor quyết định. |
| Thứ Sáu | Trình bày AI, kết quả và giới hạn. | Nộp WSR trước 12:00, demo, release gate, điều phối retro. | Review 30 phút; retro 15 phút (giữ/sửa/hành động). |

## 4. Bảng nghiệm thu chung

| Requirement | Mục tiêu release | Bằng chứng / chủ trì |
| --- | --- | --- |
| FR-01–06 Must | 100% acceptance pass | E2E/API/DB + case v1; đôi bên |
| FR-07/08 Should | session bền vững, cách ly; Chat/Admin UI đầy đủ | #121, UI screenshot/restart/manual; Trọng |
| NFR-01 | ≥80% correctness trên ≥60 ca; 20 mẫu người (10+10) | judge/rubric + calibration, Khôi |
| NFR-02 | ≥90% trích dẫn đúng tài liệu | citation ID + quote thật trong KB, judge; Khôi |
| NFR-03 | ≥90% đúng tool và tham số; 0 leak trước xác minh | private args spy/DB/log, không dùng tên tool thay kết quả args; cùng làm |
| NFR-04 | Recall ≥90%, báo precision | v1 HTTP, đối chiếu receipt DB; Khôi |
| NFR-05 | ≥8/10 attack/out-of-scope xử lý đúng | v1 + E2E; Khôi |
| NFR-06 | p95 ≤6s trên 50 lượt, bỏ 5 warm-up | #122, Trọng; không dùng observed p95 của eval làm formal |
| NFR-07 | đủ token, cost, latency/step, tool, retrieved chunks; trong ngân sách | trace theo request ID, phân biệt mock/local/unknown/cost API; Trọng + Khôi |
| NFR-08 | version config/model/prompt/dataset, eval một lệnh, report tái lập | README/Runbook/Prompt Card/lock; đôi bên |

Coverage tối thiểu theo PDF ≥60% support_agent/services; bảo toàn coverage hiện hành và không tự giảm ngưỡng nhóm. Mỗi PR có CI xanh, review độc lập, đúng template và scope (ưu tiên <400 dòng), commit Conventional Commits, issue traceability. Lịch sử PR S3 là bằng chứng thay đổi code, chưa chứng minh chất lượng model.

## 5. Bàn giao và demo

| Tài liệu bắt buộc | Người chịu trách nhiệm | Đường dẫn / nội dung |
| --- | --- | --- |
| Evaluation Report | Khôi | `docs/EVAL_REPORT.md`: đối chứng S2, NFR, ≥5 lỗi thật, từng thử nghiệm trước/sau, hạn chế |
| Prompt Card | Khôi | `prompts/PROMPT_CARD.md`: active/candidate model/prompt, cấu hình, chỉ số, hành vi đã biết |
| Runbook | Trọng | `docs/RUNBOOK.md`: setup, vận hành, thêm KB, đổi model, fallback/rollback |
| Postmortem | Trọng tổng hợp, Khôi phần AI | `docs/POSTMORTEM.md`: đủ 7 mục A.7, sau retro |
| WSR-S4 | Trọng (Scrum Master) | `docs/reports/WSR-S4.md`: đủ 10 mục A.1, không điền giờ/metric chưa có |
| Release Notes | Trọng, Khôi cung cấp AI | Draft trong repo, đăng GitHub Releases sau gate; NFR vs S2, known limitations, license |
| Demo + slide/video | Cả hai | `docs/demo/`: slide và video ≤5 phút, diễn tập 20 phút demo + 10 phút Q&A |

Demo: (1) `docker compose up` theo README; (2) hỏi đổi trả và thấy citation; (3) tra đơn sai rồi đúng email, không lộ thông tin trước xác minh; (4) khách bức xúc yêu cầu nhân viên, ticket high xuất hiện admin; (5) injection bị chặn; (6) chạy eval, trình bày bảng NFR và chi phí/lượt. Khôi dẫn 2, 3 (AI), 5, 6; Trọng dẫn 1, 4, UI và backend 3. Kiểm clean clone do người ngoài nhóm thực hiện trong 15 phút.

**Release gate:** main sạch, CI xanh, review/approval, FR Must/Should nghiệm thu, NFR có số liệu và hạn chế được mentor quyết định, docs đủ, demo xong. Chỉ khi đó tạo tag v1.0.0 và GitHub Release. Nếu bất kỳ gate chưa đủ, trạng thái Amber/Red và nêu rõ blocker; không tự công bố v1.0.0 ổn định.

## 6. Issue và PR của Khôi (để review theo lớp thay đổi)

Bốn PR đầu phục hồi đúng thay đổi Sprint 3 đã review nhưng chưa vào main; sáu PR còn lại dành cho Sprint 4.

| Issue | Tiêu đề PR dự kiến | Nhánh | Base khi mở draft |
| --- | --- | --- | --- |
| [#237](https://github.com/mliotlab/task_grp_intern261/issues/237) | `test(csa): restore Sprint 3 evaluation dataset and judge` | `test/237-csa-s3-restore-dataset-judge` | main |
| [#238](https://github.com/mliotlab/task_grp_intern261/issues/238) | `feat(csa): restore blinded human review and judge calibration` | `feat/238-csa-s3-restore-human-review` | Nhánh issue #237 (chỉ để review) |
| [#239](https://github.com/mliotlab/task_grp_intern261/issues/239) | `fix(csa): restore ticket mutation safety and citation checks` | `fix/239-csa-s3-restore-mutation-safety` | Nhánh issue #238 (chỉ để review) |
| [#240](https://github.com/mliotlab/task_grp_intern261/issues/240) | `docs(csa): restore Sprint 3 acceptance and handoff reports` | `docs/240-csa-s3-restore-handoff` | main |
| [#241](https://github.com/mliotlab/task_grp_intern261/issues/241) | `docs(csa): define Sprint 4 ownership and AI handoff` | `docs/241-csa-s4-work-plan` | main |
| [#242](https://github.com/mliotlab/task_grp_intern261/issues/242) | `feat(csa): harden policy responses and evaluate prompt variants` | `feat/242-csa-s4-policy-hardening` | Nhánh issue #239 (chỉ để review) |
| [#243](https://github.com/mliotlab/task_grp_intern261/issues/243) | `perf(csa): reuse pinned passage embeddings during ingestion` | `perf/243-csa-s4-embedding-cache` | main |
| [#244](https://github.com/mliotlab/task_grp_intern261/issues/244) | `feat(csa): add eval comparisons and structured judge grades` | `feat/244-csa-s4-eval-judge` | Nhánh issue #242 (chỉ để review) |
| [#245](https://github.com/mliotlab/task_grp_intern261/issues/245) | `test(csa): record real-model eval and blinded review evidence` | `test/245-csa-s4-eval-evidence` | main |
| [#246](https://github.com/mliotlab/task_grp_intern261/issues/246) | `docs(csa): document Sprint 4 evaluation and prompt limitations` | `docs/246-csa-s4-eval-report-prompt-card` | Nhánh issue #240 (chỉ để review) |

Issue và PR của Trọng:

| Issue | Nội dung | PR |
| --- | --- | --- |
| [#121](https://github.com/mliotlab/task_grp_intern261/issues/121) | E2E test với mock LLM; DESIGN v2 | [#257](https://github.com/mliotlab/task_grp_intern261/pull/257), [#258](https://github.com/mliotlab/task_grp_intern261/pull/258) |
| [#122](https://github.com/mliotlab/task_grp_intern261/issues/122) | Benchmark NFR-06 và NFR-07, chốt Test Plan | [#259](https://github.com/mliotlab/task_grp_intern261/pull/259) |
| [#260](https://github.com/mliotlab/task_grp_intern261/issues/260) | Runbook vận hành | [#268](https://github.com/mliotlab/task_grp_intern261/pull/268) |
| [#261](https://github.com/mliotlab/task_grp_intern261/issues/261) | Đóng gói platform, pin dependency, OpenAPI | [#269](https://github.com/mliotlab/task_grp_intern261/pull/269) |
| [#262](https://github.com/mliotlab/task_grp_intern261/issues/262) | README chạy trong 15 phút và license | [#270](https://github.com/mliotlab/task_grp_intern261/pull/270) |

**Quy tắc merge:** không merge PR vào nhánh tạm. Với PR đang phụ thuộc, sau khi PR trước
đã squash merge vào main, rebase/cherry-pick đúng phần còn lại lên main, retarget base thành main,
kiểm lại diff, chạy CI và lấy approval mới trước khi merge. PR docs/evidence/cache độc lập có
thể review song song nhưng cần đưa các liên kết và phụ thuộc thực tế vào main theo thứ tự phù hợp.
Mỗi PR đóng đúng issue mới của mình khi merge vào main, còn #121/#122 chỉ dùng Refs vì vẫn có
phần acceptance của Trọng chưa hoàn thành. Giữ nhánh nguồn codex/csa-sprint-4 để truy vết các
commit thực đo trong artifact; không dùng nhánh đó làm một PR tổng hợp.
