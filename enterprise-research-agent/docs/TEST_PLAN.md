# Test Plan — Enterprise Research Agent

Version: 1.4 · 13/12/2026 · Owner: R4 (Gia Huy).
Baseline: `main` at `19ed09a` (13/12/2026), including #215/#216/#226/#227/#231. New local fixes still require their own CI.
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

### Three main Playwright flows (Sprint 3)

| Flow | Cases | Browser spec / status |
|---|---|---|
| Register/login, protected navigation | TC-01, TC-02 | `e2e/tests/smoke.spec.ts`, helpers auth step in #131 (merged) |
| Create collection, validate/upload PDF, await Ready | TC-03, TC-04 | `e2e/tests/helpers.ts`, golden path in #131 (merged) |
| Research → report → source; sign in as B and deny A's data | TC-06, TC-08, TC-10, TC-12 | #131 and #213 are merged; main Docker run 48249165377 passes the combined golden path including A/B isolation |

#161 enforces coverage; #213 completes the merged A/B browser scenario. Neither proves real-model quality or p95.
Automation labels indicate tool support; a planned branch/path is not a merged passing test.

## 3. Environment and data

- Node 22, Python 3.11; install JavaScript dependencies with `npm ci` and the committed lockfiles.
- Integration: PostgreSQL 16 + pgvector, Redis 7, migrations at head; synthetic users A and B.
- Browser CI: `LLM_PROVIDER=mock`, `EMBEDDING_PROVIDER=local`, real E5 CPU workers, no MSW.
- E2E Compose project/ports are isolated; frontend API URL and API CORS use the same browser origin.
- Generate a one-page text PDF for E2E. Use synthetic accounts/collections and unique IDs each run.
- Negative fixtures: unsupported/oversized/corrupt/encrypted files, invalid JWT, unknown/foreign IDs.
- Use a representative 100-page PDF for ingestion timing and the reviewed 30-question evaluation set.
- Never commit tokens, `.env` or user documents. Store raw generated test artifacts outside source; attach sanitized logs/screenshots to PR/CI evidence.
- Mock frontend mode is only a local interaction check; it is rejected in CI.

## 4. Test cases

Paths below are relative to `enterprise-research-agent/`. Existing test files are evidence of
automation, not a claim that the current commit passed. Capture run/commit links in section 6.

