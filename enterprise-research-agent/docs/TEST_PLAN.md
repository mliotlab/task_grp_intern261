# Test Plan — Enterprise Research Agent

Version: 1.0 · 03/12/2026 · Owner: R4 (Gia Huy).
Baseline: `main` at `7c5062d`; feature branches below are pending review/merge.
Sources: [PRD](PRD.md), [DESIGN](DESIGN.md), [OpenAPI](api/openapi.yaml).

## 1. Scope

Sprint 3 covers FR-01–FR-07 (Must), FR-08–FR-10 (Should), three test levels and NFR measurements.
FR-11/FR-12 are Could and are not release gates unless the mentor changes the scope.
DOCX/Markdown ingestion, planning/extraction and backend job control are verified with their
owners' implementation; a successful PDF/mock run does not certify those features.
Real-provider evaluation and performance measurements are separate from deterministic mock CI.

## 2. Strategy and responsibilities

| Level | Tool / environment | Responsibility |
|---|---|---|
| Unit | pytest; Vitest + Testing Library/MSW | API/worker owners and R4; fast logic and negative cases |
| Integration | pytest + real PostgreSQL/pgvector and Redis | R1–R3; ownership, transactions, queues, workers |
| Browser E2E | Playwright Chromium + isolated Docker stack | R4; sign-in, upload/ingestion, research/source, user isolation |
| Export | Vitest; Chromium print-to-PDF; manual Save as PDF | R4; Vietnamese text, references, report-only layout |
| Performance | Locust + recorded hardware/config | R2/R4; ERA-62/72, separate from CI timing |
| Evaluation | Dataset, judge and manual audits | R2/R3; ERA-65/66/67/74 |

R4 records evidence and gaps; each owner fixes failures in their area. Mentor approves any
scope reduction. Should requirements are not silently removed because the deadline is close.

## 3. Environment and data

- Node 22, Python 3.11; install JavaScript dependencies with `npm ci` and the committed lockfiles.
- Integration: PostgreSQL 16 + pgvector, Redis 7, migrations at head; synthetic users A and B.
- Browser CI: `LLM_PROVIDER=mock`, `EMBEDDING_PROVIDER=local`, real E5 CPU workers, no MSW.
- E2E Compose project/ports are isolated; frontend API URL and API CORS use the same browser origin.
- Generate a one-page text PDF for E2E. Use synthetic accounts/collections and unique IDs each run.
- Negative fixtures: unsupported/oversized/corrupt/encrypted files, invalid JWT, unknown/foreign IDs.
- Use a representative 100-page PDF for ingestion timing and the reviewed 30-question evaluation set.
- Never commit tokens, `.env`, user documents, generated reports, traces or screenshots.
- Mock frontend mode is only a local interaction check; it is rejected in CI.

## 4. Test cases

Paths below are relative to `enterprise-research-agent/`. Existing test files are evidence of
automation, not a claim that the current commit passed. Capture run/commit links in section 6.

