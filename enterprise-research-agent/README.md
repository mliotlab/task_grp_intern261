# Enterprise Research Agent

> Internal-document research platform: users upload documents into collections, ask a research
> question, follow the job's progress live, and receive a structured Markdown report whose every
> claim is cited back to the exact document and page.

| | |
|---|---|
| **Team code** | SE-AI-02 · Software Engineering + AI Engineering track |
| **Members** | Nguyễn Gia Huy · Nguyễn Hoàng Nhân · Nguyễn Huỳnh Gia Bảo · Huỳnh Nguyễn Huy Hoàng |
| **Mentor** | Trần Phan Đăng Khôi |
| **Timeline** | 4 sprints × 1 week · spec v1.0 (14/11/2026) |
| **Status** | Release preparation; v1.0.0 acceptance gates pending |

## Highlights

- **Multi-service architecture**: React frontend, FastAPI API, background workers, PostgreSQL + pgvector, Redis
- **Async job processing** with a durable queue, retries, idempotent ingestion and persisted progress
- **Agentic research pipeline**: plan sub-questions → retrieve → extract → write → verify citations
- **Security by default**: bcrypt passwords, expiring JWTs, per-user data isolation tested on every endpoint
- **Contract-first API**: OpenAPI spec committed and checked for drift in CI
- **Testing pyramid**: unit + integration (real Postgres in CI) + Playwright E2E + Locust load tests
- **Observability**: JSON logs with `request_id` / `job_id` across API and workers

## Architecture

```mermaid
flowchart LR
  user([User browser]) --> fe[Frontend<br/>React + Vite]
  fe -- REST + JWT --> api[API Service<br/>FastAPI · auth · CRUD]
  api --> db[(PostgreSQL 16<br/>+ pgvector)]
  api --> fs[(File storage<br/>volume / MinIO)]
  api -- enqueue --> q[(Redis queue)]
  q --> iw[Ingestion worker<br/>parse · chunk · embed]
  q --> rw[Research worker<br/>plan · retrieve · extract · write · verify]
  iw --> db
  rw --> db
  rw --> llm[(LLM API / Ollama)]
  iw --> fs
```

Synchronous API target: ≤300 ms p95; research-job target: ≤180 s p95. Measured API/job
evidence is still pending. Job state is persisted in PostgreSQL; bounded retries and worker
reconciliation recover eligible abandoned jobs. See [Test Plan](docs/TEST_PLAN.md).

## Repository structure

```text
enterprise-research-agent/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # auth, collections, documents, research routers
│   │   ├── core/            # config, security (bcrypt + JWT), JSON logging
│   │   ├── db/              # engine + session dependency
│   │   ├── models/          # SQLAlchemy models (users, collections, documents, chunks, jobs)
│   │   └── schemas/         # Pydantic request/response models
│   ├── workers/
│   │   ├── ingestion/       # parse → chunk → embed → index
│   │   ├── research/        # pipeline steps + runner with progress callbacks
│   │   └── queue.py         # RQ queues with retry
│   ├── migrations/          # Alembic
│   ├── scripts/             # export_openapi.py
│   └── tests/               # unit/, integration/
├── frontend/                # React + TypeScript (Vite), ESLint, Vitest
├── e2e/                     # Playwright
├── eval/                    # datasets/, run_eval.py, reports/
├── docs/                    # PRD, DESIGN, adr/, api/openapi.yaml, reports/
├── docker-compose.yml
├── Makefile
└── .env.example
```

## Getting started

Prerequisites: Git and running Docker with Linux containers, Compose v2.24+, available host
ports 5432/6379/8000/5173, and network access for image/dependency/E5 downloads. Docker mode
does not need host Node/Python; local development uses Node 22 / Python 3.11.

Clone with `git clone https://github.com/mliotlab/task_grp_intern261.git`, then enter that repo.
The commands below use Bash; in PowerShell replace `cp .env.example .env` with
`Copy-Item .env.example .env`. Preserve an existing `.env`.
Full operations, Alembic migration, backup/restore and troubleshooting: [RUNBOOK](docs/RUNBOOK.md).

