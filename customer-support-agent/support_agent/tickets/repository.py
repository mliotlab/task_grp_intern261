"""SQLite persistence layer for support and handoff tickets (ADR-0005)."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from support_agent.tickets.schemas import (
    TicketCategory,
    TicketPriority,
    TicketRecord,
    TicketStatus,
)

DEFAULT_TICKETS_DB_PATH = "var/tickets.db"

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS tickets (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    is_handoff INTEGER NOT NULL DEFAULT 0,
    conversation_summary TEXT,
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def resolve_tickets_db_path() -> Path:
    raw = os.getenv("TICKETS_DB_PATH", DEFAULT_TICKETS_DB_PATH).strip()
    return Path(raw or DEFAULT_TICKETS_DB_PATH)


class TicketRepository:
    """Pure SQLite CRUD repository; contains no HTTP or business logic."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else resolve_tickets_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_CREATE_TABLE_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _to_record(row: sqlite3.Row) -> TicketRecord:
        return TicketRecord(
            ticket_id=row["ticket_id"],
            session_id=row["session_id"],
            category=TicketCategory(row["category"]),
            summary=row["summary"],
            priority=TicketPriority(row["priority"]),
            status=TicketStatus(row["status"]),
            is_handoff=bool(row["is_handoff"]),
            conversation_summary=row["conversation_summary"],
            idempotency_key=row["idempotency_key"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def next_sequence(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 AS nxt FROM tickets").fetchone()
            return int(row["nxt"])

    def insert(self, record: TicketRecord) -> TicketRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tickets (
                    ticket_id, session_id, category, summary, priority, status,
                    is_handoff, conversation_summary, idempotency_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.ticket_id,
                    record.session_id,
                    record.category.value,
                    record.summary,
                    record.priority.value,
                    record.status.value,
                    int(record.is_handoff),
                    record.conversation_summary,
                    record.idempotency_key,
                    record.created_at,
                    record.updated_at,
                ),
            )
        return record

    def create_atomic(
        self,
        *,
        session_id: str,
        category: TicketCategory,
        summary: str,
        priority: TicketPriority,
        status: TicketStatus,
        is_handoff: bool,
        conversation_summary: str | None,
        idempotency_key: str | None,
        created_at: str,
        updated_at: str,
    ) -> TicketRecord:
        """Atomically deduplicate by idempotency_key, allocate next TK-XXXXXX, and insert."""
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM tickets WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing is not None:
                    conn.execute("COMMIT")
                    return self._to_record(existing)

            row = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 AS nxt FROM tickets").fetchone()
            ticket_id = f"TK-{int(row['nxt']):06d}"

            conn.execute(
                """
                INSERT INTO tickets (
                    ticket_id, session_id, category, summary, priority, status,
                    is_handoff, conversation_summary, idempotency_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket_id,
                    session_id,
                    category.value,
                    summary,
                    priority.value,
                    status.value,
                    int(is_handoff),
                    conversation_summary,
                    idempotency_key,
                    created_at,
                    updated_at,
                ),
            )
            conn.execute("COMMIT")
            return TicketRecord(
                ticket_id=ticket_id,
                session_id=session_id,
                category=category,
                summary=summary,
                priority=priority,
                status=status,
                is_handoff=is_handoff,
                conversation_summary=conversation_summary,
                idempotency_key=idempotency_key,
                created_at=created_at,
                updated_at=updated_at,
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def find_by_idempotency_key(self, idempotency_key: str) -> TicketRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tickets WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            return self._to_record(row) if row else None

    def get_by_id(self, ticket_id: str) -> TicketRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            return self._to_record(row) if row else None

    def list_tickets(
        self,
        *,
        status: TicketStatus | None = None,
        priority: TicketPriority | None = None,
        is_handoff: bool | None = None,
    ) -> list[TicketRecord]:
        params = {
            "status": status.value if status is not None else None,
            "priority": priority.value if priority is not None else None,
            "is_handoff": int(is_handoff) if is_handoff is not None else None,
        }
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tickets
                WHERE (:status IS NULL OR status = :status)
                  AND (:priority IS NULL OR priority = :priority)
                  AND (:is_handoff IS NULL OR is_handoff = :is_handoff)
                ORDER BY seq DESC
                """,
                params,
            ).fetchall()
            return [self._to_record(row) for row in rows]

    def update_status(
        self, ticket_id: str, status: TicketStatus, updated_at: str
    ) -> TicketRecord | None:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status.value, updated_at, ticket_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            return self._to_record(row) if row else None