| TC | Requirement | Steps / expected result | Automation / evidence |
|---|---|---|---|
| TC-01 | FR-01, NFR-05 | Register → sign out → sign in; valid credentials work, wrong credentials stay signed out | `frontend/src/App.test.tsx`; `backend/tests/integration/test_auth_api.py`; browser E2E |
| TC-02 | FR-01, FR-07 | Open a protected deep link without a token; redirect to sign-in, no private content | `frontend/src/App.test.tsx`; `e2e/tests/smoke.spec.ts` |
| TC-03 | FR-02 | Create collection → upload PDF → Ready; record document ID | `backend/tests/integration/test_collections_documents_api.py`; browser golden path |
| TC-04 | FR-02, NFR-05 | Unsupported/oversized/corrupt/encrypted file rejected with 415/413; no stored document | `backend/tests/unit/test_upload_helper.py`; `frontend/src/pages/CollectionsPage.test.tsx` |
| TC-05 | FR-02 | Upload DOCX and Markdown; parse, index and reach Ready | ERA-59/60; integration evidence pending implementation/merge |
| TC-06 | FR-03, FR-04 | Submit question with ready documents; queued/running → terminal state; report only after success | `backend/tests/integration/test_research_api.py`; `frontend/src/pages/ResearchPage.test.tsx`; browser golden path |
| TC-07 | FR-04 | Polling error recovers; missing/foreign job shows not found and stops polling | `frontend/src/pages/ResearchPage.test.tsx` |
| TC-08 | FR-05 | Research generates Summary/Findings/Conclusion and valid citation metadata | `backend/tests/integration/test_research_pipeline.py`; `backend/tests/unit/test_citations.py`; browser golden path |
| TC-09 | FR-05 | Structured plan/extraction obey contracts; invalid model output fails safely | ERA-63/64; `backend/tests/unit/test_planning_adapter.py`; pipeline tests |
| TC-10 | FR-06 | Click citation; require HTTP 200; response chunk ID, filename, text/page match the panel; close panel | ERA-52/71 `e2e/tests/smoke.spec.ts`; no 501 allowance or skip |
| TC-11 | FR-06 | Deleted/missing source gives 404; show unavailable source, keep metadata, no crash | ERA-52 `frontend/src/pages/ResearchPage.test.tsx`; `backend/tests/integration/test_chunks_api.py` |
| TC-12 | FR-07, NFR-05 | Sign in as B; A's collection/report unavailable; A's job/document/chunk APIs return indistinguishable 404 | ERA-71 browser golden path; `backend/tests/integration/test_ownership.py`, `test_chunks_api.py` |
| TC-13 | FR-08 | List own history newest first, page beyond 20 jobs and open an old report | ERA-69 `frontend/src/pages/HistoryPage.test.tsx`; `backend/tests/integration/test_research_history_api.py` |
| TC-14 | FR-08 | Search literal question text including `%`/`&`; new search resets offset; empty/error states allow recovery | ERA-69 history tests; backend history integration tests |
| TC-15 | FR-09 | Export completed report to `.md`; preserve Vietnamese text, report and source labels | ERA-70 `frontend/src/components/ReportExport.test.tsx`; downloaded-file inspection |
| TC-16 | FR-09 | Export PDF → Save as PDF; readable report/question/references, no app controls; inspect multi-page output | ERA-70 print stylesheet, Chromium PDF inspection and manual browser confirmation |
| TC-17 | FR-10 | Confirm cancel on queued/running job; one POST, update to cancelled; worker does not overwrite cancellation | ERA-69 `frontend/src/components/JobActions.test.tsx`; backend ERA-58 tests |
| TC-18 | FR-10 | Retry failed job; 202 then active polling; no retry control on succeeded/cancelled jobs | ERA-69 job-action tests; backend ERA-58 tests |
| TC-19 | FR-10 | Concurrent state change returns 409; refresh latest job, never silently repeat POST | ERA-69 job-action tests; backend ERA-58 tests |
| TC-20 | NFR-04 | Transient failure retries at most twice; permanent error fails; worker restart/reconciliation loses no job | `backend/tests/integration/test_ingestion_retry.py`, `test_reconciler.py`, `test_research_worker.py` |
| TC-21 | NFR-04 | Upload the same bytes twice to a collection; same document ID and no duplicate ingestion | `backend/tests/integration/test_collections_documents_api.py`; CollectionsPage tests |
| TC-22 | NFR-05 | Invalid/expired JWT rejected; passwords hashed; report HTML/scripts cannot execute | `backend/tests/unit/test_security.py`; `frontend/src/pages/ResearchPage.test.tsx` |
| TC-23 | NFR-06 | Follow request/job IDs across API, queue and worker logs; inspect status, step timing and failure metrics | Backend API/worker tests plus recorded Docker logs; manual metrics check |
| TC-24 | NFR-07 | Lint/typecheck/build pass; OpenAPI regeneration has no diff; backend coverage ≥70% | ERA frontend/backend CI; separate ERA-71 coverage-gate PR (DESIGN R6) |
| TC-25 | NFR-08 | Fresh Compose stack becomes healthy; build images; E5 ingestion + mock-LLM research succeed | `.github/workflows/era-backend-ci.yml`, `era-e2e.yml`; `backend/scripts/smoke_stack.py` |
| TC-26 | NFR-01 | Audit ≥50 randomly sampled citations; ≥90% support associated claims | ERA-67/74 audit sheet, sample IDs, raw counts and reviewer |
| TC-27 | NFR-02 | Evaluate 30 questions; ≥70% key-point coverage; manually inspect 10 samples | ERA-65/66/74 dataset/results, judge config and manual ratings |
| TC-28 | NFR-03 | Measure synchronous API p95 ≤300 ms, research-job p95 ≤180 s, 100-page PDF ingestion ≤120 s | ERA-62/72 load report; record sample sizes, failures, concurrency and hardware |

