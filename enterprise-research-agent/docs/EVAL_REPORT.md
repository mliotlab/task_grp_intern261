# Evaluation Report – Enterprise Research Agent

**Evaluation snapshot:** 2026-12-04  
**Repository baseline:** `main` — `67e0cb8287e646d7ed30dfb3355302ee091ea4a7`  
**Requirement source:** Requirement Specification v1.0, được diễn giải trong [PRD](PRD.md)  
**Design reference:** [DESIGN.md](DESIGN.md)  
**Report status:** Partial evaluation — một số NFR đã có bằng chứng kiểm thử/benchmark, NFR-01 và NFR-02 chưa có kết quả chất lượng chính thức.


## 1. Objectives

Đánh giá hệ thống Enterprise Research Agent theo các Non-Functional Requirements trong Requirement Specification v1.0.

| Metric | Threshold (from NFR) | Evaluation status |
|---|---|---|
| NFR-01 — Citation accuracy | Ít nhất 90% trong tối thiểu 50 citations được lấy mẫu ngẫu nhiên phải thực sự hỗ trợ nhận định đi kèm | Chưa đo. Có unit/integration tests cho citation validation nhưng chưa có manual audit đủ 50 citations |
| NFR-02 — Report quality | Coverage ít nhất 70% key points trên 30 câu hỏi; LLM-as-judge và kiểm tra thủ công 10 mẫu | Chưa đo. Dataset v1 và phần judge/coverage scoring chưa hoàn tất merge/tích hợp |
| NFR-03 — Performance | Research job p95 ≤ 180 giây; synchronous API p95 ≤ 300 ms; ingestion PDF 100 trang ≤ 120 giây | Đo một phần. Local E5 đạt ingestion target; Gemini không đạt. API p95 và research-job p95 chưa đo |
| NFR-04 — Reliability | Tối đa 2 lần retry; không mất job khi worker restart; upload trùng idempotent | Có integration tests với PostgreSQL/Redis thật và test worker termination/reconciliation; chưa có một báo cáo reliability run tổng hợp cho toàn bộ tiêu chí |

NFR-05 đến NFR-08 được tổng hợp bằng chứng triển khai, test và CI trong Section 4.2.

## 2. Evaluation data

### 2.1 Dataset cho report quality