| TC | Requirement | Steps / expected result | Automation / evidence | Automated? |
|---|---|---|---|---|
| TC-01 | FR-01, NFR-05 | Register → sign out → sign in; valid credentials work, wrong credentials stay signed out | `frontend/src/App.test.tsx`; `backend/tests/integration/test_auth_api.py`; browser E2E | Yes |
| TC-02 | FR-01, FR-07 | Open a protected deep link without a token; redirect to sign-in, no private content | `frontend/src/App.test.tsx`; `e2e/tests/smoke.spec.ts` | Yes |
| TC-03 | FR-02 | Create collection → upload PDF → Ready; record document ID | `backend/tests/integration/test_collections_documents_api.py`; browser golden path | Yes |
| TC-04 | FR-02, NFR-05 | Unsupported/oversized/corrupt/encrypted file rejected with 415/413; no stored document | `backend/tests/unit/test_upload_helper.py`; `frontend/src/pages/CollectionsPage.test.tsx` | Yes |
| TC-05 | FR-02 | Upload DOCX and Markdown; parse, index and reach Ready | ERA-59/60 merged; `backend/tests/unit/test_parsers.py` and ingestion integration tests | Yes |
| TC-06 | FR-03, FR-04 | Submit question with ready documents; queued/running → terminal state; report only after success | `backend/tests/integration/test_research_api.py`; `frontend/src/pages/ResearchPage.test.tsx`; browser golden path | Yes |
| TC-07 | FR-04 | Polling error recovers; missing/foreign job shows not found and stops polling | `frontend/src/pages/ResearchPage.test.tsx` | Yes |
| TC-08 | FR-05 | Research generates Summary/Findings/Conclusion and valid citation metadata | `backend/tests/integration/test_research_pipeline.py`; `backend/tests/unit/test_citations.py`; browser golden path | Yes |
| TC-09 | FR-05 | Structured plan/extraction obey contracts; invalid model output fails safely | ERA-63/64 merged; `backend/tests/unit/test_planning_adapter.py`, `test_extraction_adapter.py`; pipeline tests | Yes |
| TC-10 | FR-06 | Click citation; require HTTP 200; response chunk ID, filename, text/page match the panel; close panel | #131 (merged), `e2e/tests/smoke.spec.ts`: one golden path, source requires 200 and matching text/page; no skip/fixme | Yes |
| TC-11 | FR-06 | Deleted/missing source gives 404; show unavailable source, keep metadata, no crash | #131 (merged): `frontend/src/pages/ResearchPage.test.tsx`; `backend/tests/integration/test_chunks_api.py` | Yes |
| TC-12 | FR-07, NFR-05 | Sign in as B; A's collection/report unavailable; A's job/document/chunk APIs return indistinguishable 404 | #213 merged: browser B cannot open A's collection/report or job/document/chunk APIs; backend ownership tests | Yes; Docker run in section 6 |
| TC-13 | FR-08 | List own history newest first, page beyond 20 jobs and open an old report | #159 (merged): `frontend/src/pages/HistoryPage.test.tsx`; `backend/tests/integration/test_research_history_api.py` | Yes |
| TC-14 | FR-08 | Search literal question text including `%`/`_` (and URL-encoded `&`); new search resets offset; empty/error states allow recovery | #159 (merged): History tests; backend integration checks literal `%`/`_`; `&` is URL-encoded | Yes |
| TC-15 | FR-09 | Export completed report to `.md`; preserve Vietnamese text, report and source labels | #160 (merged): `frontend/src/components/ReportExport.test.tsx`; downloaded-file inspection | Yes (unit); inspect downloaded output |
| TC-16 | FR-09 | Export PDF → Save as PDF; readable report/question/references, no app controls; inspect multi-page output | #160 (merged): print stylesheet/export unit tests; multi-page Vietnamese PDF inspection; manual browser Save as PDF remains an acceptance check | Partial + manual PDF |
| TC-17 | FR-10 | Confirm cancel on queued/running job; one POST, update to cancelled; worker does not overwrite cancellation | #208 (merged): `frontend/src/components/JobActions.test.tsx`; backend cancel/retry tests merged in #154 | Yes (backend + UI) |
| TC-18 | FR-10 | Retry failed job; 202 then active polling; no retry control on succeeded/cancelled jobs | #208 (merged): JobActions tests and timing after retry; backend cancel/retry tests merged in #154 | Yes (backend + UI) |
| TC-19 | FR-10 | Concurrent state change returns 409; refresh latest job, never silently repeat POST | #208 (merged): JobActions 404/409 refresh/no duplicate POST tests; backend cancel/retry tests merged in #154 | Yes (backend + UI) |
| TC-20 | NFR-04 | Transient failure retries at most twice; permanent error fails; worker restart/reconciliation loses no job | `backend/tests/integration/test_ingestion_retry.py`, `test_reconciler.py`, `test_research_worker.py` | Yes |
| TC-21 | NFR-04 | Upload the same bytes twice to a collection; same document ID and no duplicate ingestion | `backend/tests/integration/test_collections_documents_api.py`; CollectionsPage tests | Yes |
| TC-22 | NFR-05 | Invalid/expired JWT rejected; passwords hashed; report HTML/scripts cannot execute | `backend/tests/unit/test_security.py`; `frontend/src/pages/ResearchPage.test.tsx` | Yes |
| TC-23 | NFR-06 | Follow request/job IDs across API, queue and worker logs; inspect status, step timing and failure metrics | Backend API/worker tests plus recorded Docker logs; manual metrics check | Partial + manual audit |
| TC-24 | NFR-07 | Lint/typecheck/build pass; OpenAPI regeneration has no diff; backend coverage ≥70% | #161 (merged): gate 70%; frontend/backend CI and OpenAPI contract checks. Historical coverage runs are identified separately in section 6 | Yes |
| TC-25 | NFR-08 | Fresh Compose stack becomes healthy; build images; E5 ingestion + mock-LLM research succeed | Merged backend smoke CI, `../.github/workflows/era-backend-ci.yml`, `backend/scripts/smoke_stack.py`; #131 browser stack workflow is also merged | Yes |
| TC-26 | NFR-01 | Audit ≥50 randomly sampled citations; ≥90% support associated claims | ERA-67/74 audit sheet, sample IDs, raw counts and reviewer | Partial + manual audit |
| TC-27 | NFR-02 | Evaluate 30 questions; ≥70% key-point coverage; manually inspect 10 samples | ERA-65/66/74 dataset/results, judge config and manual ratings | Partial + manual audit |
| TC-28 | NFR-03 | Measure synchronous API p95 ≤300 ms, research-job p95 ≤180 s, 100-page PDF ingestion ≤120 s | ERA-62/#193 timing, #209 API and #214 research tools merged. Workflow #215 is merged; manual concurrent/API p95 evidence is still pending | Tools yes; API/job measurements Not run |
| TC-29 | NFR-05 | Exceed auth/write bucket → 429 with Retry-After; foreign/invalid JWT still 401; Redis outage follows documented fail-open policy | #227 merged: `backend/tests/integration/test_rate_limit.py`; `docs/SECURITY_CHECKLIST.md` | Yes; integration evidence scope, not a production DoS audit |