```bash
cd enterprise-research-agent
cp .env.example .env

# Option 1a – Full stack in Docker (CPU default)
docker compose up -d --build --wait

# Option 1b – Full stack in Docker with NVIDIA GPU (CUDA)
docker compose -f docker-compose.yml -f docker-compose.cuda.yml up -d --build --wait

# Option 2 – Infra in Docker, app code locally (hot reload)
make infra          # postgres + redis
python -m venv .venv && source .venv/bin/activate
make install
make api            # terminal 1
make worker         # terminal 2
make web            # terminal 3
```

Open **http://localhost:5173**, register a new account, create a collection, upload a text PDF,
wait for Ready, ask a question and open a citation. API docs: **http://localhost:8000/docs**.
Default generation is `LLM_PROVIDER=mock` with real local E5 embeddings; no API key required.
For Gemini set `LLM_PROVIDER=gemini`, `GEMINI_API_KEY` and an available `LLM_MODEL` in `.env`,
then recreate API/workers. This calls a real external service under its quota/terms.
Before shared deployment replace the dev `JWT_SECRET` with a private random value ≥32 characters.

If ports/domains change, update `CORS_ORIGINS` to the frontend origin and build frontend with
the browser-reachable `VITE_API_URL`; see Runbook. Stop with `docker compose stop` to preserve data.
Cold image/model downloads count toward the ≤15-minute external fresh-clone check, which is
**not yet verified**; attach tester/time/SHA/log/screenshots to ERA-84 rather than assuming success.

### Backend end-to-end Docker smoke test (API + Workers + DB only)

Verifies the backend-only Walking Skeleton inside Docker via REST API (does not require or test the frontend UI): `/health` → register/login JWT → create collection → upload 2-page Vietnamese PDF → E5 embedding + pgvector (`worker-ingestion`) → Hybrid Retrieval + LLM + citation validation (`worker-research`) → verify report headings, steps, citations, and PostgreSQL chunks.

