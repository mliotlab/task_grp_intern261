# Enterprise Research Agent v1.0.0 — release candidate notes

**Chưa phát hành.** Snapshot kiểm tra: 13/12/2026, main `19ed09a`.
Tag dự kiến `era-v1.0.0` theo CONTRIBUTING; ngày phát hành và release SHA chưa chốt.
Tài liệu này không tạo tag hay GitHub Release. Chỉ publish sau khi khép [release checklist](RELEASE_CHECKLIST.md).

## Highlights

- Web app React/TypeScript, FastAPI, PostgreSQL/pgvector, Redis và hai worker riêng.
- Pipeline mặc định: plan → retrieve → extract → write → verify citations, theo dõi trạng thái bất đồng bộ.
- Report có nguồn, history/search, cancel/retry theo trạng thái và xuất Markdown/Save as PDF.
- Unit/integration, Docker browser E2E và coverage gate70%; đo chất lượng/hiệu năng là bằng chứng riêng.

## Features Must / Should

Delivered ở bảng này nghĩa là code đã merge tại snapshot, không phải mọi NFR đã nghiệm thu.

| Requirement | Tính năng | Code / bằng chứng |
|---|---|---|
| FR-01 Must | Đăng ký/đăng nhập, JWT hết hạn, route guard | #96; auth API và tests trên main |
| FR-02 Must | Collections, PDF/DOCX/Markdown ≤20MB, async ingestion | #97, ERA-59/60; local E5 384 chiều |
| FR-03 Must | Gửi câu hỏi → job ID | #98, Research API/worker |
| FR-04 Must | Poll status, tiến trình và lỗi | #98/#208; UI #216 đã merge; source blank-line/hint alignment có follow-up nhỏ |
| FR-05 Must | Pipeline5 bước, report Markdown, kiểm citation | ERA-63/64; chất lượng model thật chưa được kết luận |
| FR-06 Must | Mở chunk nguồn, page/filename và 404 an toàn | #129/#131; Docker E2E yêu cầu200, không chấp nhận501 |
| FR-07 Must | Cách ly dữ liệu theo người dùng | #194/#213; B không đọc được collection/job/document/chunk của A |
| FR-08 Should | History/search/phân trang | #159, backend ERA-57 |
| FR-09 Should | Markdown và PDF qua hộp thoại in | #160; giữ tiếng Việt/nguồn, chỉ export report succeeded |
| FR-10 Should | Cancel queued/running, Retry failed | #154/#208; conflict404/409 refresh, không tự lặp POST |

FR-11 web search và FR-12 feedback là Could, chưa triển khai; không tính là Delivered.

## Measured non-functional requirements

Không có số đo thì ghi **Pending**. Một CI xanh không thay citation audit hoặc research/API p95.

| NFR | Mục tiêu | Bằng chứng hiện có | Kết luận theo phạm vi |
|---|---|---|---|
| NFR-01 | ≥90% đúng trên ≥50 citation lấy mẫu | Main chưa có audit; strict audit trong #220/#225 còn dưới90%; xem evidence chờ review bên dưới | Pending |
| NFR-02 | ≥70% key-point coverage/30 câu; kiểm tay10 mẫu | Main có dataset/harness; #220/#225 đã có kết quả dưới70%, EVAL_REPORT #172 chưa merge | Pending |
| NFR-03 | API p95≤300ms; research p95≤180s; PDF100 trang≤120s | #209/#214 merged; concurrent load #215 chưa chạy nghiệm thu. Eval tuần tự có số đo ở #220/#225. Ingestion23.449s E5 /304.349s Gemini/100 trang | Partial: ingestion local Pass, Gemini Fail; API/concurrent-load Pending; eval tuần tự ghi riêng |
| NFR-04 | ≤2 retry; không mất job khi restart; upload idempotent | [ERA-68 verification](../eval/reports/ERA-68-reliability-authorization.md):209/209 ởdd4767a; backend CI mới xanh | Pass trong kiểm thử tự động; thử nghiệm execution hết hạn mô phỏng worker chết, chưa phải log kill/restart vận hành |
| NFR-05 | Bcrypt/JWT/authz, type/size limits, env secrets | Backend authorization/upload tests và A/B Docker E2E xanh; Hardening/security checklist #226/#227 đã merge; advisory/residual risks vẫn cần sign-off final release | Pass phạm vi test; release security review Pending |
| NFR-06 | JSON request_id/job_id; số job/status, step duration, error rate | JSON logging và timings có trong code; #219/#221/#228 đề xuất tracing/metrics, chưa merge/khép operational audit | Partial |
| NFR-07 | Coverage≥70%, lint/typecheck, OpenAPI khớp | Local unit 13/12: 462 pass, coverage 78.05%; full CI percentage is a separate scope | Pass phạm vi ghi nhận; chạy lại final release SHA |
| NFR-08 | Compose đủ FE/API/workers/DB/Redis; CI build/smoke | Docker E2E/backend CI xanh trên ancestor ERA gần nhất; external fresh-clone≤15min chưa có evidence | Pass stack CI; external acceptance Pending |

