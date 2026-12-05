"""S2-01: the Alembic migration builds the schema of Design Doc Section 6 on a new PostgreSQL."""

from __future__ import annotations

import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text

from app.models import Base

pytestmark = pytest.mark.integration

TABLES = {"users", "collections", "documents", "chunks", "research_jobs"}


def test_upgrade_creates_schema(migrated_engine) -> None:  # type: ignore[no-untyped-def]
    insp = inspect(migrated_engine)
    assert set(insp.get_table_names()) >= TABLES
    with migrated_engine.connect() as conn:
        assert conn.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")) == 1
        dim = conn.scalar(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
            )
        )
    assert dim == "vector(384)"


def test_models_and_migration_are_in_sync(migrated_engine) -> None:  # type: ignore[no-untyped-def]
    """Same check as `alembic check`: a model change without a migration fails here."""
    with migrated_engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_downgrade_removes_everything_and_upgrade_again(make_database, run_alembic) -> None:  # type: ignore[no-untyped-def]
    engine = make_database()
    run_alembic(engine, "upgrade", "head")
    run_alembic(engine, "downgrade", "base")

    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    with engine.connect() as conn:
        enums = conn.scalars(
            text("SELECT typname FROM pg_type WHERE typname IN ('document_status', 'job_status')")
        ).all()
    assert enums == []

    run_alembic(engine, "upgrade", "head")
    assert set(inspect(engine).get_table_names()) >= TABLES
    engine.dispose()


def test_0003_timing_columns_keep_existing_research_jobs(make_database, run_alembic) -> None:  # type: ignore[no-untyped-def]
    engine = make_database()
    run_alembic(engine, "upgrade", "0002")
    ids = {name: uuid.uuid4() for name in ("user", "collection", "job")}
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (id, email, password_hash) VALUES (:user, 'a@x.io', 'h')"),
            ids,
        )
        conn.execute(
            text("INSERT INTO collections (id, owner_id, name) VALUES (:collection, :user, 'C')"),
            ids,
        )
        conn.execute(
            text(
                "INSERT INTO research_jobs (id, owner_id, collection_id, question, status, "
                "attempts, steps, citations, report_markdown) VALUES (:job, :user, :collection, "
                "'PEP?', 'succeeded', 1, '[]', '[]', '## Tóm tắt')"
            ),
            ids,
        )
    select_job = text("SELECT question, status, attempts, report_markdown FROM research_jobs")
    with engine.connect() as conn:
        before = conn.execute(select_job).one()

    run_alembic(engine, "upgrade", "head")
    with engine.connect() as conn:
        assert conn.execute(select_job).one() == before
        timing = text("SELECT started_at, finished_at, processing_ms FROM research_jobs")
        assert conn.execute(timing).one() == (None, None, 0)

    run_alembic(engine, "downgrade", "0002")
    columns = {column["name"] for column in inspect(engine).get_columns("research_jobs")}
    assert not columns & {"started_at", "finished_at", "processing_ms"}
    with engine.connect() as conn:
        assert conn.execute(select_job).one() == before
    engine.dispose()
