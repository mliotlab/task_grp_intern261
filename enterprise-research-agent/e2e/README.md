# ERA-52 Part B — browser end-to-end tests

Part A (`backend/scripts/smoke_stack.py`) verifies the backend. This suite drives the actual
frontend with Chromium. CI uses the Docker API, PostgreSQL, Redis, E5 workers and mock LLM;
it does not enable frontend/MSW mocks.

## Coverage

- A signed-out home page and a protected deep link lead to sign-in.
- Register, sign out, sign back in, create a private collection, reject a non-PDF, upload a valid
  generated PDF, wait for Ready, submit research, wait for Completed, and read the three report
  sections and citations. The report screenshot is attached to the HTML report.
- In the same research flow, open a citation, require HTTP 200 and check the response ID,
  filename, text and page against the Sources panel, then close it. The source-preview screenshot
  is attached to the HTML report. Any non-200 response fails; ingestion/research only run once.

Every test gets a fresh browser context and creates unique synthetic accounts/collections.
The PDF fixture is generated in memory, with selectable English text and no external download.
Waits follow UI state instead of fixed sleeps; missing progress states between polls are allowed,
but Ready, Completed, report sections and citations must be observed.

## Real stack (local Docker)

From `enterprise-research-agent`, copy `.env.example` to `.env` if needed. Use `LLM_PROVIDER=mock`
and `EMBEDDING_PROVIDER=local`. Then:

```bash
docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --build --wait
cd e2e
npm ci
npx playwright install chromium
npm run typecheck
npm test
npm run report
```

Default web origin is `http://localhost:5173`. For custom ports, configure `API_PORT`,
`FRONTEND_PORT` and `VITE_API_URL` before building; set `E2E_BASE_URL` to the browser-facing URL
and `CORS_ORIGINS` to its origin, e.g. `["http://127.0.0.1:15174"]`. The E2E Compose override passes
that CORS value to the API. Do not use a Docker-internal hostname in the browser's API URL.

The first upload can take longer while E5 downloads. CI downloads the model before the timed
UI steps. Local users can warm the cache with the same command from the workflow or allow the
first model download to finish before repeating the test.

## Frontend-only local check (without Docker)

Install frontend dependencies once with `npm --prefix ../frontend ci` from `e2e`, then:

```bash
npm ci
npx playwright install chromium
npm run typecheck
npm run test:mock
```

This starts Vite on `127.0.0.1:4173` with the existing MSW handlers and runs the same browser flows.
It verifies selectors, rendering and interactions; **it does not validate real workers, storage,
CORS or PostgreSQL**. The report metadata labels this mode `frontend-mocks`. CI rejects this mode.

## CI and artifacts

`.github/workflows/era-e2e.yml` runs on relevant PRs, pushes to main, the existing schedule and
manual dispatch. A change-detection job keeps unrelated project PRs cheap. E2E uses an isolated
Compose project and ports, keeping Part A's backend workflow unchanged. No Gemini key is needed.

Installations use the committed lockfile (`npm ci`). HTML/JSON reports, failed traces, screenshots
and the cited-report screenshot are uploaded as `era-e2e-report`; stack logs are dumped on failure.
The job summary exposes passed/failed/skipped counts. Pushing an update to an open PR starts CI
automatically. From the PR's Checks tab, open `ERA E2E - Browser golden path` to inspect the run.
Open the run summary and download `era-e2e-report` under Artifacts; its HTML report includes
the cited-report and source-preview screenshots. Link the run in the PR's testing section.

ERA-71 extends the same golden path with spec 10.1 step 4 / FR-07: sign in as another account,
verify the first user's collection/report is unavailable in the UI, and require 404 for its
job, document list, document and source chunk. No second ingestion/research is needed. A separate
negative-auth test verifies invalid credentials keep the user signed out. The suite has 4 tests.

The three main flows are: (1) registration/login and protected navigation (FR-01), (2) collection
creation/PDF upload through Ready (FR-02), (3) research/report/source then account-B isolation
(FR-03–07, spec 10.1 step 4). They are named `test.step` sections in the golden path in
`tests/smoke.spec.ts`/`tests/helpers.ts`; separate sign-out/invalid-auth tests cover negative entry.