Nguồn số ingestion: `eval/benchmarks/ingestion/results/20261204T034644Z-local.json` và
`20261203T182445Z-gemini.json`, trường `pipeline_seconds`; `timings.total_seconds` lần lượt23.447/304.345s.
Môi trường đã ghi: macOS arm64, CPU8, RAM8GiB, Python3.13.9, source `b8a0752`, fixture100 trang/366 chunks.
Runner gọi trực tiếp ingestion task, **không gồm RQ queue wait**, không phải research p95.
DESIGN/benchmark README còn số làm tròn khác; cần owner ERA-62/74 đối chiếu raw JSON trước chốt số phát hành.

Recorded runs (lịch sử, không phải run của commit tài liệu/final release mới):

- [Backend CI e477f75](https://github.com/mliotlab/task_grp_intern261/actions/runs/48249165430): success, gồm unit/integration/OpenAPI và smoke.
- [Docker browser e477f75](https://github.com/mliotlab/task_grp_intern261/actions/runs/48249165377): success, mock LLM + E5/DB/queues thật; không bật frontend MSW.
- Local unit 09/12 trên baseline 2642b73, Python 3.11/Windows:450 passed,0 failed,0 skipped,1 dependency warning;78.39%. Không gán tỷ lệ unit-only cho full CI.

## Bằng chứng mới ở PR chưa merge (kiểm tra 11/12/2026)

Phần này ghi kết quả do các owner công bố, chưa thay bảng nghiệm thu của main/final release.
Baseline #220 dùng code5604508 + harness fix4a6b08c, 80 PDF/25,490 chunks, prompt v1.
After #225 dùng code98b8c1e, prompt v2/reranker RTX4050, 80 PDF (25,490 corpus chunks;
25,496 tổng DB ở run). Cả hai dùng30 câu cùng dataset SHA và Judge gemini-3.6-flash.

| Metric | Baseline #220 | After #225 | Kết luận có giới hạn |
|---|---|---|---|
| NFR-01 strict từng chunk | 42/52=80.77% | 45/54=83.33% | Cả hai Fail ngưỡng90% |
| NFR-01 joint support | — | 49/54=90.74% | Owner báo Pass theo tiêu chí joint; tách khỏi strict, cần mentor chốt tiêu chí nghiệm thu |
| NFR-02 coverage/30 câu | 15.56% | 44.89% | Cả hai Fail ngưỡng70%, dù after tăng29.33 điểm phần trăm |
| NFR-03 server_e2e p95 | 166.625s | 129.012s | Đạt180s trong eval30 job tuần tự; không thay concurrent load ERA-72/API p95 |

Raw JSON đã đối chiếu: [baseline a85acc7](https://github.com/mliotlab/task_grp_intern261/blob/a85acc74e19b6d3a18de1813da985aae992fb587/enterprise-research-agent/eval/reports/era67-baseline-summary.json),
[after 2768868](https://github.com/mliotlab/task_grp_intern261/blob/2768868567eb74c41ff57fc709b032b818d56d5a/enterprise-research-agent/eval/reports/era90c-after-summary.json).
Run baseline ghi16 báo cáo kiểm tay (12 trả lời +4 abstention). Các thay đổi #223/#224,
báo cáo #225 và Prompt Card #229 còn chờ review/merge; không gọi reranker/prompt v2 là đã phát hành.

## Known issues and limitations

- EVAL_REPORT #172 và evaluation #220/#225 chưa merge; NFR-02 vẫn dưới ngưỡng. API/concurrent-load p95 chưa nghiệm thu; chưa đủ điều kiện release.
- Workflow #215 đã merge; chưa có manual load run tại audit 13/12 nên API/concurrent p95 chưa nghiệm thu.
- UI polish nguồn/export/câu hỏi và luôn hiển thị extract đã merge trong #216; follow-up chuẩn hóa dòng trống nguồn/canh hint đang được chuẩn bị riêng.
- PDF dùng browser Save as PDF, cần thao tác người dùng; không có endpoint sinh PDF server-side.
- Cancel có hiệu lực ở ranh giới bước; lời gọi model đang chạy có thể chờ timeout. Retry thủ công chỉ cho failed.
- Reconciler có ngưỡng stale và maintenance interval; restart không đảm bảo mọi job phục hồi tức thì.
- Dataset guide trên main liệt kê27 PDF; live evaluation #220/#225 dùng80. Cần đồng bộ manifest/source/license/checksum và quyết định corpus, không trộn hai cấu hình khi nghiệm thu50–100 tài liệu.
- Không có web search/feedback; model mock chỉ kiểm tra plumbing. Chi phí/quota/độ trễ Gemini cần ghi ở mỗi run thật.
- Runbook #230, Prompt Card #229, metrics #219/#221/#228 và Test Plan #217 chưa merge; WSR-S4 có PR #232. Còn POSTMORTEM/demo, backup/restore/external-clone và đóng gói license/source notices cho final artifact.

## How to run / upgrade

Từ thư mục repo: `cd enterprise-research-agent`, copy `.env.example` thành `.env`, kiểm provider,
secret, ports/CORS rồi `docker compose up -d --build --wait`. Mở `http://localhost:5173` và đăng ký.
Mặc định mock LLM/local E5 không cần API key; cold download có thể lâu.
Xem [README](../README.md#getting-started). RUNBOOK của ERA-84 phải merge và được kiểm chứng trước release.
API tự chạy Alembic; backup DB + uploads, dừng writers, chạy migration và health/smoke trước nâng cấp.
Không dùng `down -v` để xử lý lỗi vì xóa dữ liệu. Không tự tag/publish từ snapshot này.

## Third-party licenses

| Thành phần | License / terms |
|---|---|
| Mã nguồn nhóm / câu hỏi do nhóm viết | [MIT](../../LICENSE); không phủ lên tài liệu nguồn bên thứ ba |
| NIST PDFs | Thường public domain tại U.S.; ghi nguồn, kiểm third-party notices: [NIST](https://www.nist.gov/copyrights-disclaimers), [corpus](../eval/datasets/README.md) |
| Local multilingual-e5-small | [MIT model card](https://huggingface.co/intfloat/multilingual-e5-small) |
| Gemini generation/embeddings | [API terms](https://ai.google.dev/gemini-api/terms), hosted model; không gọi là MIT |
| FastAPI/Pydantic/SQLAlchemy/Alembic, React/Vite, LangChain | MIT; giữ upstream notices |
| sentence-transformers/Transformers/Google SDK/bcrypt, TypeScript/Playwright | Apache-2.0 |
| Uvicorn/PyTorch/lxml; RQ | BSD-3-Clause; RQ BSD-2-Clause |
| PyMuPDF/MuPDF | [AGPL-3.0 hoặc commercial](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright); v1.0.0 giữ AGPL build theo quyết định mentor ở PR #230; cung cấp source/notices khi phân phối image |
| PostgreSQL/pgvector | PostgreSQL License |
| Redis7 image | Theo version thực tế:≤7.2 BSD-3-Clause;7.4 RSALv2/SSPLv1; [upstream](https://redis.io/legal/licenses/), ghi digest trước phát hành |
| Plus Jakarta Sans | SIL OFL1.1 |

Inventory chi tiết thuộc README ERA-84. Giữ pip/npm inventories và image digests của bản phát hành;
MIT của repo không tự giải quyết quyền phân phối toàn bộ dependency.

## Contributors / release decision

Nguyễn Gia Huy, Nguyễn Hoàng Nhân, Nguyễn Huỳnh Gia Bảo, Huỳnh Nguyễn Huy Hoàng.
Release owner/mentor chốt checklist, final SHA và ngày trước khi tạo `era-v1.0.0`/GitHub Release.
Snapshot hiện tại: **chưa đủ điều kiện phát hành**, không tự đánh dấu các chỉ tiêu còn thiếu là đạt.

Quyết định v1.0.0 theo [review mentor](https://github.com/mliotlab/task_grp_intern261/pull/230#issuecomment-7644916491): giữ PyMuPDF để không thay parser/chunks đã dùng đo eval và ingestion.
Mã do nhóm viết giữ MIT; Docker image có PyMuPDF/MuPDF nên khi phân phối phần tương ứng phải
tuân thủ AGPL-3.0, giữ license/notices và cung cấp mã nguồn tương ứng tại [repo công khai](https://github.com/mliotlab/task_grp_intern261).
Kèm đúng release SHA và thông tin nguồn/build của dependency trong image; MIT không phủ lên phần AGPL.
Theo chính sách nhóm, trước khi đưa vào sản phẩm đóng hoặc sản phẩm thương mại phải thay PyMuPDF
hoặc có license thương mại Artifex. Việc thay parser sau v1.0.0 cần chạy lại ingestion, ERA-62, eval và cập nhật ADR/DESIGN.

Tại snapshot mới, #215/#216/#226/#227/#231 đã merge. Runbook #230 còn blocker runtime proof;
Test Plan #217 đã approve nhưng đang sửa conflict. Kết quả performance/quality vẫn phải gắn đúng SHA/run/phạm vi.

Kiểm tra local 13/12 trên main19ed09a: 462 unit pass, 0 fail/skip, 1 warning, coverage78.05% qua gate70.
Không thay thế full integration, operational runbook proof hoặc p95 load bằng unit result.