## 5. Traceability and exit criteria

| Requirement | Cases | Acceptance evidence / owner | Jira issues |
|---|---|---|---|
| FR-01 | TC-01, TC-02 | Auth unit/integration + browser; R1/R4 | [ERA-32](https://hoangnhanbkag.atlassian.net/browse/ERA-32), [ERA-49](https://hoangnhanbkag.atlassian.net/browse/ERA-49) |
| FR-02 | TC-03–TC-05, TC-21 | PDF/DOCX/MD ingest and negative files; R1/R2/R4 | [ERA-33](https://hoangnhanbkag.atlassian.net/browse/ERA-33), [ERA-50](https://hoangnhanbkag.atlassian.net/browse/ERA-50), [ERA-59](https://hoangnhanbkag.atlassian.net/browse/ERA-59), [ERA-60](https://hoangnhanbkag.atlassian.net/browse/ERA-60) |
| FR-03 | TC-06 | Create/poll research; R1/R3/R4 | [ERA-34](https://hoangnhanbkag.atlassian.net/browse/ERA-34), [ERA-51](https://hoangnhanbkag.atlassian.net/browse/ERA-51), [ERA-64](https://hoangnhanbkag.atlassian.net/browse/ERA-64) |
| FR-04 | TC-06, TC-07 | Status/progress/failure recovery; R3/R4 | [ERA-44](https://hoangnhanbkag.atlassian.net/browse/ERA-44), [ERA-51](https://hoangnhanbkag.atlassian.net/browse/ERA-51), [ERA-69](https://hoangnhanbkag.atlassian.net/browse/ERA-69) |
| FR-05 | TC-08, TC-09 | Report/citations plus full pipeline; R2/R3 | [ERA-43](https://hoangnhanbkag.atlassian.net/browse/ERA-43), [ERA-45](https://hoangnhanbkag.atlassian.net/browse/ERA-45), [ERA-63](https://hoangnhanbkag.atlassian.net/browse/ERA-63), [ERA-64](https://hoangnhanbkag.atlassian.net/browse/ERA-64) |
| FR-06 | TC-03, TC-06, TC-10, TC-11 | Browser source text and missing-source handling; R1/R4 | [ERA-51](https://hoangnhanbkag.atlassian.net/browse/ERA-51), [ERA-56](https://hoangnhanbkag.atlassian.net/browse/ERA-56), [ERA-69](https://hoangnhanbkag.atlassian.net/browse/ERA-69) |
| FR-07 | TC-02, TC-12, TC-22 | A/B isolation and invalid JWT; R1/R4 | [ERA-35](https://hoangnhanbkag.atlassian.net/browse/ERA-35), [ERA-68](https://hoangnhanbkag.atlassian.net/browse/ERA-68), [ERA-71](https://hoangnhanbkag.atlassian.net/browse/ERA-71) |
| FR-08 | TC-13, TC-14 | History/search pagination; R1/R4 | [ERA-57](https://hoangnhanbkag.atlassian.net/browse/ERA-57), [ERA-69](https://hoangnhanbkag.atlassian.net/browse/ERA-69) |
| FR-09 | TC-15, TC-16 | Markdown/PDF exports; R4 | [ERA-70](https://hoangnhanbkag.atlassian.net/browse/ERA-70) |
| FR-10 | TC-17–TC-19 | Cancel/retry state transitions; R1/R3/R4 | [ERA-58](https://hoangnhanbkag.atlassian.net/browse/ERA-58), [ERA-69](https://hoangnhanbkag.atlassian.net/browse/ERA-69) |
| NFR-01 | TC-26 | Citation audit; R2/R3 | [ERA-67](https://hoangnhanbkag.atlassian.net/browse/ERA-67), [ERA-74](https://hoangnhanbkag.atlassian.net/browse/ERA-74) |
| NFR-02 | TC-27 | Evaluation + manual sample; R2/R3 | [ERA-65](https://hoangnhanbkag.atlassian.net/browse/ERA-65), [ERA-66](https://hoangnhanbkag.atlassian.net/browse/ERA-66), [ERA-67](https://hoangnhanbkag.atlassian.net/browse/ERA-67), [ERA-74](https://hoangnhanbkag.atlassian.net/browse/ERA-74) |
| NFR-03 | TC-28 | Load/ingest reports; R2/R4 | [ERA-62](https://hoangnhanbkag.atlassian.net/browse/ERA-62), [ERA-72](https://hoangnhanbkag.atlassian.net/browse/ERA-72) |
| NFR-04 | TC-20, TC-21 | Retry/restart/idempotency; R1/R2/R3 | [ERA-55](https://hoangnhanbkag.atlassian.net/browse/ERA-55), [ERA-68](https://hoangnhanbkag.atlassian.net/browse/ERA-68) |
| NFR-05 | TC-01, TC-04, TC-12, TC-22, TC-29 | Security negative tests; R1/R4 | [ERA-35](https://hoangnhanbkag.atlassian.net/browse/ERA-35), [ERA-68](https://hoangnhanbkag.atlassian.net/browse/ERA-68), [ERA-82](https://hoangnhanbkag.atlassian.net/browse/ERA-82) |
| NFR-06 | TC-23 | Correlated logs and metrics; R1/R2/R3 | [ERA-35](https://hoangnhanbkag.atlassian.net/browse/ERA-35), [ERA-44](https://hoangnhanbkag.atlassian.net/browse/ERA-44), [ERA-81](https://hoangnhanbkag.atlassian.net/browse/ERA-81) |
| NFR-07 | TC-24 | CI and coverage artifact; R4 | [ERA-16](https://hoangnhanbkag.atlassian.net/browse/ERA-16), [ERA-17](https://hoangnhanbkag.atlassian.net/browse/ERA-17), [ERA-71](https://hoangnhanbkag.atlassian.net/browse/ERA-71) |
| NFR-08 | TC-25 | Docker smoke + browser CI; R4 | [ERA-52](https://hoangnhanbkag.atlassian.net/browse/ERA-52) |

Sprint 3 exits only with all Must and committed Should acceptance criteria met, required CI
checks green on the reviewed commit, coverage ≥70%, no open critical defects, and measured
NFR results meeting the above targets. A skipped/fixme test is not a pass. Any deferral needs
mentor agreement and must be recorded in the WSR. Mock LLM cannot establish NFR-01/02 quality.

## 6. Latest runs, evidence and open gaps

| Commit / scope | Evidence | Interpretation |
|---|---|---|
| ERA-52 `9afc1bc` | [Docker browser CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/46818765067), artifact `era-e2e-report` | Earlier baseline was green but still allowed missing source API; not full FR-06 evidence |
| ERA-52 `328306d` | [Docker browser CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145972), [backend CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145725), [frontend CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/47152145803) all green | Real Docker/E5 + mock LLM; source preview requires 200 with no fixme; historical run before #131 merged; current main now includes that feature |
| Pre-PR local feature batches, 03/12/2026 (no SHA) | ERA-69: 57/57; controls: 57/57; ERA-70: 60/60; ERA-71: 53/53 Vitest tests; lint/typecheck/build pass | Pre-commit working-tree results only; not acceptance evidence. Attach SHA/run for each reviewed PR |
| Combined local frontend, 03/12/2026 | 71/71 Vitest tests; browser flows verified with MSW; multi-page PDF rendered/inspected | Pre-commit working tree, no SHA: not acceptance evidence; no real-worker/DB/NFR quality claim |
| Review follow-ups, 08/12/2026 (no feature SHA) | Combined WIP: 77/77 frontend unit, 7/7 Chromium tests with MSW; backend 448/448 unit and 78.39% coverage; Vietnamese PDF with 30 sources rendered/inspected | Local pre-commit checks only; reviewed commit must have its own CI run. No real-stack E2E or backend p95 claim |
| Merged feature baseline | #131 → `0573fea`; #159 → `0a013c3`; #160 → `5f9fd38`; #161 → `b151172` | Source baseline for this plan; use each reviewed commit's own CI artifacts, not an unrelated prior run |
| Main `e477f75` (#214) | [Backend CI](https://github.com/mliotlab/task_grp_intern261/actions/runs/48249165430), [Docker E2E](https://github.com/mliotlab/task_grp_intern261/actions/runs/48249165377), both success | Historical ancestor of baseline 2642b73; real Docker/E5 with mock LLM, not quality/load evidence |
| Local baseline `2642b73`, 09/12/2026 | `pytest tests/unit -q --cov`: **450 passed, 0 failed, 0 skipped**, 1 dependency warning; **78.39%** coverage, gate 70 passed | Python 3.11 on Windows; unit-only across app/workers/eval, not the full CI percentage; local log/coverage recorded; full CI percentages are a separate scope |
| Local baseline `19ed09a`, 13/12/2026 | `pytest tests/unit -q --cov`: **462 passed, 0 failed, 0 skipped**, 1 dependency warning; **78.05%**, gate 70 passed | Current merged security/rate-limit code; Python 3.11/Windows, unit-only; not full integration coverage |
| Coverage gate | Actual config rejects a 60% fixture (exit 2), accepts 100% (exit 0) | Threshold fixture verified; #161 CI measured 93.68% at run 47157653502 (not evidence of E2E completion) |

For every new run record: commit SHA, UTC/date, environment/provider/model, command, pass/fail/
skip/flaky counts, coverage, run URL and artifact/report link. Replace pending results only
after execution. CI keeps browser artifacts for 7 days; retain required review evidence before expiry.

Open gaps at baseline:

- #131/#159/#160/#161/#208/#209/#210/#213/#214/#215/#216/#226/#227/#231 are merged; old open/WIP labels are retired.
- Workflow #215 is merged. Run **ERA load measurement (manual)** on a declared target and attach count/concurrency/errors/p95/config/SHA; no manual workflow run was found at this audit.
- UI follow-up #216 is merged; its frontend/Docker E2E passed at the reviewed commit. Follow-up source blank-line/hint alignment review is a separate small change, not unmerged #216 code.
- Keep separate real-provider evaluation and operational metrics audit. ERA-68 verification is in `eval/reports/ERA-68-reliability-authorization.md`; expired RQ execution simulates worker death, not a recorded physical kill/restart experiment.
- Ingestion evidence is scoped to direct task execution without queue wait; API/research p95 and quality cannot be inferred from it. Reconcile contradictory rounded ingestion figures in DESIGN/benchmark README against raw JSON before release.

### Explicit latest result status

Automation and test execution status are separate. Green workflow links below establish their
recorded commit/scope; they do not claim every manual acceptance criterion passed.

| Cases / scope | Latest result | Evidence / remaining check |
|---|---|---|
| TC-01–TC-03, TC-06, TC-08, TC-10, TC-12 | Pass (Docker browser scope) | Run 48249165377: register/login, upload, research/source and cross-account denial; mock LLM |
| TC-04, TC-05, TC-07, TC-09, TC-11, TC-13–TC-15, TC-17–TC-22, TC-24 | Pass (automated scope) | Backend run48249165430; frontend tests at merged features; unit-only baseline 462/78.05% above. Manual portions retain separate status |
| TC-16 PDF | Partial | Export tests exist; browser print dialog/manual acceptance and reviewed UI follow-up evidence must be retained |
| TC-23 observability | Not run (complete operational audit) | JSON request/job IDs and step timings exist; collect per-status counts/error-rate evidence on target |
| TC-29 rate limiting | Automated evidence exists | #227 security checklist records integration results; no live attack/DoS certification is inferred |
| TC-25 deployment | Pass (CI stack scope) | Backend/Docker E2E links; external fresh-clone ≤15min remains ERA-84, not inferred from CI |
| TC-26, TC-27 quality | Evidence in PR; release acceptance pending | #220/#225 contain real evaluations: strict citation 80.77%/83.33% and coverage 15.56%/44.89% below targets. They remain open; joint support is a separate criterion requiring agreement |
| TC-28 API/concurrent research p95 | Not run / not published | #215 workflow is merged; 166.625s/129.012s from #220/#225 are sequential eval p95, not the ERA-72 concurrent load gate |
| TC-28 ingestion only | Pass local E5; Fail Gemini | Raw total_seconds 23.447s / 304.345s against 120s, 100-page fixture; see ERA-62 JSON. Direct task, not job p95 |

No new test failure is being hidden by a skipped/fixme test. 'Not run' remains a release gap;
do not convert it to Pass because the implementation or a mock workflow is green.

13/12 audit: security #226/#227 is merged, including rate limits and SECURITY_CHECKLIST.
Keep its documented advisory/residual-risk decisions separate from a final release sign-off.