1. **Configure `.env`** (from `.env.example`):
   - **Mock LLM (default, no API key needed):** keep `LLM_PROVIDER=mock` and `EMBEDDING_PROVIDER=local`.
   - **Real Gemini (optional local check):** set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=<your-key>` in `.env`.
   - *(Optional)* If ports `5432 / 6379 / 8000 / 5173` are already used on your machine, set `POSTGRES_PORT`, `REDIS_PORT`, `API_PORT`, `FRONTEND_PORT` in `.env`.
2. **Build and start the 5 backend services** *(skip this step if the full stack from Option 1a/1b is already running)*:
   ```bash
   docker compose up -d --build --wait postgres redis api worker-ingestion worker-research
   ```
3. **Run the backend smoke script inside the `api` container** (expect `SMOKE PASS: ...`):
   ```bash
   docker compose exec -T api python scripts/smoke_stack.py --base-url http://api:8000
   ```
4. **Inspect backend logs or stop the stack:**
   ```bash
   docker compose logs -f api worker-ingestion worker-research
   docker compose stop    # keep DB data (use `docker compose down -v` only to wipe volumes)
   ```

### Frontend end-to-end tests (ERA-52 Part B)

Playwright drives registration/login, collection creation, PDF upload/ingestion, research and
citation display and source-passage retrieval against the Docker stack. See
[`e2e/README.md`](e2e/README.md) for real-stack and frontend-only local commands and CI artifacts.

Quality gates:

```bash
make lint           # ruff + eslint + tsc
make test           # pytest (unit) + vitest
make openapi        # regenerate the API contract after changing endpoints, then commit it
```

Coverage note: `make test` runs backend unit tests only; CI also runs integration tests. Both apply the 70% gate, so their percentages can differ. A unit-only run below 70% must be fixed even if the last full CI run passed.

## Requirements traceability

| ID | Requirement | Priority | Where | Status |
|---|---|---|---|---|
| FR-01 | Register / login, expiring JWT, all APIs protected | Must | `core/security.py`, `api/deps.py`, `api/v1/auth.py` | Implemented; auth tests |
| FR-02 | Upload PDF/DOCX/MD ≤ 20 MB, async ingestion, per-doc status | Must | `api/v1/documents.py`, `workers/ingestion` | Implemented; see Test Plan |
| FR-03 | `POST /v1/research` → job_id, runs on worker | Must | `api/v1/research.py`, `workers/research` | Implemented; see Test Plan |
| FR-04 | `GET /v1/research/{id}` status + steps, UI progress | Must | `pipeline.run_pipeline` | Implemented; live progress |
| FR-05 | Plan → retrieve → extract → write → verify | Must | `workers/research/pipeline.py` | Implemented; real-model quality pending |
| FR-06 | Web UI: docs, collections, ask, progress, report, open citation | Must | `frontend/` | Implemented; E2E |
| FR-07 | Users only see their own data | Must | all routers | Implemented; A/B tests |
| FR-08 | Research history + search | Should | `GET /v1/research?q=` | Implemented |
| FR-09 | Export Markdown / PDF | Should | `frontend/src/components/ReportExport.tsx` | Implemented; PDF uses Save as PDF |
| FR-10 | Cancel / retry jobs | Should | `/cancel`, `/retry` | Implemented; see Test Plan |
| FR-11 | Optional web-search tool | Could | — | ⬜ |
| FR-12 | Report feedback | Could | — | ⬜ |

| NFR | Target |
|---|---|
| NFR-01 Citation accuracy | ≥ 90% of ≥ 50 sampled citations support their claim (manual check) |
| NFR-02 Report quality | ≥ 70% key-point coverage on 30 questions (LLM-as-judge, 10 checked manually) |
| NFR-03 Performance | job p95 ≤ 3 min · sync API p95 ≤ 300 ms · 100-page PDF ≤ 2 min |
| NFR-04 Reliability | ≤ 2 retries · no job lost on worker restart · idempotent upload |
| NFR-05 Security | bcrypt/argon2 · expiring JWT · authz tests on every endpoint · file type/size limits |
| NFR-06 Observability | JSON logs with request_id + job_id · jobs by status · step durations · error rate |
| NFR-07 Maintainability | OpenAPI committed + checked in CI · backend coverage ≥ 70% · FE lint + type check |
| NFR-08 Deployment | `docker compose up` starts frontend, API, worker, Postgres (pgvector), Redis |

## Sprint plan

| Sprint | Theme | Key outputs |
|---|---|---|
| 1 | Discovery & Design | PRD, Design Doc v0, corpus chosen, 30-question eval set, ADRs (queue, LLM) |
| 2 | Walking Skeleton | auth + upload + ingestion + one research job end-to-end in Docker, Design Doc v1 |
| 3 | Feature Complete & Evaluation | full pipeline, UI, history, cancel/retry, E2E, load test, coverage ≥ 70%, Test Plan, Eval Report |
| 4 | Hardening & Release | maintain coverage ≥ 70%, perf fixes, `era-v1.0.0`, Runbook, Postmortem |

## Licenses

Reviewed 13/12/2026 against the selected corpus/model and dependency declarations (Requirement 3.3).
The project's MIT license does not replace the licenses/terms of third-party components.
The 80-PDF NIST evaluation corpus (27 core answer-bearing PDFs + 53 NIST SP 800-series extension PDFs) has its complete per-file source URL, license (`Public domain (U.S.)`) and SHA-256 manifest in `eval/datasets/v1/corpus_manifest.csv` (approved by mentor in PR `#220`).

