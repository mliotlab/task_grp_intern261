.DEFAULT_GOAL := help
PY ?= python

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

install: ## Install backend (editable) + frontend deps
	cd backend && $(PY) -m pip install -e ".[dev,ingest,llm,embeddings]"
	cd frontend && npm ci

lint: ## Lint backend + eval + frontend
	cd backend && ruff check . ../eval && ruff format --check . ../eval
	cd frontend && npm run lint && npm run typecheck

test: ## Backend unit tests with coverage (+ frontend unit tests)
	cd backend && pytest --cov -m "not integration"
	cd frontend && npm run test -- --run

test-integration: ## Backend integration tests (needs `make infra`)
	cd backend && pytest -m integration

infra: ## Start only PostgreSQL + Redis for local development
	docker compose up -d postgres redis

api: ## Run the API locally with auto-reload
	cd backend && alembic upgrade head && uvicorn app.main:app --reload --port 8000

worker: ## Run a worker locally
	cd backend && rq worker ingestion research --with-scheduler

web: ## Run the frontend dev server
	cd frontend && npm run dev

migration: ## Create a migration: make migration m="add reports table"
	cd backend && alembic revision --autogenerate -m "$(m)"

openapi: ## Regenerate docs/api/openapi.yaml (commit the result)
	cd backend && $(PY) scripts/export_openapi.py --out ../docs/api/openapi.yaml

up: ## Start the full stack
	docker compose up -d --build

down: ## Stop the full stack
	docker compose down

# Evaluation
EVAL_ARGS ?=

eval: ## Offline mock evaluation on dataset v0 (not quality scoring)
	$(PY) -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode mock $(EVAL_ARGS)

eval-live: ## Live evaluation with Gemini Judge. See eval/README.md for environment and options.
	$(PY) -m eval.run_eval --dataset eval/datasets/v0/questions.jsonl --mode live $(EVAL_ARGS)

eval-v1: ## Offline mock evaluation on dataset v1 (not quality scoring)
	$(PY) -m eval.run_eval --dataset eval/datasets/v1/questions.jsonl --mode mock $(EVAL_ARGS)

eval-v1-live: ## Live evaluation on dataset v1
	$(PY) -m eval.run_eval --dataset eval/datasets/v1/questions.jsonl --mode live $(EVAL_ARGS)

.PHONY: help install lint test test-integration infra api worker web migration openapi up down eval eval-live eval-v1 eval-v1-live