# Multi-stage backend image:
# - target `api`: chỉ cài thư viện nhẹ cho FastAPI + Alembic (không kéo PyTorch).
# - target `worker`: cài thêm PyTorch (mặc định CPU, đổi qua CUDA bằng build arg) + sentence-transformers.
FROM python:3.11-slim AS deps-api
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    HF_HOME=/app/var/hf_cache
WORKDIR /app

# Cài trước toàn bộ thư viện bên thứ ba để tận dụng Docker layer cache khi sửa code trong app/workers.
COPY pyproject.toml ./
RUN mkdir -p app workers \
    && pip install ".[ingest,llm]" \
    && pip uninstall -y era-backend \
    && rm -rf app workers

FROM deps-api AS deps-worker
ARG PYTORCH_VARIANT=cpu
RUN mkdir -p app workers \
    && pip install --index-url "https://download.pytorch.org/whl/${PYTORCH_VARIANT}" torch \
    && pip install ".[embeddings]" \
    && pip uninstall -y era-backend \
    && rm -rf app workers

FROM deps-api AS api
COPY pyproject.toml alembic.ini ./
COPY app ./app
COPY workers ./workers
COPY migrations ./migrations
COPY scripts ./scripts
RUN pip install --no-deps . \
    && useradd --create-home appuser \
    && mkdir -p /app/var/uploads /app/var/hf_cache \
    && chown -R appuser:appuser /app
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)" || exit 1
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]

FROM deps-worker AS worker
COPY pyproject.toml alembic.ini ./
COPY app ./app
COPY workers ./workers
COPY migrations ./migrations
COPY scripts ./scripts
RUN pip install --no-deps . \
    && useradd --create-home appuser \
    && mkdir -p /app/var/uploads /app/var/hf_cache \
    && chown -R appuser:appuser /app
USER appuser
CMD ["rq", "worker", "ingestion", "research", "--url", "redis://redis:6379/0", "--with-scheduler", "--worker-class", "workers.reconciler.ReconcilingWorker"]