| Component | License / terms and source |
|---|---|
| Project source, team-authored questions | [MIT](../LICENSE); third-party source documents keep their own rights |
| NIST corpus v1 (80 public PDFs: 27 core + 53 extension) | Generally public domain in the U.S.; retain attribution and check third-party exceptions: [NIST](https://www.nist.gov/copyrights-disclaimers), [dataset guide](eval/datasets/README.md) & `eval/datasets/v1/corpus_manifest.csv` (approved in `#220`). PDFs stay outside Git |
| `intfloat/multilingual-e5-small` | [MIT model card](https://huggingface.co/intfloat/multilingual-e5-small); default local embedding, not a Gemini model |
| Gemini generation / optional Gemini embeddings | Hosted service under [Gemini API terms](https://ai.google.dev/gemini-api/terms), not an MIT/open-weight model; record actual model and quota for a run |
| FastAPI, Pydantic, SQLAlchemy, Alembic, HTTPX, PyJWT | MIT; see installed distribution metadata and upstream LICENSE files |
| Uvicorn, PyTorch | BSD-3-Clause; [Uvicorn](https://github.com/Kludex/uvicorn/blob/main/LICENSE.md), [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE) |
| RQ | BSD-2-Clause; [license](https://github.com/rq/rq/blob/master/LICENSE) |
| sentence-transformers, Transformers, Google Gen AI SDK, bcrypt, rank-bm25 | Apache-2.0; preserve notices from the installed distributions |
| LangChain core/integrations, python-docx, markdown-it-py | MIT; preserve installed distributions' notices |
| lxml | BSD-3-Clause; [license](https://github.com/lxml/lxml/blob/master/LICENSE.txt); bundled libxml2/libxslt have separate notices |
| PyMuPDF / MuPDF | [AGPL-3.0 or commercial](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright); v1.0.0 retains the AGPL build under the mentor decision below; not covered by the project MIT license |
| React, React Router, Vite, react-markdown, rehype-sanitize, Vitest, MSW | MIT; see committed npm lockfile and package LICENSE files |
| TypeScript, Playwright | Apache-2.0; [TypeScript](https://github.com/microsoft/TypeScript/blob/main/LICENSE.txt), [Playwright](https://github.com/microsoft/playwright/blob/main/LICENSE) |
| Plus Jakarta Sans font | SIL Open Font License 1.1; [upstream](https://github.com/tokotype/PlusJakartaSans/blob/master/OFL.txt) |
| PostgreSQL / pgvector | [PostgreSQL License](https://www.postgresql.org/about/licence/), [pgvector license](https://github.com/pgvector/pgvector/blob/master/LICENSE) |
| Redis server (`redis:7-alpine`) | Version-dependent: ≤7.2 BSD-3-Clause; 7.4 RSALv2 or SSPLv1. Record the resolved image version/digest and [applicable license](https://redis.io/legal/licenses/) before release |

Backend dependencies include version ranges and the Redis image tag can move. This table lists
principal components, not a complete transitive SBOM: retain `pip freeze`, `npm ls --all`, image
digests and bundled notices for the release artifact; record the resolved Redis terms and the
PyMuPDF source/notices required by the decision below before distribution.

Quyết định v1.0.0 theo [review mentor](https://github.com/mliotlab/task_grp_intern261/pull/230#issuecomment-7644916491): giữ PyMuPDF để không thay parser/chunks đã dùng đo eval và ingestion.
Mã do nhóm viết giữ MIT; Docker image có PyMuPDF/MuPDF nên khi phân phối phần tương ứng phải
tuân thủ AGPL-3.0, giữ license/notices và cung cấp mã nguồn tương ứng tại [repo công khai](https://github.com/mliotlab/task_grp_intern261).
Kèm đúng release SHA và thông tin nguồn/build của dependency trong image; MIT không phủ lên phần AGPL.
Theo chính sách nhóm, trước khi đưa vào sản phẩm đóng hoặc sản phẩm thương mại phải thay PyMuPDF
hoặc có license thương mại Artifex. Việc thay parser sau v1.0.0 cần chạy lại ingestion, ERA-62, eval và cập nhật ADR/DESIGN.