| Dataset | Số câu | Trạng thái | Vai trò |
|---|---:|---|---|
| Dataset v0 | 15 | Đã có trên `main` | Baseline ban đầu |
| Dataset v1 | 30 | PR [#155](https://github.com/mliotlab/task_grp_intern261/pull/155) đang review tại snapshot này | Bộ đánh giá dự kiến dùng cho Sprint 3; giữ nguyên q01–q15 và bổ sung q16–q30 |

Dataset v1 dự kiến có 11 câu hỏi tham chiếu nhiều tài liệu: q10, q11, q13, q14, q24, q25, q26, q27, q28, q29 và q30.

Corpus v1 được mô tả trong PR #155 với 27 PDF, gồm 10 tài liệu kế thừa từ Corpus v0 và 17 tài liệu bổ sung. Vì PR #155 chưa merge tại snapshot này, báo cáo không coi corpus v1 là dữ liệu đã được tích hợp hoàn chỉnh trên `main`.

Links:
- [Dataset v0 trên main](../eval/datasets/v0/questions.jsonl)
- [PR #155 — Dataset v1 và Corpus v1](https://github.com/mliotlab/task_grp_intern261/pull/155)

**Chưa có kết quả NFR-02:** chưa có output live của đủ 30 câu, chưa có LLM-as-judge score và chưa có bảng 10 mẫu được kiểm tra thủ công. Không sử dụng FakeResearchAPI hoặc mock report để tính coverage.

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

Cả hai provider được chạy trên cùng input SHA-256, cùng cấu hình chunking và cùng môi trường ghi trong JSON kết quả.

### 2.3 Dataset cho retrieval benchmark

BM25 benchmark dùng một synthetic technical reference document được biểu diễn thành 30,000 chunks. Các phép đo sử dụng 1, 5 và 15 queries, mỗi trường hợp có 3 lần chạy; kết quả được so sánh cả về thời gian lẫn tính nhất quán ranking/score.

Đây là benchmark tối ưu BM25 index, không phải kết quả end-to-end của NFR-02 hoặc NFR-03.

- [BM25 benchmark JSON](../eval/reports/bm25_benchmark.json)
- [Database loading benchmark JSON](../eval/reports/database_loading_benchmark.json)

## 3. Method

### 3.1 Evaluation strategy

| Requirement | Method | Environment / evidence |
|---|---|---|
| NFR-01 | Lấy ngẫu nhiên ít nhất 50 citations; người kiểm tra đối chiếu từng claim với đúng chunk/document/page; tính tỷ lệ citations thực sự hỗ trợ claim | Manual citation audit; ERA-67 chưa hoàn tất |
| NFR-02 | Chạy 30 câu hỏi qua Research API; lưu report và citations; chấm key-point coverage bằng LLM-as-judge; kiểm tra thủ công 10 mẫu | Dataset v1 + ERA-66 harness + ERA-66B judge; chưa có kết quả live chính thức |
| NFR-03 — ingestion | Gọi trực tiếp production `process_document()`; đo parse, chunk, embedding, rate-limit wait, retry wait và persist | PostgreSQL thật; Local E5 hoặc Gemini; fixture PDF 100 trang |
| NFR-03 — API/research | Locust load test cho synchronous API và research jobs; đo p95, tách queue wait khỏi processing time | ERA-72 chưa có kết quả load-test tại snapshot này |
| NFR-04 | Integration tests cho transient/permanent errors, retry budget, worker termination, reconciler recovery và duplicate upload | PostgreSQL 16/pgvector và Redis thật; xem PR #94 và Test Plan |
| NFR-05–08 | Unit, integration, Docker smoke, frontend CI, Playwright E2E và kiểm tra cấu hình triển khai | GitHub Actions và các PR liên quan |

### 3.2 Ingestion benchmark environment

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

Chi tiết tái lập fixture và lệnh chạy:
[Ingestion benchmark README](../eval/benchmarks/ingestion/README.md).

### 3.3 Evaluation harness status

ERA-66A1 đã cung cấp schemas, checkpoint storage và Research API client. Phần runner/resume được tiếp tục trong [PR #164 — ERA-66A2](https://github.com/mliotlab/task_grp_intern261/pull/164).

Theo README của harness trên branch ERA-66A2:
- Mock mode chạy offline để kiểm tra orchestration, không được dùng để công bố answer quality.
- Live mode submit/poll Research API và lưu checkpoint.
- Judge, coverage scoring và xuất citation audit thuộc ERA-66B.

Tại snapshot này, PR #164 còn mở và ERA-66B chưa có kết quả được công bố. Trên `main`, `eval/run_eval.py` chưa phải một pipeline chấm chất lượng hoàn chỉnh. Do đó không ghi nhận điểm NFR-01/02.

## 4. Results

### 4.1 NFR-01 đến NFR-04

| Metric | Threshold | Baseline | Current result | Pass? |
|---|---|---|---|---|
| NFR-01 — Citation accuracy | ≥90% / ≥50 random citations | Chưa có manual audit baseline | Chưa có audit sheet hoặc kết quả kiểm tra đủ 50 citations. Có unit tests kiểm tra citation mapping/format nhưng không thay thế manual audit | Not measured |
| NFR-02 — Report quality | ≥70% key-point coverage / 30 questions; 10 manual samples | Dataset v0 có 15 câu; chưa có score baseline hợp lệ được công bố | Dataset v1 30 câu đang ở PR #155; harness runner ở PR #164; Judge/coverage scoring ERA-66B chưa có. Không có score live hợp lệ | Not measured |
| NFR-03 — Ingestion, Local E5 | 100-page PDF ≤120 s | Chưa có baseline provider comparison đã chuẩn hóa | JSON result `20261204T034644Z-local.json`: `total_seconds = 23.447 s`; `status = ready` | PASS — ingestion sub-metric |
| NFR-03 — Ingestion, Gemini | 100-page PDF ≤120 s | Chưa có baseline provider comparison đã chuẩn hóa | JSON result `20261203T182445Z-gemini.json`: `total_seconds = 304.345 s`; `rate_limit_wait_seconds = 280.390 s` | FAIL — ingestion sub-metric |
| NFR-03 — Synchronous API | p95 ≤300 ms | Chưa đo | Chưa có kết quả Locust/load test | Not measured |
| NFR-03 — Research job | p95 ≤180 s | Chưa đo | Chưa có phân phối latency end-to-end của research jobs | Not measured |
| NFR-04 — Retry budget | Tối đa 2 retries | Chưa có baseline | Integration tests kiểm tra transient retry, permanent error, hết attempt budget và trạng thái terminal | Test evidence available |
| NFR-04 — Worker recovery | Không mất job khi worker restart | Chưa có baseline | Real RQ worker process được kill giữa ingestion/research; reconciler recovery được kiểm tra với PostgreSQL/Redis thật | Test evidence available |
| NFR-04 — Idempotency | Upload cùng file không tạo document trùng | Chưa có baseline | Integration tests kiểm tra upload trùng và document identity | Test evidence available |

**NFR-03 overall chưa thể kết luận PASS.** Chỉ ingestion với Local E5 đạt ngưỡng. Gemini không đạt; API p95 và research-job p95 còn thiếu.

#### Ingestion timing details

| Timing | Local E5 | Gemini |
|---|---:|---:|
| `parse_seconds` | 0.503 s | 0.378 s |
| `chunk_seconds` | 0.005 s | 0.004 s |
| `embed_seconds` | 22.369 s | 303.662 s |
| `rate_limit_wait_seconds` | 0.000 s | 280.390 s |
| `retry_wait_seconds` | 0.000 s | 0.000 s |
| `persist_seconds` | 0.555 s | 0.282 s |
| `total_seconds` | **23.447 s** | **304.345 s** |
| Document status | `ready` | `ready` |
| NFR-03 ≤120 s | PASS | FAIL |

Gemini hoàn tất ingestion và document chuyển sang `ready`, nhưng vượt ngưỡng khoảng 184.3 giây. Rate-limit waiting chiếm xấp xỉ 92.1% pipeline time. Với 366 chunks và application-side limit 80 texts/phút, quota wait là nút cổ chai chính trong lần đo này.

**Lưu ý cần reconcile số liệu:** JSON Local đang commit ghi `total_seconds = 23.447`; benchmark README có bảng số liệu Local khoảng 23.9 giây (với `total_seconds` hiển thị 23.881 giây ở bản nội dung đã kiểm tra). Cả hai đều thấp hơn 120 giây nên quyết định PASS không đổi, nhưng cần đồng bộ README và JSON theo cùng run artifact trước khi phát hành báo cáo cuối cùng. Báo cáo này lấy JSON machine-readable làm nguồn số liệu cụ thể và vẫn ghi nhận sai khác để không che giấu.

### 4.2 Evidence NFR-05 đến NFR-08

| NFR | Required behavior | Existing evidence | Gap / status |
|---|---|---|---|
| NFR-05 — Security | Password hashing, expiring JWT, authorization tại protected endpoints, file type/size validation và secret qua environment | PR #93 có authorization matrix: 13 protected routes, 9 loại credential sai, kiểm tra cross-user access trả 404. PR #129 kiểm tra owner đọc citation chunk và user khác nhận cùng 404 như resource không tồn tại. Có `test_security.py`, `test_auth_api.py`, `test_ownership.py`, `test_chunks_api.py` | Có test evidence tốt. Tuy nhiên `docker-compose.yml` trên main vẫn có fallback JWT secret công khai dạng dev-only; không được sử dụng cho môi trường triển khai thực. Cần bỏ fallback hoặc bắt buộc cung cấp secret |
| NFR-06 — Observability | JSON logs có `request_id`/`job_id`, job status, per-step duration và failure visibility | Research worker tích hợp request/job context và reset context sau job; PR #90 ghi nhận logging context và step progress. Test worker kiểm tra `steps` và duration metadata | Chưa đầy đủ: DESIGN R7 ghi ingestion chưa truyền `request_id`; error field còn lưu raw exception text có thể lộ thông tin kỹ thuật. Server-side timing (`started_at`, `finished_at`, `processing_ms`) phụ thuộc ERA-81 |
| NFR-07 — Maintainability | OpenAPI contract check, backend coverage ≥70%, frontend lint/typecheck/build | Backend CI và frontend CI đang có trên GitHub Actions. WSR-S3 ghi nhận backend coverage 94% trong run [#47258424312](https://github.com/mliotlab/task_grp_intern261/actions/runs/47258424312), với 518 tests passed và 1 skipped. Latest backend CI run tại snapshot: [#47321377243](https://github.com/mliotlab/task_grp_intern261/actions/runs/47321377243) thành công | Coverage đo được vượt 70%, nhưng gate `fail_under = 70` chưa được merge vào main; PR [#161](https://github.com/mliotlab/task_grp_intern261/pull/161) vẫn đang review. Vì vậy CI hiện chưa enforce threshold này trên main |
| NFR-08 — Deployment | Compose start frontend, API, workers, PostgreSQL/pgvector và Redis | PR #111 đã bổ sung Docker multi-stage images, E5 dependencies cho worker và backend smoke test. Smoke test chạy Auth → upload PDF → E5/pgvector → research → citations. Backend Docker CI có run thành công | Backend smoke có evidence. Full browser E2E golden path ở [PR #131](https://github.com/mliotlab/task_grp_intern261/pull/131) vẫn chờ merge/review; chưa coi PR E2E là bằng chứng đã merge trên main. Worker healthcheck cũng còn khả năng báo healthy dựa trên Redis worker registry cũ sau khi process chết |

### 4.3 Supporting benchmark evidence

BM25 index reuse benchmark:

| Query count | Baseline median | Optimized median | Speedup | Ranking/score |
|---:|---:|---:|---:|---|
| 1 | 10,761.591 ms | 10,256.788 ms | 1.049× | Identical |
| 5 | 66,371.282 ms | 17,511.123 ms | 3.790× | Identical |
| 15 | 124,896.570 ms | 24,371.184 ms | 5.125× | Identical |

Với 15 queries, BM25 time giảm 80.49%. Đây là benchmark trên synthetic corpus với 30,000 chunks, không phải end-to-end research-job p95.

Database authorized chunk loading benchmark:
- 30,000 chunks.
- 1 warm-up run, 5 measured runs.
- Median loading time: 2,503.418 ms.
- Min/max: 1,530.153 / 4,639.413 ms.

Các benchmark trên là evidence cho tối ưu từng thành phần, không thay thế kết quả Locust hoặc NFR-02.

### 4.4 Links to evaluation, benchmark and CI artifacts

| Evidence | Link | Interpretation |
|---|---|---|
| Dataset v0 | [questions.jsonl](../eval/datasets/v0/questions.jsonl) | 15 câu trên main |
| Dataset v1 | [PR #155](https://github.com/mliotlab/task_grp_intern261/pull/155) | 30 câu và Corpus v1; PR chưa merge tại snapshot |
| Evaluation harness foundation | [PR #163](https://github.com/mliotlab/task_grp_intern261/pull/163) | Schemas, storage, API client |
| Evaluation runner/resume | [PR #164](https://github.com/mliotlab/task_grp_intern261/pull/164) | Runner và integration tests; Judge/coverage thuộc ERA-66B |
| Citation correctness tests | [PR #99](https://github.com/mliotlab/task_grp_intern261/pull/99) | Unit/integration tests, không thay thế 50-citation manual audit |
| Ingestion benchmark method | [README](../eval/benchmarks/ingestion/README.md) | Method, environment, fixture generation |
| Local E5 result | [JSON](../eval/benchmarks/ingestion/results/20261204T034644Z-local.json) | One observed run |
| Gemini result | [JSON](../eval/benchmarks/ingestion/results/20261203T182445Z-gemini.json) | One observed run; fails 120-second target |
| BM25 result | [JSON](../eval/reports/bm25_benchmark.json) | Index reuse benchmark |
| Database loading result | [JSON](../eval/reports/database_loading_benchmark.json) | Authorized chunk loading benchmark |
| Backend CI | [Latest successful run](https://github.com/mliotlab/task_grp_intern261/actions/runs/47321377243) | Latest main backend CI at report snapshot |
| Backend coverage evidence | [Run #47258424312](https://github.com/mliotlab/task_grp_intern261/actions/runs/47258424312) | 518 passed, 1 skipped, 94% coverage as recorded in WSR-S3 |
| Backend workflow | [era-backend-ci.yml](https://github.com/mliotlab/task_grp_intern261/actions/workflows/era-backend-ci.yml) | Backend CI history |
| Frontend workflow | [era-frontend-ci.yml](https://github.com/mliotlab/task_grp_intern261/actions/workflows/era-frontend-ci.yml) | Frontend lint/typecheck/build |
| E2E workflow | [era-e2e.yml](https://github.com/mliotlab/task_grp_intern261/actions/workflows/era-e2e.yml) | Playwright workflow |
| Playwright golden path PR | [PR #131](https://github.com/mliotlab/task_grp_intern261/pull/131) | E2E changes still pending merge |
| Test Plan | [PR #162](https://github.com/mliotlab/task_grp_intern261/pull/162) | 28 test cases and traceability; pending merge at snapshot |
| Sprint 3 status | [PR #166](https://github.com/mliotlab/task_grp_intern261/pull/166) | Status snapshot and current open gaps |

Không có live evaluation report hoặc citation audit output được commit trong `eval/results/` tại snapshot này. Không tự suy luận link tới một kết quả chưa tồn tại.

## 5. Error analysis

**Scope note:** Tại thời điểm lập báo cáo, NFR-01/02 chưa có bộ report output được judge và chưa có citation audit đủ 50 mẫu. Vì vậy các ví dụ dưới đây là lỗi thực tế được tái hiện trong implementation, integration tests, review hoặc benchmark; chúng không được trình bày như lỗi câu trả lời LLM đã được đo bằng LLM-as-judge.

| # | Input / scenario | Expected | Actual observed | Root-cause category | Status / evidence |
|---:|---|---|---|---|---|
| 1 | Ingest cùng PDF NIST 100 trang bằng Gemini với limiter 80 texts/min | Hoàn thành trong ≤120 s | `total_seconds = 304.345 s`; riêng rate-limit wait `280.390 s` | Provider quota / throughput bottleneck | Chưa đạt với cấu hình hiện tại. [Benchmark JSON](../eval/benchmarks/ingestion/results/20261203T182445Z-gemini.json) |
| 2 | Một transient ingestion error xảy ra trong khi RQ vẫn còn retry budget | Document quay về `queued`, worker re-raise để RQ retry; chỉ `failed` khi hết lượt hoặc lỗi permanent | Worker cũ ghi `failed` ngay từ lần lỗi đầu; 10 test retry fail khi chạy trên worker cũ | Retry lifecycle / status transition | Đã sửa trong [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 3 | Hai reconciler chạy đồng thời trên cùng một stale queued job | Chỉ một reconciler được enqueue job | Reviewer tái hiện cùng một job ID được enqueue hai lần | Concurrency / DB lease window | Đã sửa bằng cách cập nhật `updated_at` trong transaction còn giữ row lock; có regression test chồng lấn hai reconciler. [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 4 | 100 queued/running records còn hợp lệ và một orphan record đứng sau batch | Reconciler phải tiếp tục quét và phục hồi orphan | Sau ba vòng reconcile, job thứ 101 vẫn chưa được phục hồi | Batch pagination / starvation | Đã sửa bằng cursor pagination `(updated_at, id)`; có test tạo 100 live jobs và một orphan. [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 5 | Cài môi trường với RQ 1.16.2, vẫn thỏa dependency range cũ `rq>=1.16` | Worker import và khởi động được | API như `JobStatus.CREATED` không tồn tại trong RQ 1.16.2, có thể gây lỗi ngay khi worker import | Dependency compatibility | Đã sửa constraint thành `rq>=3.0,<4`, kiểm thử với RQ 3.0. [PR #94](https://github.com/mliotlab/task_grp_intern261/pull/94) |
| 6 | Người dùng nhấn citation để mở source passage qua `GET /v1/chunks/{chunk_id}` | API trả HTTP 200 cùng chunk text và metadata nếu caller là owner | Endpoint trước đó trả HTTP 501; UI hiển thị “Source preview isn't available yet.” | Incomplete API implementation / integration gap | Đã implement endpoint và owner filter trong [PR #129](https://github.com/mliotlab/task_grp_intern261/pull/129) |
| 7 | Build Docker worker với `EMBEDDING_PROVIDER=local` | Worker phải có `sentence-transformers` để load Local E5 | Worker image cũ chỉ cài ingest/LLM dependencies nên Local E5 không chạy được trong Docker | Docker dependency packaging | Đã thêm worker image target cài PyTorch và `sentence-transformers`; smoke test E5 trong [PR #111](https://github.com/mliotlab/task_grp_intern261/pull/111) |
| 8 | SIGKILL research worker rồi kiểm tra Compose healthcheck ngay sau đó | Worker đã chết phải chuyển unhealthy | Reviewer tái hiện healthcheck vẫn trả healthy do Redis còn worker registry cũ khoảng 470 giây | Stale service discovery / healthcheck | Gap còn cần kiểm tra trên main; current healthcheck chỉ kiểm tra có worker nào đang đăng ký queue. [PR #111 review](https://github.com/mliotlab/task_grp_intern261/pull/111) |
| 9 | Ingestion thất bại do file không có text extractable | API/UI chỉ nhận thông báo lỗi đã phân loại và an toàn; log có request/job correlation | DESIGN ghi nhận `Document.error` còn có thể lưu raw exception như `ValueError: No extractable text found in the document.`; ingestion chưa truyền `request_id` | Error sanitization / observability | Gap còn mở theo DESIGN R7; cần xử lý trong Sprint 4 |

Các lỗi #2–#7 đã có hướng sửa và regression evidence. #1 vẫn là NFR-03 failure của Gemini. #8–#9 cần được theo dõi như gap còn mở, không coi là đã khắc phục.

## 6. Changes tried

| Change | Before | After | Kept? |
|---|---|---|---|
| Local E5 provider cho ingestion | Gemini là phương án embedding cần so sánh; ingestion với limiter 80 texts/min vượt 120 s | Local E5 đạt khoảng 23.45 s trong JSON run; Gemini khoảng 304.35 s | Yes — Local E5 là default theo ADR-0004; Gemini giữ làm provider so sánh |
| BM25 index reuse | Với 15 queries/30,000 chunks, median 124,896.570 ms; index được build 15 lần | Median 24,371.184 ms; index build một lần; ranking và score giống baseline | Yes — tối ưu đã được merge và benchmark lưu trong JSON |
| Reconciler lease + cursor pagination | Có thể enqueue trùng và bỏ sót orphan sau batch 100 | Dùng `updated_at` như lease và cursor `(updated_at, id)` để quét các batch tiếp theo | Yes — có regression tests trên PostgreSQL/Redis thật |
| Retry status handling | Transient error có thể bị đánh dấu `failed` trước khi hết RQ retry budget | Chỉ ghi failed khi hết attempts hoặc lỗi permanent | Yes — covered by retry integration tests |
| Worker Docker dependencies | Local embedding dependency thiếu trong worker image | Worker image cài PyTorch CPU và `sentence-transformers`; Docker smoke chạy được E5 | Yes — backend smoke evidence |
| Citation source endpoint | `GET /v1/chunks/{chunk_id}` là stub 501 | API join chunks/documents, filter owner và trả source metadata/text | Yes — merged API + integration tests |

BM25 và database-loading benchmark là microbenchmarks, không dùng để tuyên bố toàn bộ NFR-03 đạt.

## 7. Limitations and next steps

### 7.1 Current limitations

1. **Quality evaluation chưa hoàn thành:** NFR-01 chưa có audit ≥50 citations; NFR-02 chưa có 30 live outputs, LLM-as-judge score và 10 manual ratings.
2. **Dataset/corpus v1 chưa nằm trên main tại snapshot:** PR #155 còn review; khả năng tái lập 30-question run phụ thuộc merge dataset và việc nhóm có đủ 27 PDF đúng filename.
3. **Performance coverage còn thiếu:** mới đo ingestion; chưa có Locust synchronous API p95 và research-job p95.
4. **NFR-03 benchmark chỉ có một run/provider:** chưa có repeated trials để đánh giá biến động; cần reconcile chênh lệch giữa README và JSON Local.
5. **Reliability/security/observability có gap:** worker healthcheck có thể dùng stale Redis registry; Docker Compose còn public development JWT fallback; ingestion error sanitization và `request_id` chưa hoàn chỉnh.
6. **CI chưa enforce coverage threshold trên main:** coverage đã đo vượt 70%, nhưng `fail_under = 70` còn phụ thuộc PR #161.
7. **E2E chưa hoàn tất merge:** backend Docker smoke đã có; browser golden path PR #131 vẫn chờ review/merge.

### 7.2 Proposed Sprint 4 improvements

Các đề xuất dưới đây cần được xác nhận khi Sprint 4 Planning; không mặc định là scope đã được mentor duyệt.

| Area | Proposed improvement | Completion evidence |
|---|---|---|
| NFR-01 | Hoàn tất ERA-67: lấy ngẫu nhiên ít nhất 50 citations, ghi sample IDs, claim, source chunk/page, auditor decision và lý do; kiểm tra lại tỷ lệ ≥90% | Audit CSV/sheet, reviewer, raw counts và link report |
| NFR-02 | Merge Dataset v1/Corpus v1, chạy đủ 30 câu bằng live harness; version hóa model, prompt và judge rubric; kiểm tra thủ công 10 mẫu | 30 result records, dataset hash, judge version, coverage summary và 10 manual ratings |
| NFR-02 — NO_EVIDENCE | Tạo một evaluation slice riêng cho câu hỏi ngoài phạm vi corpus sau khi thống nhất expected behavior và tiêu chí từ chối | Bộ test riêng, không trộn vào coverage score của 30 câu answerable |
| NFR-03 | Hoàn thành ERA-72: Locust load test, báo cáo p50/p95/error rate/concurrency; đo research job p95 và queue wait riêng | Raw Locust output, environment, commit SHA và summary |
| NFR-03 | Lặp benchmark ingestion trên cùng fixture ít nhất vài lần/provider; tiếp tục giữ Local E5 default cho tới khi Gemini quota/performance được xác minh | Result JSON cho từng run và thống kê median/range |
| NFR-04 | Hoàn thành ERA-68 reliability verification: worker kill/restart, Redis/DB transient failure, retry budget, duplicate upload và concurrent reconciler | Test matrix, run URL và kết quả từng scenario |
| NFR-05 | Bỏ public JWT fallback trong Compose; bắt buộc cấu hình secret không mặc định cho môi trường triển khai | Compose validation + negative test khi thiếu secret |
| NFR-06 | Sanitize ingestion errors, truyền `request_id` xuyên API → RQ → worker; hoàn tất timestamp/processing metrics | Integration test + log sample có correlation IDs |
| NFR-07 | Merge coverage gate 70%, giữ OpenAPI drift, ruff, frontend lint/typecheck/build trong required CI | CI xanh trên main; coverage gate thật sự fail dưới 70% |
| NFR-08 | Merge browser E2E golden path; sửa healthcheck để kiểm tra worker process/container hiện tại thay vì chỉ kiểm tra Redis registry chung | Fresh Compose + Playwright run link, worker-kill healthcheck test |

**Release interpretation:** không công bố NFR-01/02 đạt chỉ vì có dataset và test code. Không công bố toàn bộ NFR-03 đạt chỉ vì Local E5 xử lý được một PDF 100 trang. Chỉ cập nhật trạng thái PASS khi đủ kết quả theo đúng mẫu, ngưỡng và phạm vi của Requirement Specification.
