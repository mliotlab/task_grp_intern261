# ADR-0005: Frontend framework

**Status:** Proposed · **Date:** 29/11/2026 · **Deciders:** R4 (Frontend & DevOps), team, mentor

## Context

The web app (FR-06) lets a signed-in user manage collections, upload documents and watch their
status, ask a research question, follow the job's progress and read a report whose citations open
the source passage. Constraints:

- **One owner, four weeks.** R4 builds the frontend and also owns Docker and CI, so the stack must
  be quick to set up and cheap to maintain.
- **The API is the product boundary.** All logic lives in the FastAPI service (`/v1`, DESIGN.md §5).
  The frontend never holds secrets or calls the LLM; it calls the API with a JWT and polls job
  status (DESIGN.md §2).
- **No SEO, no public pages.** Every screen except sign-in requires a login, so server-side
  rendering brings no benefit.
- **Delivery (NFR-08).** `docker compose up` must start the frontend alongside the backend, and CI
  must build its image.
- **Quality gates (NFR-07).** The frontend must pass lint and type checks in CI.
- **Reference stack.** The requirement suggests "React (Vite) or Next.js, TypeScript, ESLint". Any
  other choice needs an ADR.

## Options considered

### Option A – React 18 + Vite + TypeScript (single-page app)

- ✅ Matches the reference stack and the existing scaffold (`frontend/`).
- ✅ Builds to static files served by nginx (`frontend/Dockerfile`): a small image with no Node
  runtime in production. Dev server starts in about a second.
- ✅ Clear split: the browser talks only to the API, so CORS and JWT stay the only coupling.
- ✅ Largest ecosystem: React Router, Testing Library, MSW, react-markdown and rehype-sanitize. The
  same TypeScript, ESLint and Vitest tooling runs locally and in CI.
- ❌ No SSR or server components, which we do not need. Routing, data fetching and polling are
  written by hand; the app is small enough for that.
- ❌ The JWT is kept in `localStorage`, which XSS can read. Mitigated by sanitising the report
  Markdown (no raw HTML) and by short token lifetimes (`JWT_EXPIRE_MINUTES`).

### Option B – Next.js (App Router) + TypeScript

- ✅ In the reference stack. File-based routing, SSR/SSG, and a server layer that could hold the
  token in an httpOnly cookie (backend-for-frontend).
- ❌ SSR and server components solve SEO and first-paint problems we do not have.
- ❌ It adds a second server to run, secure and monitor (a Node runtime in the image) and blurs the
  "API is the boundary" rule if logic moves into route handlers.
- ❌ More concepts to learn in four weeks (server vs client components, caching rules).

### Option C – Vue 3 + Vite or SvelteKit

- ✅ Lightweight, pleasant developer experience, Vite-based like Option A.
- ❌ Outside the reference stack, so it needs extra justification. The team knows React better and
  the reference stack assumes React tooling.

### Option D – Streamlit or a Python UI (Gradio)

- ✅ Fastest way to show a demo. No separate language.
- ❌ Weak control over auth, routing and layout. It cannot meet FR-06 (clickable citations, a
  per-user workspace) as a real product UI, and it is not in the reference stack.

## Decision

**Option A: React 18 + Vite + TypeScript (strict)** as a single-page app, served by nginx in
Docker. It is the smallest stack that covers FR-06, keeps the API as the only backend, and fits a
one-person frontend in four weeks.

Supporting choices, all small and replaceable:

| Concern | Choice |
|---|---|
| Routing | `react-router-dom` v6. Protected routes redirect to `/login`. |
| Styling | Plain CSS with design tokens (CSS variables) in `src/styles/tokens.css`. No UI kit or Tailwind. |
| API access | A thin `fetch` wrapper (`src/api/client.ts`) that reads the `{"error": {...}}` format and `Page<T>`. |
| Progress | Polling every 2 seconds (`usePolling`). Polling vs SSE will be decided in ADR-0006 (planned). |
| Report rendering | `react-markdown` + `rehype-sanitize`. No raw HTML, so the report cannot inject scripts. |
| Tests | Vitest + Testing Library, with MSW mocking the `/v1` API. Playwright for end-to-end (`e2e/`). |
| Quality gates | ESLint 9 and `tsc --noEmit`, run in `era-frontend-ci.yml` (NFR-07). |

## Consequences

- **Easier:**
  - The frontend can be built and tested against MSW mocks before an endpoint exists.
    `VITE_USE_MOCKS=true npm run dev` runs the whole flow without the backend.
  - The production image is static files plus nginx. `nginx.conf` falls back to `index.html` so deep
    links like `/research/:id` survive a refresh.
- **Harder:**
  - The API base URL is fixed at build time (`VITE_API_URL`). A deployment on another host needs a
    rebuild or a reverse proxy that serves the app and the API from the same origin.
  - CORS must list the frontend origin (`CORS_ORIGINS`).
  - Types are written by hand from `docs/api/openapi.yaml` and can drift from it.
- **Follow-up:**
  - Generate types from `openapi.yaml` (`openapi-typescript`) and check them in CI (Sprint 3).
  - Revisit the token storage (an httpOnly cookie set by the API) if a security review asks for it.
  - Supersede this ADR if we ever need SSR, for example public shareable reports.
