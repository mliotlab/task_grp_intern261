# Evaluation Report – Enterprise Research Agent (commit `56045081ecb296561b0c61c8b30533865d20aa93`)

**Evaluation snapshot:** 2026-12-09 (UTC)  
**Evaluated code commit:** `56045081ecb296561b0c61c8b30533865d20aa93`  
**Requirement source:** Requirement Specification v1.0, được diễn giải trong [PRD](PRD.md)  
**Design reference:** [DESIGN.md](DESIGN.md)  
**Report status:** 🟨 Partial evaluation — đã có live quality evaluation cho NFR-01/NFR-02 và research latency cho NFR-03. NFR-01 và NFR-02 chưa đạt threshold; synchronous API p95 vẫn chưa có kết quả load test trên Docker stack.

> **Evidence note:** Kết quả quality evaluation và các artifact audit được bổ sung trong [PR #220](https://github.com/mliotlab/task_grp_intern261/pull/220). PR này vẫn đang mở tại thời điểm cập nhật báo cáo. Các link artifact bên dưới trỏ tới branch `feat/ERA-67-quality-evaluation`; không giả định những file này đã có trên `main`.

## 1. Objectives

Đánh giá hệ thống Enterprise Research Agent theo các Non-Functional Requirements trong Requirement Specification v1.0. Báo cáo phân biệt kết quả đo trực tiếp, test evidence và các metric chưa có phép đo phù hợp.

| Metric | Threshold (from NFR) | Evaluation status |
|---|---|---|
| NFR-01 — Citation accuracy | Ít nhất 90% trong tối thiểu 50 citations được lấy mẫu ngẫu nhiên phải thực sự hỗ trợ nhận định đi kèm | **FAIL — 42/52 = 80.77%** trong manual audit |
| NFR-02 — Report quality | Coverage ít nhất 70% key points trên 30 câu hỏi; LLM-as-judge và kiểm tra thủ công 10 mẫu | **FAIL — 15.56% end-to-end key-point coverage**; đã có blind audit 10 báo cáo |
| NFR-03 — Performance | Research job p95 ≤180 giây; synchronous API p95 ≤300 ms; ingestion PDF 100 trang ≤120 giây | **PARTIAL** — research p95 đạt; Local E5 đạt ingestion; Gemini không đạt; API p95 chưa có stack load-test result |
| NFR-04 — Reliability | Tối đa 2 lần retry; không mất job khi worker restart; upload trùng idempotent | Có integration-test evidence với PostgreSQL/Redis thật. Worker recovery test mô phỏng RQ execution hết hạn/heartbeat dừng, không phải kill process thật |

NFR-05 đến NFR-08 được tổng hợp bằng chứng triển khai, test và CI trong Section 4.2.

## 2. Evaluation data

### 2.1 Dataset và corpus cho report quality

| Dataset | Số câu | Trạng thái | Vai trò |
|---|---:|---|---|
| Dataset v0 | 15 | Đã có trên `main` | Baseline ban đầu |
| Dataset v1 | 30 | Đã merge qua [PR #155](https://github.com/mliotlab/task_grp_intern261/pull/155) | Bộ câu hỏi dùng cho live baseline evaluation |

Dataset v1 giữ lại q01–q15 và bổ sung q16–q30. Có 11 câu hỏi tham chiếu nhiều tài liệu: q10, q11, q13, q14, q24, q25, q26, q27, q28, q29 và q30.

**Corpus dùng trong lần live evaluation:** 80 tài liệu NIST PDF, tổng cộng 25,490 chunks đã index, không ghi nhận lỗi ingestion trong run được báo cáo. Không đồng nhất con số này với quy mô corpus được mô tả ở một giai đoạn dataset trước đó; 80 PDF/25,490 chunks là cấu hình corpus được ghi trực tiếp trong artifact ERA-67.

Thông tin tái lập:

| Thuộc tính | Giá trị |
|---|---|
| Dataset version | `v1` |
| Question count | 30 |
| Dataset SHA-256 | `c02cf6cdab29bac4235505fafe2b9ddd3e3441b90b318fd8a1d83fe24992936e` |
| Corpus documents | 80 NIST PDF |
| Corpus chunks | 25,490 |
| Evaluation seed | `20261209` |
| Evaluation code commit | `56045081ecb296561b0c61c8b30533865d20aa93` |
| Reviewer | `R3-HoangNhan` |

Artifacts:
- [PR #155 — Dataset v1](https://github.com/mliotlab/task_grp_intern261/pull/155)
- [PR #220 — ERA-67 live quality evaluation](https://github.com/mliotlab/task_grp_intern261/pull/220)
- [ERA-67 quality evaluation report](https://github.com/mliotlab/task_grp_intern261/blob/feat/ERA-67-quality-evaluation/enterprise-research-agent/eval/reports/ERA-67-quality-evaluation.md)

### 2.2 Dataset cho ingestion benchmark

| Thuộc tính | Giá trị |
|---|---|
| Input | `NIST-SP-800-34r1-upd1-100p.pdf` |
| Nguồn | NIST SP 800-34 Rev. 1, Update 1 |
| Trang | 100 trang vật lý đầu tiên của PDF gốc |
| Kích thước | 657,990 bytes |
| SHA-256 | `32d9c29d8899b2c26be7cd145153e582db9f1cc11ba62245c573286373d769ec` |
| Chunk count | 366 |
| Chunk strategy | `advanced` |
| Chunk size / overlap | 1,000 / 150 ký tự |

Hai provider được benchmark trên fixture có cùng SHA-256 và cùng cấu hình chunking. Đây là benchmark riêng cho ingestion, không phải cấu hình của live quality evaluation.

### 2.3 Dataset cho retrieval benchmark

BM25 benchmark dùng một synthetic technical reference document được biểu diễn thành 30,000 chunks. Các phép đo sử dụng 1, 5 và 15 queries, mỗi trường hợp có 3 lần chạy; kết quả được so sánh về thời gian và tính nhất quán ranking/score.

Đây là benchmark tối ưu BM25 index, không phải kết quả end-to-end của NFR-02 hoặc NFR-03.

- [BM25 benchmark JSON](../eval/reports/bm25_benchmark.json)
- [Database loading benchmark JSON](../eval/reports/database_loading_benchmark.json)

## 3. Method

### 3.1 Evaluation strategy

| Requirement | Method | Environment / evidence |
|---|---|---|
| NFR-01 | Export citations từ các live research reports; lấy ngẫu nhiên ít nhất 50 mẫu; người kiểm tra đối chiếu claim với đúng chunk/document/page | 100 citations được export; sample 52; seed `20261209`; reviewer `R3-HoangNhan` |
| NFR-02 | Chạy 30 câu hỏi qua Research API; chấm key-point coverage bằng Judge; kiểm tra thủ công 10 báo cáo theo blind audit | Dataset v1, live Research API, Judge và manual audit; artifacts trong PR #220 |
| NFR-03 — ingestion | Gọi production `process_document()`; đo parse, chunk, embedding, rate-limit wait, retry wait và persist | PostgreSQL thật; Local E5 hoặc Gemini; fixture PDF 100 trang |
| NFR-03 — research | Đo `finished_at − created_at` trên live research jobs; phân tích queue wait, server run và processing time | 30 live evaluation jobs; dùng timing metadata từ ERA-81 |
| NFR-03 — synchronous API | Locust load test trên Docker stack thật; đo p95 và số request/lỗi theo endpoint | Workflow manual load-test được chuẩn bị trong PR #215; chưa có artifact stack run được dùng làm kết quả |
| NFR-04 | Integration tests cho transient/permanent errors, retry budget, expired RQ execution, reconciler recovery và duplicate upload | PostgreSQL 16/pgvector và Redis thật; PR #94 và PR #194 |
| NFR-05–08 | Unit, integration, Docker smoke, frontend CI, Playwright E2E và kiểm tra cấu hình triển khai | GitHub Actions và các PR liên quan |

### 3.2 Live quality evaluation environment

Cấu hình được ghi trong artifact ERA-67:

| Item | Value |
|---|---|
| Pipeline LLM provider | Gemini |
| Pipeline model | `gemini-3.5-flash-lite` |
| Prompt version | `v1` |
| Embedding model | `intfloat/multilingual-e5-small` |
| Embedding runtime | CUDA, RTX 4050 |
| Retrieval `TOP_K` | 5 |
| `MAX_EVIDENCE` | 10 |
| Judge provider | Gemini |
| Judge model | `gemini-3.6-flash` |
| Judge prompt version | `v1` |
| Judge prompt SHA-256 | `938f6534a8a398796ebbe1aa442f020e8f97d146a6539255074859622e7bc40b` |
| Evaluation seed | `20261209` |

Judge dùng `gemini-3.6-flash` theo ADR-0003 Section 6 sau khi model Judge dự kiến gặp lỗi 504 và tiêu hao daily request quota. Timeout của Judge được tăng từ 45 giây lên 120 giây trong thay đổi harness thuộc PR #220.

Trong 30 live research jobs:
- `30/30` jobs có trạng thái `succeeded`.
- Judge hoàn tất chấm 12 reports.
- 18 reports từ chối theo canonical abstention rule và được chấm bằng rule-based scoring, không phải Judge-generated coverage.
- Không có excerpt nào bị đánh dấu `unverified`.

### 3.3 Ingestion benchmark environment

Môi trường được ghi trong kết quả benchmark:

| Item | Value |
|---|---|
| OS | macOS 27.0.1 |
| Architecture | Apple Silicon / arm64 |
| CPU | 8 cores reported |
| RAM | 8 GiB |
| Python | 3.13.9, Anaconda build |
| Embedding dimension | 384 |
| Batch size | 32 |
| Application embedding limiter | 80 texts/minute |
| Chunk strategy | `advanced` |
| Chunk size / overlap | 1,000 / 150 |

Provider:
- Local: `intfloat/multilingual-e5-small`
- Gemini: `gemini-embedding-2`

Đây là một lần chạy cho mỗi provider, không phải repeated trials. Background system load không được kiểm soát hoàn toàn. Local E5 được khởi tạo lazy nên số liệu bao gồm chi phí khởi tạo model ở lần chạy benchmark.

Chi tiết tái lập fixture và lệnh chạy: [Ingestion benchmark README](../eval/benchmarks/ingestion/README.md).

### 3.4 Evaluation harness status

Các thành phần harness chính đã được merge:
- [PR #155](https://github.com/mliotlab/task_grp_intern261/pull/155): Dataset v1.
- [PR #163](https://github.com/mliotlab/task_grp_intern261/pull/163): schemas, checkpoint storage và Research API client.
- [PR #164](https://github.com/mliotlab/task_grp_intern261/pull/164): runner, resume CLI và integration tests.
- [PR #169–#171](https://github.com/mliotlab/task_grp_intern261/pulls?q=is%3Apr+169): Judge adapter, coverage và CLI.
- [PR #173](https://github.com/mliotlab/task_grp_intern261/pull/173): research latency summary/p95.
- [PR #174](https://github.com/mliotlab/task_grp_intern261/pull/174): citation export cho manual audit.
- [PR #193](https://github.com/mliotlab/task_grp_intern261/pull/193): `started_at`, `finished_at` và `processing_ms`.

Mock mode vẫn chỉ dùng để kiểm tra orchestration/offline behavior; không sử dụng mock report để tính answer quality. Kết quả NFR-01/NFR-02 trong báo cáo này lấy từ live Research API run được mô tả ở PR #220.

## 4. Results

### 4.1 NFR-01 đến NFR-04

| Metric | Threshold | Baseline | Current result | Pass? |
|---|---|---|---|---|
| NFR-01 — Citation accuracy | ≥90% / ≥50 random citations | Chưa có manual audit baseline | 100 citations được export; lấy ngẫu nhiên 52 mẫu; 42 supported, 10 unsupported: **80.77%** | **FAIL** |
| NFR-02 — Report quality | ≥70% key-point coverage / 30 questions; 10 manual samples | Dataset v0 có 15 câu; chưa có score baseline hợp lệ | 30/30 live jobs succeeded; end-to-end coverage **15.56%**; blind audit 10 reports/38 key points | **FAIL** |
| NFR-03 — Ingestion, Local E5 | 100-page PDF ≤120 s | Chưa có baseline provider comparison đã chuẩn hóa | JSON `20261204T034644Z-local.json`: `total_seconds = 23.447 s`; document `ready` | PASS — ingestion sub-metric |
| NFR-03 — Ingestion, Gemini | 100-page PDF ≤120 s | Chưa có baseline provider comparison đã chuẩn hóa | JSON `20261203T182445Z-gemini.json`: `total_seconds = 304.345 s`; `rate_limit_wait_seconds = 280.390 s` | FAIL — ingestion sub-metric |
| NFR-03 — Synchronous API | p95 ≤300 ms | Chưa có stack load-test result | Chưa có Locust result trên Docker stack thật được dùng làm bằng chứng. PR #215 vẫn mở và chờ manual workflow run | Not measured |
| NFR-03 — Research job | p95 ≤180 s | Chưa có live p95 baseline | 30 live jobs; `server_e2e_ms` p95 = **166.625 s**; không có job bị loại theo status | PASS — research sub-metric |
| NFR-04 — Retry budget | Tối đa 2 retries | Chưa có baseline | Integration tests kiểm tra transient retry, permanent error, attempt budget và terminal status | Test evidence available |
| NFR-04 — Worker recovery | Không mất job khi worker restart | Chưa có baseline | Test mô phỏng RQ execution hết hạn/heartbeat dừng; reconciler và worker mới phục hồi job trên PostgreSQL/Redis thật | Test evidence available; không phải process-kill test |
| NFR-04 — Idempotency | Upload cùng file không tạo document trùng | Chưa có baseline | Integration tests kiểm tra duplicate upload và document identity | Test evidence available |

**NFR-01 chưa đạt:** citation accuracy thấp hơn threshold 90% là 9.23 điểm phần trăm.

**NFR-02 chưa đạt:** end-to-end key-point coverage 15.56%, thấp hơn threshold 70%. Agreement giữa Judge và người kiểm tra cao không đồng nghĩa report quality đạt yêu cầu; hai bên có thể đồng ý rằng report đang thiếu key points.

**NFR-03 overall chưa thể kết luận PASS:** research p95 và Local E5 ingestion đạt; Gemini ingestion không đạt; synchronous API p95 chưa được đo bằng stack load test.

#### NFR-01 — Citation audit details

| Metric | Result |
|---|---:|
| Total exported citations | 100 |
| Random sample size | 52 |
| Sampling seed | `20261209` |
| Reviewer | `R3-HoangNhan` |
| Supported | 42 |
| Unsupported | 10 |
| Citation accuracy | **80.77%** |
| Cross-lingual translation issue | 0/52 |
| Single-marker citations | 31/32 = **96.88%** |
| Multi-marker citations | 11/20 = **55.00%** |

Phân tích theo loại marker:
- Với một marker đơn, 31/32 mẫu được đánh giá là supported. Case không đạt là `q14 [2]`.
- Với nhiều marker gắn vào một câu tổng hợp, chỉ 11/20 mẫu đạt. Nhóm multi-marker chiếm 9/10 citation không được hỗ trợ trong sample.
- Không ghi nhận lỗi do dịch Việt–Anh trong 52 mẫu; vấn đề chính nằm ở mức độ bao phủ của evidence so với claim.

Kết quả cho thấy các câu ghép nhiều vế đang có rủi ro cao: một chunk đơn lẻ có thể chỉ chứng minh một phần câu, nhưng câu trả lời lại gắn marker cho toàn bộ nhận định.

#### NFR-02 — Report coverage and manual audit

| Metric | Result |
|---|---:|
| Live questions scored | 30 |
| Successful research jobs | 30/30 |
| Unknown score | 0 |
| Unverified excerpt | 0 |
| End-to-end coverage | **15.56%** |
| Target | ≥70% |
| Reports with answers | 12 |
| Mean coverage among answered reports | 38.89% |
| Canonical abstentions | 18/30 |
| Judge-completed reports | 12 |
| Rule-scored abstentions | 18 |

Trong 12 reports có câu trả lời, mean key-point coverage là 38.89%. 18 canonical abstentions được chấm 0 theo rule. Con số abstention là một yếu tố làm giảm end-to-end coverage; riêng kết quả này chưa đủ để kết luận từng lần từ chối là false refusal nếu chưa đối chiếu expected answerability của từng câu.

**Blind manual audit:**

| Metric | Result |
|---|---:|
| Reports manually reviewed | 10 |
| Answered reports | 6 |
| Abstention reports | 4 |
| Total key points | 38 |
| Human–Judge agreements | 37/38 |
| Agreement rate | **97.37%** |
| Cohen's kappa | **0.907** |
| Human macro coverage | 15.00% |
| Judge macro coverage | 18.33% |
| Judge minus human | +3.33 percentage points |

Trên 6 reports có câu trả lời (`q11`, `q14`, `q15`, `q21`, `q26`, `q28`), human coverage là 6/23 key points; Judge coverage là 7/23, với agreement 22/23 = 95.65%.

Trên 4 reports từ chối (`q02`, `q13`, `q19`, `q23`), 15 key points đều được cả human và Judge đánh dấu không được cover. Sự đồng thuận này phản ánh cách scoring áp dụng cho abstention, không tự động chứng minh rằng hành vi từ chối là đúng hoặc sai.

Điểm bất đồng duy nhất là `q15`, key point 1: người kiểm tra đánh `no` vì report thiếu provenance của dữ liệu alignment; Judge đánh `yes` vì report đã nhắc provenance của training, testing và fine-tuning. Đây là trường hợp cần làm rõ rubric/định nghĩa key point để tránh Judge chấm rộng hơn yêu cầu thực tế.

#### NFR-03 — Research latency details

Các giá trị lấy từ summary JSON của live evaluation:

| Timing | Sample count | p95 |
|---|---:|---:|
| Client end-to-end | 30 | 169.045 s |
| Server end-to-end | 30 | **166.625 s** |
| Queue wait | 30 | 9.953 s |
| Server run | 30 | 161.833 s |
| Processing | 30 | 154.235 s |

`server_e2e_ms` p95 = 166.625 giây, thấp hơn threshold 180 giây khoảng 13.375 giây. `excluded_by_status` rỗng; không có job nào bị loại khỏi phép tính theo trạng thái.

Đây là phép đo trên 30 live research jobs của evaluation run. Không diễn giải kết quả này thành một Locust concurrency/load-test result. Synchronous API p95 vẫn là metric riêng và chưa có số đo stack load-test hợp lệ.

#### Ingestion timing details

| Timing | Local E5 | Gemini |
|---|---:|---:|
| `parse_seconds` | 0.503 s | 0.378 s |
| `chunk_seconds` | 0.005 s | 0.004 s |
| `embed_seconds` | 22.369 s | 303.662 s |
| `rate_limit_wait_seconds` | 0.000 s | 280.390 s |
| `retry_wait_seconds` | 0.000 s | 0.000 s |
| `persist_seconds` | 0.555 s | 0.282 s |
| `total_seconds` trong JSON | **23.447 s** | **304.345 s** |
| Document status | `ready` | `ready` |
| NFR-03 ≤120 s | PASS | FAIL |

Gemini hoàn tất ingestion và document chuyển sang `ready`, nhưng vượt ngưỡng khoảng 184.3 giây. Rate-limit waiting chiếm xấp xỉ 92.1% pipeline time. Với 366 chunks và application-side limiter 80 texts/phút, quota wait là nút cổ chai chính trong lần đo này.

**Discrepancy cần reconcile giữa các tài liệu:**

| Source | Local E5 | Gemini |
|---|---:|---:|
| Machine-readable JSON | 23.447 s | 304.345 s |
| Ingestion benchmark README | 23.881 s | 304.345 s |
| DESIGN.md | 34.1 s | 304.6 s |

Báo cáo này dùng machine-readable JSON làm nguồn số liệu cụ thể vì đó là artifact của lần benchmark được dẫn trong report. Tuy nhiên, README và DESIGN.md vẫn có số liệu khác nhau; cần phối hợp owner ERA-62 chốt run chuẩn và đồng bộ tài liệu. Không che giấu sai khác này hoặc coi các giá trị trên là đã được reconcile.

### 4.2 Evidence NFR-05 đến NFR-08

| NFR | Required behavior | Existing evidence | Gap / status |
|---|---|---|---|
| NFR-05 — Security | Password hashing, expiring JWT, authorization tại protected endpoints, file type/size validation và secret qua environment | PR #93 có authorization matrix: 13 protected routes, 9 loại credential sai, cross-user access trả 404. PR #129 kiểm tra owner đọc citation chunk và user khác nhận cùng 404. PR #194 bổ sung reliability/authorization verification | Có test evidence tốt. Compose development JWT fallback cần được xác nhận không được dùng trong production; deployment phải cung cấp secret hợp lệ qua environment |
| NFR-06 — Observability | JSON logs có `request_id`/`job_id`, job status, per-step duration và failure visibility | PR #90 ghi nhận logging context và step progress. PR #193 đã merge `started_at`, `finished_at`, `processing_ms` để đo research lifecycle. Worker tests kiểm tra steps và duration metadata | Timing metadata không còn là dependency mở. Request ID propagation ở ingestion và error sanitization vẫn cần được hoàn thiện/kiểm tra riêng |
| NFR-07 — Maintainability | OpenAPI contract check, backend coverage ≥70%, frontend lint/typecheck/build | Backend CI và frontend CI có trên GitHub Actions. WSR-S3 ghi nhận backend coverage 94% trong run [#47258424312](https://github.com/mliotlab/task_grp_intern261/actions/runs/47258424312), với 518 tests passed và 1 skipped. PR #161 đã merge coverage gate 70% | Coverage gate đã được merge; cần tiếp tục theo dõi required CI trên main và giữ các kiểm tra OpenAPI, Ruff, frontend lint/typecheck/build |
| NFR-08 — Deployment | Compose start frontend, API, workers, PostgreSQL/pgvector và Redis | PR #111 bổ sung Docker multi-stage images, E5 dependencies cho worker và backend smoke test. PR #131 đã merge frontend Playwright E2E golden path; PR #162 cập nhật Test Plan và traceability | Backend smoke và browser E2E đã có evidence. Finding cũ về healthcheck có thể dùng Redis worker registry stale cần được xác minh lại bằng fresh worker-kill/restart test; không coi test registry cũ là bằng chứng process health |

### 4.3 Supporting benchmark evidence

**BM25 index reuse benchmark:**

| Query count | Baseline median | Optimized median | Speedup | Ranking/score |
|---:|---:|---:|---:|---|
| 1 | 10,761.591 ms | 10,256.788 ms | 1.049× | Identical |
| 5 | 66,371.282 ms | 17,511.123 ms | 3.790× | Identical |
| 15 | 124,896.570 ms | 24,371.184 ms | 5.125× | Identical |

Với 15 queries, BM25 time giảm 80.49%. Đây là benchmark trên synthetic corpus với 30,000 chunks, không phải end-to-end research-job p95.

**Database authorized chunk loading benchmark:**
- 30,000 chunks.
- 1 warm-up run, 5 measured runs.
- Median loading time: 2,503.418 ms.
- Min/max: 1,530.153 / 4,639.413 ms.

Các benchmark trên là evidence cho tối ưu từng thành phần, không thay thế kết quả Locust hoặc report-quality evaluation.

### 4.4 Links to evaluation, benchmark and CI artifacts

| Evidence | Link | Interpretation |
|---|---|---|
| Dataset v0 | [questions.jsonl](../eval/datasets/v0/questions.jsonl) | 15 câu ban đầu |
| Dataset v1 | [PR #155](https://github.com/mliotlab/task_grp_intern261/pull/155) | 30 câu, đã merge |
| Harness schemas/client | [PR #163](https://github.com/mliotlab/task_grp_intern261/pull/163) | Đã merge |
| Eval runner/resume | [PR #164](https://github.com/mliotlab/task_grp_intern261/pull/164) | Đã merge |
| Judge/coverage/CLI | [PR #169–#171](https://github.com/mliotlab/task_grp_intern261/pulls?q=is%3Apr+169) | Các phần harness đã merge |
| Research latency summary | [PR #173](https://github.com/mliotlab/task_grp_intern261/pull/173) | Đã merge |
| Citation export | [PR #174](https://github.com/mliotlab/task_grp_intern261/pull/174) | Đã merge |
| ERA-67 quality evaluation | [PR #220](https://github.com/mliotlab/task_grp_intern261/pull/220) | Live baseline run và manual audits; PR đang mở tại report snapshot |
| Quality evaluation report | [ERA-67-quality-evaluation.md](https://github.com/mliotlab/task_grp_intern261/blob/feat/ERA-67-quality-evaluation/enterprise-research-agent/eval/reports/ERA-67-quality-evaluation.md) | 30-question result và error analysis |
| NFR-01 audit | [era67-nfr01-citation-audit.csv](https://github.com/mliotlab/task_grp_intern261/blob/feat/ERA-67-quality-evaluation/enterprise-research-agent/eval/reports/era67-nfr01-citation-audit.csv) | 52 citation samples |
| NFR-02 manual audit | [era67-nfr02-manual-vs-judge.csv](https://github.com/mliotlab/task_grp_intern261/blob/feat/ERA-67-quality-evaluation/enterprise-research-agent/eval/reports/era67-nfr02-manual-vs-judge.csv) | 38 key points trên 10 reports |
| ERA-67 summary JSON | [era67-baseline-summary.json](https://github.com/mliotlab/task_grp_intern261/blob/feat/ERA-67-quality-evaluation/enterprise-research-agent/eval/reports/era67-baseline-summary.json) | Machine-readable NFR-01/02/03 metrics |
| Citation correctness tests | [PR #99](https://github.com/mliotlab/task_grp_intern261/pull/99) | Unit/integration tests, không thay thế manual audit |
| Ingestion benchmark method | [README](../eval/benchmarks/ingestion/README.md) | Method, environment, fixture generation |
| Local E5 result | [JSON](../eval/benchmarks/ingestion/results/20261204T034644Z-local.json) | One observed run |
| Gemini result | [JSON](../eval/benchmarks/ingestion/results/20261203T182445Z-gemini.json) | One observed run; vượt 120-second target |
| BM25 result | [JSON](../eval/reports/bm25_benchmark.json) | Index reuse benchmark |
| Database loading result | [JSON](../eval/reports/database_loading_benchmark.json) | Authorized chunk loading benchmark |
| Research timing fields | [PR #193](https://github.com/mliotlab/task_grp_intern261/pull/193) | `started_at`, `finished_at`, `processing_ms` đã merge |
| Reliability/authorization | [PR #194](https://github.com/mliotlab/task_grp_intern261/pull/194) | Test evidence đã merge |
| Ingestion benchmark implementation | [PR #157](https://github.com/mliotlab/task_grp_intern261/pull/157) | Đã merge |
| Backend coverage gate | [PR #161](https://github.com/mliotlab/task_grp_intern261/pull/161) | Đã merge |
| Test Plan | [PR #162](https://github.com/mliotlab/task_grp_intern261/pull/162) | 28 test cases và requirement traceability; đã merge |
| Frontend E2E golden path | [PR #131](https://github.com/mliotlab/task_grp_intern261/pull/131) | Đã merge |
| API load-test baseline | [PR #209](https://github.com/mliotlab/task_grp_intern261/pull/209) | API Locust workload; cần phân biệt fixture với stack measurement |
| Research lifecycle load-test | [PR #214](https://github.com/mliotlab/task_grp_intern261/pull/214) | Research lifecycle workload |
| Manual Docker stack load workflow | [PR #215](https://github.com/mliotlab/task_grp_intern261/pull/215) | Đang mở; cần chạy workflow và đính kèm artifact để kết luận API p95 |
| Sprint 3 status | [PR #166](https://github.com/mliotlab/task_grp_intern261/pull/166) | WSR-S3 và trạng thái Sprint 3 |

Các artifact live evaluation được commit trên branch PR #220. Khi PR này merge, nên chuyển các link artifact từ branch URL sang đường dẫn tương ứng trên `main`.

## 5. Error analysis

**Scope note:** Các ví dụ dưới đây lấy từ live output, citation audit CSV và manual-vs-Judge CSV của ERA-67. Đây là các vấn đề về answer quality/citation support đã được quan sát trong evaluation, không phải bug implementation được suy đoán từ unit test.

| # | NFR / question | Expected key point | Actual observed | Citation / evidence | Root-cause category |
|---:|---|---|---|---|---|
| 1 | NFR-01 — `q14 [2]` | Citation phải hỗ trợ đầy đủ claim gắn với marker | Human audit đánh `unsupported`: nguồn nói về microservices liên kết lỏng lẻo và giao dịch liên dịch vụ, nhưng không chứng minh đầy đủ vế về cơ chế bảo mật chuyên biệt cho những giao dịch/kết nối đó | `NIST-SP-800-207A.pdf`, p.9; audit row `q14`, marker `[2]` | Claim rộng hơn evidence trong chunk; citation không đủ mức độ bao phủ |
| 2 | NFR-01 — `q26 [5]`, `[6]`, `[10]` | Mỗi citation phải hỗ trợ phần claim mà nó được gắn vào; tập citations cần bao phủ các vế của câu tổng hợp | Các chunk riêng lẻ chỉ hỗ trợ một phần. Ví dụ có chunk nêu service mesh cho authentication/authorization/monitoring nhưng không nêu cụ thể control plane, data plane và sidecar; chunk khác nêu các thành phần kiến trúc nhưng không chứng minh đầy đủ việc central management và enforcement độc lập với application code | `NIST-SP-800-204B.pdf`, pp.6/21/35 và `NIST-SP-800-207A.pdf`, p.11; audit rows `q26` | Multi-marker sentence tổng hợp nhiều vế nhưng evidence gắn vào không chứng minh toàn bộ nhận định |
| 3 | NFR-01 — `q21 [4]` | Citation phải hỗ trợ nhận định về phương pháp phát hiện được mô tả trong câu | Chunk được trích chỉ định nghĩa IDS/IPS, không chứa nội dung về anomaly-based detection hoặc false-positive risk | `NIST-SP-800-94.pdf`, p.15; audit row `q21`, marker `[4]` | Retrieval/citation selection không khớp với claim cụ thể |
| 4 | NFR-02 — `q14` | Report cần nêu policy-governed access, PDP/PEP và vai trò của service proxy trong bảo vệ giao tiếp giữa services | Report có nhắc không tin cậy ngầm dựa trên vị trí mạng và có nhắc mTLS/encryption, nhưng thiếu việc quyết định/thực thi truy cập theo policy, không nêu PDP/PEP và service proxy. Human audit: **0/4 key points**; Judge cũng không cover các key points này | Manual-vs-Judge CSV: `q14`, key points 1–4; citation audit có case `q14 [2]` | Retrieval và synthesis bỏ sót các cơ chế kỹ thuật cần thiết; câu trả lời dừng ở nguyên tắc tổng quát |
| 5 | NFR-02 — `q26` | Report cần nêu chi tiết mTLS, routing, ingress/egress proxy, certificate issuance, reference-monitor properties và việc các luồng truy cập đều đi qua PEP; đồng thời làm rõ policy được quản lý tập trung | Report có đề cập control plane/data plane/sidecar proxy và policy được quản lý tập trung, nhưng thiếu nhiều cơ chế triển khai cụ thể. Human audit: **1/4 key points** | Manual-vs-Judge CSV: `q26`, key points 1–4; citation audit rows `q26 [5]`, `[6]`, `[10]` | Retrieval evidence chưa đủ chi tiết và report synthesis bỏ sót nhiều vế trong câu hỏi |
| 6 | NFR-02 — `q28` | Report cần mô tả vai trò SP 800-53r5 như control catalog, các security/privacy baselines, cách tailoring và yêu cầu phê duyệt/lưu quyết định | Report chỉ đề cập chung về baseline/điều chỉnh, thiếu vai trò control catalog, các baseline theo mức tác động, thao tác tailoring cụ thể và traceability. Human audit: **0/4 key points** | Manual-vs-Judge CSV: `q28`, key points 1–4; citation audit `q28 [8]`, `NIST-SP-800-213.pdf`, p.16 | Thiếu evidence và thiếu tổng hợp các yêu cầu chi tiết trong câu trả lời |
| 7 | NFR-02 — `q15`, key point 1 | Report phải nêu đủ provenance của các nhóm dữ liệu liên quan, gồm cả alignment data theo key point và rubric | Người kiểm tra đánh `no` vì report thiếu alignment-data provenance; Judge đánh `yes` vì report đã nêu training, testing và fine-tuning provenance. Đây là bất đồng duy nhất trong 38 key points | Manual-vs-Judge CSV: `q15`, key point 1 | Rubric/key-point wording và Judge interpretation chưa đủ chặt; cần hiệu chỉnh để Judge không chấm rộng hơn yêu cầu |

**Pattern chính từ evaluation:**

1. **Multi-marker citation là điểm yếu lớn nhất của NFR-01.** Single-marker đạt 96.88%, trong khi multi-marker chỉ đạt 55%. 9/10 citation không được hỗ trợ thuộc nhóm multi-marker. Cần kiểm tra từng mệnh đề của câu ghép thay vì coi một chunk hỗ trợ một phần là đủ cho toàn câu.
2. **Report có xu hướng nêu nguyên tắc tổng quát nhưng thiếu cơ chế/điều kiện cụ thể.** `q14`, `q26` và `q28` cho thấy report có thể nhắc đúng chủ đề nhưng vẫn bỏ lỡ các key points quan trọng.
3. **Abstention ảnh hưởng đáng kể tới end-to-end coverage.** Có 18/30 canonical abstentions được rule-scored bằng 0. Đây là một pattern cần điều tra; phải đối chiếu answerability của từng câu với corpus trước khi phân loại là false refusal.
4. **Judge agreement cao nhưng không làm coverage đạt threshold.** Agreement 97.37% và κ = 0.907 cho thấy Judge nhìn chung gần với reviewer trong blind audit; tuy nhiên human macro coverage chỉ 15%, Judge macro coverage 18.33%. Vấn đề chính là nội dung report chưa cover đủ key points, không chỉ là sai lệch Judge.

## 6. Changes tried

### 6.1 Changes và benchmark đã có evidence

| Change | Before | After | Kept? |
|---|---|---|---|
| Local E5 provider cho ingestion | Gemini với limiter 80 texts/min vượt 120 s | Local E5 hoàn tất khoảng 23.447 s trong JSON run; Gemini khoảng 304.345 s | Yes — Local E5 là default theo ADR-0004; Gemini giữ làm provider so sánh |
| BM25 index reuse | Với 15 queries/30,000 chunks, median 124,896.570 ms; index được build nhiều lần | Median 24,371.184 ms; index build một lần; ranking và score giống baseline | Yes — tối ưu đã merge và benchmark được lưu trong JSON |
| Reconciler lease + cursor pagination | Có thể enqueue trùng và bỏ sót orphan sau batch 100 | Dùng `updated_at` làm lease và cursor `(updated_at, id)` để quét batch tiếp theo | Yes — có regression tests trên PostgreSQL/Redis thật |
| Retry status handling | Transient error có thể bị đánh dấu `failed` trước khi hết RQ retry budget | Chỉ ghi failed khi hết attempts hoặc lỗi permanent | Yes — covered by retry integration tests |
| Worker Docker dependencies | Local embedding dependency thiếu trong worker image | Worker image cài PyTorch CPU và `sentence-transformers`; Docker smoke chạy được E5 | Yes — backend smoke evidence |
| Citation source endpoint | `GET /v1/chunks/{chunk_id}` là stub 501 | API join chunks/documents, filter owner và trả source metadata/text | Yes — merged API + integration tests |
| Evaluation harness | Chưa có live run đầy đủ để đo citation accuracy và report coverage | Chạy 30 live questions, export 100 citations, manual audit 52 citations và 10 reports | Yes — đã có baseline; cả NFR-01 và NFR-02 đều chưa đạt target |

BM25 và database-loading benchmark là microbenchmarks, không dùng để tuyên bố toàn bộ NFR-03 đạt.

### 6.2 Implementation/reliability issues — không tính là answer-quality failures

Các vấn đề dưới đây được quan sát trong implementation, integration tests, review hoặc benchmark. Chúng được chuyển khỏi Error Analysis vì không phải lỗi câu trả lời đã được đo bởi live evaluation.

| # | Scenario / issue observed | Resolution / current status | Evidence |
|---:|---|---|---|
| 1 | Transient ingestion error bị ghi `failed` ngay từ lần lỗi đầu dù RQ vẫn còn retry budget | Đã sửa lifecycle: document quay về `queued`, worker re-raise để RQ retry; chỉ `failed` khi hết attempts hoặc lỗi permanent | [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 2 | Hai reconciler chạy đồng thời có thể enqueue cùng một stale job hai lần | Đã cập nhật `updated_at` trong transaction còn giữ row lock và bổ sung regression test | [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 3 | Orphan record đứng sau batch 100 live records không được phục hồi sau nhiều vòng reconcile | Đã sửa bằng cursor pagination `(updated_at, id)` và regression test | [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 4 | RQ 1.16.2 thỏa dependency range cũ nhưng thiếu API `JobStatus.CREATED` mà worker sử dụng | Đã đổi constraint sang `rq>=3.0,<4` và kiểm tra với RQ 3.0 | [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 5 | Citation source endpoint trước đó trả HTTP 501 | Đã implement endpoint và owner filter | [PR #129](https://github.com/mliotlab/task_grp_intern261/pull/129) |
| 6 | Worker image thiếu `sentence-transformers` nên Local E5 không chạy được trong Docker | Đã bổ sung dependencies và Docker smoke cho E5 | [PR #111](https://github.com/mliotlab/task_grp_intern261/pull/111) |
| 7 | Healthcheck có thể vẫn trả healthy dựa trên Redis worker registry cũ sau khi worker process chết | Finding từ review cần được xác minh lại bằng fresh process/container healthcheck; không dùng Redis registry cũ làm bằng chứng worker còn sống | [PR #111](https://github.com/mliotlab/task_grp_intern261/pull/111) |
| 8 | Ingestion error có thể lưu raw exception vào `Document.error`; ingestion context chưa được truyền đầy đủ qua `request_id` | Gap cần xử lý bằng error sanitization và correlation ID; chưa coi là đã khắc phục chỉ dựa trên report này | DESIGN R7 và observability evidence |

Worker recovery test trong PR #194 mô phỏng RQ execution hết hạn/heartbeat dừng, sau đó chạy reconciler và worker mới để hoàn tất job. Test không kill một real RQ worker process bằng `SIGKILL`/subprocess. Báo cáo chỉ mô tả đúng phương pháp đã kiểm thử.

## 7. Limitations and next steps

### 7.1 Current limitations

1. **NFR-01 chưa đạt:** Citation accuracy là 80.77%, thấp hơn threshold 90%. Multi-marker citations là nhóm có tỷ lệ unsupported cao nhất.
2. **NFR-02 chưa đạt:** End-to-end coverage là 15.56%, thấp hơn threshold 70%. 18 canonical abstentions và các report thiếu key points là hai pattern cần ưu tiên phân tích.
3. **Synchronous API p95 chưa đo trên stack thật:** PR #209/#214 cung cấp workload; PR #215 chuẩn bị manual workflow trên Docker stack, nhưng chưa có artifact run được dùng để kết luận API p95. Không dùng kết quả HTTP fixture làm backend measurement.
4. **Research p95 mới được đo trên 30 live evaluation jobs:** p95 166.625 s đạt threshold nhưng đây không phải concurrent Locust load test.
5. **Ingestion benchmark có discrepancy giữa JSON, README và DESIGN:** chỉ có một run/provider trong artifact đang dùng; cần chốt canonical run và đồng bộ tài liệu.
6. **Reliability recovery test có giới hạn phạm vi:** test dùng expired RQ execution/heartbeat simulation, không chứng minh đã kill/restart process thật trong môi trường Compose.
7. **Security/observability vẫn cần kiểm tra cấu hình deployment:** development JWT fallback không được sử dụng như production secret; ingestion cần hoàn thiện request ID propagation và error sanitization.
8. **Worker healthcheck cần fresh verification:** review cũ cho thấy Redis registry có thể stale; cần test process/container health trực tiếp.
9. **Không còn xem Dataset v1, runner, Judge, timing metadata, coverage gate hoặc browser E2E là PR pending:** các phần tương ứng đã merge qua #155, #163–#174, #193, #161, #131 và #162.

### 7.2 Proposed Sprint 4 improvements

Các đề xuất dưới đây cần được xác nhận khi Sprint 4 Planning; không mặc định là scope đã được mentor duyệt.

| Area | Proposed improvement | Completion evidence |
|---|---|---|
| NFR-01 | Xử lý câu có nhiều claim/multi-marker bằng cách chia claim thành mệnh đề nhỏ, gắn evidence theo từng mệnh đề và kiểm tra coverage trước khi phát hành citation | Chạy lại cùng bộ 52+ citations; audit CSV có sample seed, claim, marker, chunk/page và reviewer decision; đạt ≥90% |
| NFR-02 — Retrieval | Thử bổ sung từ khóa tiếng Anh song song với query tiếng Việt trong planning/retrieval để giảm lỗi truy hồi chéo ngôn ngữ | Retrieval/evaluation comparison trên cùng dataset v1, lưu query và evidence được retrieve |
| NFR-02 — Evidence budget | Đánh giá tăng `MAX_EVIDENCE` từ 10 lên 15 cho câu hỏi nhiều tài liệu; theo dõi cả latency và citation quality | Before/after trên cùng 30 câu, cùng corpus, model và Judge rubric |
| NFR-02 — Writing | Cho phép report tổng hợp bán phần nhưng phải ghi rõ khía cạnh nào thiếu evidence; không viết claim rộng hơn những gì citations chứng minh | Coverage tăng mà citation accuracy không giảm; manual audit kiểm tra claim–evidence |
| NFR-02 — Abstention | Phân loại 18 abstentions theo answerability của corpus; phân biệt đúng refusal với false refusal | Bảng từng question ID, expected behavior, evidence availability và actual behavior |
| NFR-02 — Judge | Làm rõ rubric cho các key points có điều kiện/phạm vi hẹp như `q15`; tránh Judge chấm `yes` khi chỉ cover một phần ý | Agreement report mới và ghi rõ mọi bất đồng trong manual-vs-Judge CSV |
| NFR-03 — API | Merge và chạy manual Docker stack Locust workflow của ERA-72; đo p50/p95/error rate/concurrency trên API thật | Actions run URL, environment, commit SHA, raw CSV/JSON/HTML, sample count và p95 cho từng endpoint |
| NFR-03 — Research | Đo thêm research load trên Docker stack và phân biệt queue wait, server run, processing | Load-test artifact có số job thành công, số lỗi, p95 và cấu hình concurrency |
| NFR-03 — Ingestion | Lặp benchmark ingestion trên cùng fixture vài lần/provider; reconcile JSON/README/DESIGN theo run chuẩn | Result JSON từng run, thống kê median/range và tài liệu đồng bộ |
| NFR-04 | Bổ sung test kill/restart worker process/container thật nếu cần chứng minh trực tiếp yêu cầu restart; xác minh healthcheck không dựa vào stale Redis registry | Compose run log, worker-kill/restart test và trạng thái healthcheck sau khi process chết |
| NFR-05 | Bảo đảm production Compose bắt buộc secret hợp lệ, không dùng public development fallback | Negative test khi thiếu secret và deployment configuration review |
| NFR-06 | Sanitize ingestion errors và truyền `request_id` xuyên API → RQ → worker | Integration test và JSON log sample có correlation ID, không lộ raw exception không cần thiết |
| NFR-07 | Duy trì coverage gate 70%, OpenAPI drift, Ruff và frontend lint/typecheck/build trong required CI | Required CI xanh trên main và gate fail khi coverage thấp hơn 70% |

### 7.3 Release interpretation

- **NFR-01: FAIL** — 80.77% citation accuracy, thấp hơn ngưỡng 90%.
- **NFR-02: FAIL** — 15.56% end-to-end key-point coverage, thấp hơn ngưỡng 70%.
- **NFR-03: PARTIAL** — research p95 166.625 s đạt; Local E5 ingestion đạt; Gemini ingestion không đạt; synchronous API p95 chưa đo trên Docker stack thật.
- **NFR-04: Test evidence available, scope-limited** — retry/idempotency/reconciliation có integration tests; recovery test hiện mô phỏng expired RQ execution, không tuyên bố đã kill process thật.
- **NFR-05–NFR-08:** Có evidence từ authorization, observability, coverage gate, Docker smoke và E2E; các gap cấu hình secret, request ID/error sanitization và worker healthcheck vẫn cần được theo dõi.

Không công bố NFR-01/02 đạt chỉ vì harness, dataset hoặc Judge đã được merge. Không công bố NFR-03 overall đạt chỉ vì một research p95 và một provider ingestion đạt ngưỡng. Chỉ cập nhật trạng thái PASS khi đủ kết quả theo đúng mẫu, ngưỡng và phạm vi của Requirement Specification.