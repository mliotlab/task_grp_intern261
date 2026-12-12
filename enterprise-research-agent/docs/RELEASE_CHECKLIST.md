# Release readiness audit — ERA-86

Ngày 11/12/2026 · baseline main `563d435` · Requirement Mục11 và tài liệu kỹ thuật Mục8.2.
Đánh giá **file có mặt**, **bằng chứng thực thi** và **release sign-off** riêng biệt.
Có file/PR không đồng nghĩa nội dung đã đủ hoặc criterion đã Pass.

## Danh mục tài liệu / artifact

Paths tương đối với `enterprise-research-agent/`. 'Missing' nghĩa là không có trong baseline main,
không phủ nhận công việc đang ở PR khác. Không tạo tài liệu rỗng để tick đủ danh mục.

| Deliverable | Có trên baseline? | Trạng thái / phần phải chốt |
|---|---|---|
| `docs/PRD.md` | Yes | Giữ scope Must/Should, đối chiếu FR/NFR với Test Plan; Could không tự nâng thành Delivered |
| `docs/DESIGN.md` | Yes | Đối chiếu triển khai; reconcile số ingestion khác raw JSON trước publish |
| `docs/adr/` | Yes,8 files | 0001–0005,0007,0009,0010; đối chiếu status/quyết định với cấu hình release |
| `docs/TEST_PLAN.md` | Yes | #162/#210 merged; #217 đã mở, checks success/skipped; chưa merge, cập nhật Jira/status/coverage/evidence |
| `docs/EVAL_REPORT.md` | Missing | #172 mở, đã tham chiếu evaluation #220; #220/#225 có số quality/latency nhưng chưa merge, NFR-02 còn Fail |
| `docs/RUNBOOK.md` | Missing | ERA-84 chưa push: Runbook/README đã cập nhật563d435; còn external clone≤15min và restore proof |
| `docs/PROMPT_CARD.md` | Missing | #229 mở; mô tả prompt v2/reranker phụ thuộc #223/#224, chưa là cấu hình main |
| `docs/POSTMORTEM.md` | Missing | Owner S4: kết quả, timeline, root causes, cải tiến, đóng góp; không thay bằng template root |
| `docs/SECURITY_CHECKLIST.md` | Missing | #227 mở, phụ thuộc hardening #226; cần review findings/audits và không còn high severity chưa xử lý |
| `docs/api/openapi.yaml` | Yes | Kiểm export lại ở final SHA; baseline backend CI48249165430 đã success |
| `docs/reports/WSR-S1.md` | Yes | Snapshot S1, giữ mốc chốt lịch sử |
| `docs/reports/WSR-S2.md` | Yes | Snapshot S2; không sửa ngược số liệu để khớp trạng thái hôm nay |
| `docs/reports/WSR-S3.md` | Yes | Snapshot S3; các PR đã merge sau cutoff ghi trong evidence mới |
| `docs/reports/WSR-S4.md` | Missing | Scrum Master chốt đủ10 mục, worklog và metrics release |
| `docs/RELEASE_NOTES.md` | Added by this PR | Candidate notes, chưa publish; có Must/Should, NFR01–08, limits/licenses |
| `docs/demo/` slides + video≤5min | Missing | Nhóm cung cấp slide, video và phiên bản ứng với release |
| Migration + seed/sample script | Yes | Alembic0001–0003; `backend/scripts/smoke_stack.py` tạo data tổng hợp. Kiểm migration/restore ở target |
| Dataset version/corpus | Yes, questions v0/v1 | Main guide27 PDF/30 câu; live eval #220/#225 dùng80 PDF, cần đồng bộ manifest/source/license/checksum và approval |
| Repository tag / GitHub Release | Not verified/published by this PR | Chốt final SHA sạch, CI/review, rồi owner tạo `era-v1.0.0` và publish notes |

## Release gates chưa đóng

- [ ] Review/merge evidence #220/#225; chốt tiêu chí strict/joint NFR-01 và khép NFR-02 (15.56%→44.89%, vẫn dưới70%); giữ raw counts/sample IDs/judge/manual audit.
- [ ] Merge workflow #215 rồi đo API/concurrent research p95, counts/concurrency/errors/config/SHA; eval tuần tự166.625s/129.012s không thay load gate300ms/180s.
- [ ] Xử lý ingestion Gemini304.349s>120s: ghi Fail/giới hạn hoặc quyết định phạm vi, không gọi chung mọi provider đều đạt.
- [ ] Review/merge tracing/metrics #219/#221/#228; audit log correlation, status counts, step timings/error rate; không suy ra operational acceptance từ code chưa merge.
- [ ] Khép review UI #216 và merge Test Plan #217; UI frontend/Docker E2E hiện xanh, nhưng required CI của final release HEAD vẫn phải xác nhận lại.
- [ ] RUNBOOK/README được người ngoài nhóm chạy từ clone mới≤15min; attach transcript/time/hardware/SHA/ảnh.
- [ ] Chạy restore DB+uploads trong recovery stack, đối chiếu revision/counts/citation và lưu log thực tế.
- [ ] Hoàn thiện EVAL_REPORT/PROMPT_CARD/POSTMORTEM/SECURITY_CHECKLIST/WSR-S4/demo.
- [ ] Đồng bộ corpus manifest27/80 PDF với run đánh giá, nguồn/license/checksum và quyết định mentor; ghi rõ mọi deferral.
- [ ] Chốt license PyMuPDF, Redis version/digest, reranker/model nếu #224 được chọn; giữ dependency notices/inventory của artifact.
- [ ] Release owner/mentor kiểm tra lại, chốt final SHA/ngày/tag/GitHub Release.

## Cách kiểm chứng lại

Tại `enterprise-research-agent/`, dùng môi trường Python3.11 đã cài `backend[dev,ingest,llm,load]`:

```bash
cd backend
ruff check . ../eval
ruff format --check . ../eval
python scripts/export_openapi.py --out ../docs/api/openapi.yaml
git diff --exit-code -- ../docs/api/openapi.yaml
pytest --cov --cov-report=term-missing --cov-report=xml
```

Full pytest cần PostgreSQL/Redis, schema được Alembic khởi tạo và env giống backend CI.
Tại `frontend/`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm run test -- --run`, `npm run build`.
Tại `e2e/`: theo `e2e/README.md`, dùng Compose của ERA-52, không tạo stack khác hoặc bật MSW cho CI.
Rerun trên final release SHA; kết quả local unit-only450/78.39% không thay full integration/Docker hay acceptance15min.

Lưu cho từng lần kiểm: SHA/date, người chạy, command/env/provider/model, pass/fail/skip counts,
coverage, run URL và artifact đã loại secret. Lấy template từ `../../docs/templates/` nếu cần;
template trống không tính là deliverable đã hoàn thành.

**Quyết định tại snapshot:** chưa release-ready. Checklist này ghi gap để phối hợp owner,
không tự publish, tạo tag hay sửa thay những tài liệu thuộc task khác chưa có bằng chứng.
