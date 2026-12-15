# Customer Support Agent (ShopX)

> LLM-powered customer support assistant for a fictional e-commerce store (**ShopX**): answers policy questions from documents with citations (RAG), verifies customer email before looking up orders, creates support tickets, escalates to human agents, and validates quality via an automated CI evaluation harness.

| | |
| --- | --- |
| **Team** | AIE-01 · AI Engineering track (HCMUT EE Machine Learning & IoT Lab) |
| **Members** | Nguyễn Quốc Trọng (Backend & Platform) · Trần Minh Khôi (AI Engineer) |
| **Mentor** | Nguyễn Trần Anh Quân |
| **Timeline** | 4 sprints × 1 week · Spec v1.0 (14/11/2026) |
| **Status** | Sprint 4 – Hardening & Release (`v1.0.0`) |

## Architecture

```mermaid
flowchart LR
  user([Customer]) --> ui[Chat UI<br/>Streamlit :8501]
  ui --> api[Chat API<br/>FastAPI :8000]
  api --> orch[Agent Orchestrator<br/>guardrails · tool loop]
  orch --> llm[(LLM<br/>Ollama / OpenAI / Mock)]
  orch --> ret[VectorRetriever]
  ret --> vs[(NumPy Index<br/>policy-index.npz)]
  kb[kb/ 21 docs] --> ing[kb-ingest<br/>chunk + embed] --> vs
  orch --> orders[Order API<br/>FastAPI :8001] --> odb[(orders.json)]
  orch --> tickets[Ticket Service<br/>/v1/tickets] --> tdb[(tickets.db)]
  orch --> mem[Session Store] --> sdb[(sessions.db)]
  staff([Support staff]) --> admin[Admin UI<br/>Streamlit :8501] --> tickets
  orch -. JSON trace .-> logs[(stdout JSON logs)]
  eval[Eval Harness<br/>CI / v1] --> api
```

## Quickstart (≤ 15 minutes from a fresh clone)

### Prerequisites
- **Docker Desktop** (with Compose v2; WSL2 enabled on Windows)
- **Python 3.11+** (only needed for running `make lint`, `make test`, `make eval-ci` locally)
- **Ollama** on host *(optional — required only for Option B with local `qwen2.5:3b`)*

### 1. Clone and configure `.env`
```bash
git clone [https://github.com/mliotlab/task_grp_intern261.git](https://github.com/mliotlab/task_grp_intern261.git)
cd task_grp_intern261/customer-support-agent
cp .env.example .env
```

Choose **one** LLM mode in `.env`:

- **Option A — Deterministic Mock LLM (fastest, no GPU/Ollama needed):** keep defaults in `.env` (`LLM_PROVIDER=mock`).
- **Option B — Local Ollama (`qwen2.5:3b`, ADR-0002):**
  1. Pull the model on host (on Windows/WSL ensure `OLLAMA_HOST=0.0.0.0`):
     ```bash
     ollama pull qwen2.5:3b
     ```
  2. Update `.env`:
     ```dotenv
     LLM_PROVIDER=ollama
     LLM_MODEL=qwen2.5:3b
     LLM_BASE_URL=[http://host.docker.internal:11434/v1](http://host.docker.internal:11434/v1)
     LLM_API_KEY=ollama
     LLM_TIMEOUT_SECONDS=120
     PROMPT_VERSION=v2
     ```

### 2. Start the full stack & verify health
```bash
docker compose up -d --build --wait chat-api order-api chat-ui
```

Verify all 3 services:
```bash
curl -fsS http://localhost:8000/health          # {"status":"ok","version":"0.1.0"}
curl -fsS http://localhost:8001/health          # {"status":"ok","orders_loaded":100}
curl -fsS http://localhost:8501/_stcore/health  # ok
```

### 3. Try the API & Web UIs
- **Chat UI & Admin Ticket Queue:** `http://localhost:8501`
- **OpenAPI / Swagger Docs:** `http://localhost:8000/docs` (Chat & Tickets) · `http://localhost:8001/docs` (Orders)

Send a test turn via `curl`:
```bash
curl -fsS -X POST http://localhost:8000/v1/chat \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: quickstart-001" \
  -d '{"session_id":"demo-1","message":"Chính sách đổi trả hàng của ShopX như thế nào?"}'
```

Stop containers when done (`docker compose down -v` also wipes the SQLite/index volume):
```bash
docker compose down
```

