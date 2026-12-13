"""Settings loaded from environment variables (12-factor). Secrets are never hard-coded."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    cors_origins: list[str] = ["http://localhost:5173"]

    database_url: str = "postgresql+psycopg://era:era@localhost:5432/era"
    redis_url: str = "redis://localhost:6379/0"

    # Auth (FR-01, NFR-05)
    jwt_secret: SecretStr = SecretStr("change-me")
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_expire_minutes: int = 60

    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = Field(default=10, ge=1)
    rate_limit_write_per_minute: int = Field(default=60, ge=1)

    # Uploads (FR-02)
    upload_dir: Path = Path("var/uploads")
    max_upload_mb: int = 20
    allowed_extensions: tuple[str, ...] = (".pdf", ".docx", ".md")

    # AI (FR-05)
    llm_provider: Literal["mock", "gemini"] = "mock"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = Field(default=45, gt=0, le=120)
    # Proposed in ADR-0003: at most one retry inside the adapter (two API calls total).
    llm_max_retries: int = Field(default=1, ge=0, le=1)
    llm_retry_backoff_seconds: float = Field(default=2, gt=0, le=10)

    gemini_api_key: SecretStr | None = None

    # Embedding (ERA-11)
    embedding_provider: Literal["gemini", "local"] = "local"
    embedding_model: str = "gemini-embedding-2"  # gemini only
    local_embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dim: int = 384  # must match Vector(384)
    embedding_max_texts_per_minute: int = 80  # gemini only

    # Jobs (NFR-04)
    job_max_retries: int = 2

    # Document Chunking (FR-02)
    chunk_strategy: Literal["baseline", "advanced"] = "advanced"
    chunk_size: int = 1000
    chunk_overlap: int = 150

    @model_validator(mode="after")
    def _check_jwt_secret(self) -> Settings:
        secret = self.jwt_secret.get_secret_value()
        if self.app_env == "prod" and (len(secret.encode()) < 32 or "change-me" in secret.lower()):
            raise ValueError("JWT_SECRET must be a random value of at least 32 bytes in prod")
        return self

    @model_validator(mode="after")
    def _check_chunk_params(self) -> Settings:
        if self.chunk_size <= 0:
            raise ValueError("CHUNK_SIZE must be > 0")
        if not 0 <= self.chunk_overlap < self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be >= 0 and < CHUNK_SIZE")
        return self

    # Retrieval (ERA-39)
    retrieval_top_k: int = Field(default=5, gt=0)
    retrieval_candidate_k: int = Field(default=20, gt=0)
    retrieval_rrf_k: int = Field(default=60, gt=0)

    # Stage-2 Cross-Encoder Reranker (ADR-0011, ERA-90): disabled by default on CPU/CI,
    # enabled via docker-compose.cuda.yml (or RERANKER_ENABLED=true in .env) on GPU hosts.
    reranker_enabled: bool = False
    reranker_model: str = "BAAI/bge-reranker-v2-m3"

    # Limit Evidence (ERA-61, raised from 10 to 15 in ERA-90)
    research_max_evidence: int = Field(default=15, ge=5)

    # Neighbor Chunk Expansion (ERA-91): pull consecutive chunks after top hits.
    research_neighbor_after: int = Field(default=1, ge=0, le=2)
    research_max_neighbor_chunks: int = Field(default=6, ge=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