## 5. Traceability and exit criteria

| Requirement | Cases | Acceptance evidence / owner |
|---|---|---|
| FR-01 | TC-01, TC-02 | Auth unit/integration + browser; R1/R4 |
| FR-02 | TC-03–TC-05, TC-21 | PDF/DOCX/MD ingest and negative files; R1/R2/R4 |
| FR-03 | TC-06 | Create/poll research; R1/R3/R4 |
| FR-04 | TC-06, TC-07 | Status/progress/failure recovery; R3/R4 |
| FR-05 | TC-08, TC-09 | Report/citations plus full pipeline; R2/R3 |
| FR-06 | TC-03, TC-06, TC-10, TC-11 | Browser source text and missing-source handling; R1/R4 |
| FR-07 | TC-02, TC-12, TC-22 | A/B isolation and invalid JWT; R1/R4 |
| FR-08 | TC-13, TC-14 | History/search pagination; R1/R4 |
| FR-09 | TC-15, TC-16 | Markdown/PDF exports; R4 |
| FR-10 | TC-17–TC-19 | Cancel/retry state transitions; R1/R3/R4 |
| NFR-01 | TC-26 | Citation audit; R2/R3 |
| NFR-02 | TC-27 | Evaluation + manual sample; R2/R3 |
| NFR-03 | TC-28 | Load/ingest reports; R2/R4 |
| NFR-04 | TC-20, TC-21 | Retry/restart/idempotency; R1/R2/R3 |
| NFR-05 | TC-01, TC-04, TC-12, TC-22 | Security negative tests; R1/R4 |
| NFR-06 | TC-23 | Correlated logs and metrics; R1/R2/R3 |
| NFR-07 | TC-24 | CI and coverage artifact; R4 |
| NFR-08 | TC-25 | Docker smoke + browser CI; R4 |

Sprint 3 exits only with all Must and committed Should acceptance criteria met, required CI
checks green on the reviewed commit, coverage ≥70%, no open critical defects, and measured
NFR results meeting the above targets. A skipped/fixme test is not a pass. Any deferral needs
mentor agreement and must be recorded in the WSR. Mock LLM cannot establish NFR-01/02 quality.

## 6. Latest runs, evidence and open gaps

| Commit / scope | Evidence | Interpretation |
|---|---|---|
| ERA-52 `9afc1bc` | [Docker browser CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/46818765067), artifact `era-e2e-report` | Earlier baseline was green but still allowed missing source API; not full FR-06 evidence |
| ERA-52 `328306d` | [Docker browser CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145972), [backend CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145725), [frontend CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145803) all green | Real Docker/E5 + mock LLM; source preview requires 200 with no fixme; #131 is not merged yet |
| Local feature batches, 03/12/2026 | ERA-69: 57/57; controls: 57/57; ERA-70: 60/60; ERA-71: 53/53 Vitest tests; lint/typecheck/build pass | Local Windows/Node 22; each feature PR still needs commit-level CI evidence |
| Combined local frontend | 71/71 Vitest tests; browser flows verified with MSW; multi-page PDF rendered/inspected | Mock results do not certify real workers, PostgreSQL, CORS or NFR-01/02 |
| Coverage gate | Actual config rejects a 60% fixture (exit 2), accepts 100% (exit 0) | Threshold behavior verified; backend unit/integration coverage still needs CI |

For every new run record: commit SHA, UTC/date, environment/provider/model, command, pass/fail/
skip/flaky counts, coverage, run URL and artifact/report link. Replace pending results only
after execution. CI keeps browser artifacts for 7 days; retain required review evidence before expiry.

Open gaps at baseline:

- FR-10 integration waits for [ERA-58 / #154](https://github.com/mliotlab/task_grp_intern261/pull/154); main cancel/retry still return 501.
- ERA-52 awaits merge of #131 after review. ERA-69/70/71 changes need their own small PRs and real CI; the green ERA-52 run does not include those new features.
- Real DOCX/MD ingestion, extraction, evaluation, metrics and load evidence remain with their
  owners; this plan does not mark those tasks done. ERA-72 is due 04/12, outside the 03/12 batch.
- PDF export uses the browser's Save as PDF; verify the browser dialog and a multi-page Vietnamese report manually before acceptance.