## Local Development, Testing & Evaluation (`NFR-08`)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
make install       # install core + dev/llm/ui packages (editable)
make orders        # generate 100 synthetic orders into var/orders.json
```

One-command verification:
```bash
make lint          # ruff check . && ruff format --check .
make test          # pytest --cov (unit + integration tests)
make eval-ci       # 10 deterministic mock cases (same gate as GitHub Actions)
make eval          # v0 HTTP eval against running API → eval/reports/
```

Formal `NFR-06` (`5` warm-up + `50` measured sequential turns) & `NFR-07` trace benchmark:
```bash
python scripts/benchmark_nfr06.py --api-url http://localhost:8000 --model ollama/qwen2.5:3b --timeout 300
```

## Documentation Index

| Document | Path | Purpose |
| --- | --- | --- |
| PRD | [`docs/PRD.md`](docs/PRD.md) | Problem statement, personas, user stories, FR/NFR |
| Design Doc | [`docs/DESIGN.md`](docs/DESIGN.md) | System architecture, sequence diagrams, API & SQLite schemas |
| ADRs | [`docs/adr/`](docs/adr/) | Architecture Decision Records (LLM, embeddings, tool loop, storage) |
| Test Plan | [`docs/TEST_PLAN.md`](docs/TEST_PLAN.md) | Test strategy, FR/NFR traceability matrix, Sprint 3–4 test & NFR-06 results |
| Evaluation Report | `docs/EVAL_REPORT.md` | NFR-01..NFR-07 metrics, error analysis, before/after optimization log |
| Operational Runbook | `docs/RUNBOOK.md` | Setup, daily ops, KB re-ingestion (`FR-02`), LLM switching, backup & troubleshooting |
| Prompt Card | `prompts/PROMPT_CARD.md` | Active prompt/model versions, known limitations and guardrails |
| Postmortem | `docs/POSTMORTEM.md` | Blameless project retrospective and 5 Whys root-cause analysis |
| Weekly Status Reports | [`docs/reports/`](docs/reports/) | `WSR-S1.md` – `WSR-S4.md` weekly sprint reports |

*(Note: Sprint 4 artifacts shown in plain code paths are merged in parallel Sprint 4 PRs before tagging `v1.0.0`.)*

## Requirements Traceability

| ID | Requirement | Priority | Location | Status |
| --- | --- | --- | --- | --- |
| FR-01 | `POST /v1/chat` (answer, citations, actions, trace_id) | Must | `services/chat_api` | Done |
| FR-02 | Re-runnable KB ingestion pipeline (`.md`/`.pdf`) | Must | `support_agent/retrieval/ingest.py`, `scripts/ingest_kb.py` | Done |
| FR-03 | Grounded policy RAG with citations / safe fallback | Must | `support_agent/orchestrator.py`, `grounding.py` | Done |
| FR-04 | `get_order_status(order_id, email)` with verification | Must | `services/order_api`, `tools/order_status.py` | Done |
| FR-05 | `create_ticket` persisted in SQLite (`TK-XXXXXX`) | Must | `support_agent/tickets/`, `routers/tickets.py` | Done |
| FR-06 | Human handoff with high-priority ticket & summary | Must | `support_agent/escalation.py`, `ticket_gateway.py` | Done |
| FR-07 | Multi-turn session history with context window | Should | `support_agent/storage/sessions.py`, `memory.py` | Done |
| FR-08 | Streamlit Chat UI (citations) & Admin Ticket UI | Should | `services/ui/` | Done |
| FR-09 | Vietnamese & English responses | Could | `prompts/`, `kb/` | Partial |
| FR-10 | User answer feedback | Could | — | Out of scope (v1.0) |

## Repository Structure

```text
customer-support-agent/
├── configs/agent.yaml         # versioned parameters (top-k, chunk size, token prices)
├── docs/                      # PRD, DESIGN, adr/, TEST_PLAN, RUNBOOK, reports/, ...
├── eval/                      # datasets/ (v0, v1), run_eval.py, run_v1.py, reports/
├── kb/                        # 21 synthetic ShopX policy documents (kebab-case doc_id)
├── prompts/                   # versioned system prompts, tool schemas & PROMPT_CARD
├── scripts/                   # generate_orders.py, ingest_kb.py, benchmark_nfr06.py
├── services/                  # chat_api (:8000), order_api (:8001), ui (:8501)
├── support_agent/             # orchestrator, llm/, retrieval/, tools/, tickets/, storage/
├── tests/                     # unit & integration tests (mock LLM, deterministic)
├── docker-compose.yml         # 4 services: kb-ingest, chat-api, order-api, chat-ui
├── Makefile                   # lint, test, eval-ci, orders, ingest, up, down
└── .env.example               # environment template (never commit .env)
```

## Licenses

| Component | Source / Package | License |
| --- | --- | --- |
| Project source code | This repository ([`../LICENSE`](../LICENSE)) | MIT |
| ShopX KB & synthetic orders | `kb/` (21 docs), `scripts/generate_orders.py` (100 orders) | Synthetic, team-authored (no real PII) |
| Local LLM (ADR-0002) | `Qwen/Qwen2.5-3B-Instruct` (Ollama `qwen2.5:3b`) | Qwen Research License Agreement (`qwen-research`, non-commercial/research) |
| Embedding model | `intfloat/multilingual-e5-small` | MIT |
| Backend & API framework | `fastapi`, `pydantic`, `pydantic-settings`, `uvicorn`, `pyyaml` | MIT (`uvicorn`: BSD-3-Clause) |
| HTTP & PDF utilities | `httpx`, `pypdf` | BSD-3-Clause |
| UI & ML runtime | `streamlit` (Apache-2.0), `sentence-transformers` (Apache-2.0), `torch` (BSD-3-Clause), `numpy` (BSD-3-Clause) | Apache-2.0 / BSD-3-Clause |
