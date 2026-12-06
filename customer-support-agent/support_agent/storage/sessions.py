"""SQLite-backed multi-turn conversation history store (FR-07, NFR-03)."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from support_agent.llm.base import Message
from support_agent.tracing import redact_emails

DEFAULT_SESSIONS_DB_PATH = "var/sessions.db"

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS session_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""

_CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_session_messages_session_id
    ON session_messages (session_id, id)
"""

_CREATE_ROLE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_session_messages_session_role_id
    ON session_messages (session_id, role, id)
"""


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def resolve_sessions_db_path() -> Path:
    raw = os.getenv("SESSIONS_DB_PATH", DEFAULT_SESSIONS_DB_PATH).strip()
    return Path(raw or DEFAULT_SESSIONS_DB_PATH)


class SQLiteSessionStore:
    """Persistent session history store keyed by session_id."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else resolve_sessions_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_CREATE_TABLE_SQL)
            conn.execute(_CREATE_INDEX_SQL)
            conn.execute(_CREATE_ROLE_INDEX_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def history(self, session_id: str, max_turns: int) -> list[Message]:
        """Return messages for the last `max_turns` user turns of `session_id`."""
        if max_turns <= 0:
            return []
        with self._connect() as conn:
            cutoff = conn.execute(
                """
                SELECT id FROM session_messages
                WHERE session_id = ? AND role = 'user'
                ORDER BY id DESC
                LIMIT 1 OFFSET ?
                """,
                (session_id, max_turns - 1),
            ).fetchone()
            if cutoff is not None:
                rows = conn.execute(
                    """
                    SELECT role, content FROM session_messages
                    WHERE session_id = ? AND id >= ?
                    ORDER BY id ASC
                    """,
                    (session_id, int(cutoff["id"])),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT role, content FROM session_messages
                    WHERE session_id = ?
                    ORDER BY id ASC
                    """,
                    (session_id,),
                ).fetchall()
        return [Message(row["role"], row["content"]) for row in rows]

    def get_recent_turns(self, session_id: str, max_turns: int) -> list[dict[str, str]]:
        """Return recent history as plain role/content dicts for prompt injection."""
        return [{"role": m.role, "content": m.content} for m in self.history(session_id, max_turns)]

    def append(self, session_id: str, *messages: Message) -> None:
        """Persist one or more messages for `session_id` with email redaction."""
        if not messages:
            return
        now = _utc_now_iso()
        rows = [(session_id, msg.role, str(redact_emails(msg.content)), now) for msg in messages]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO session_messages (session_id, role, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )

    def append_turn(self, session_id: str, user_msg: str, assistant_msg: str) -> None:
        """Convenience helper to append a single user + assistant turn."""
        self.append(session_id, Message("user", user_msg), Message("assistant", assistant_msg))

    def clear(self, session_id: str) -> int:
        """Delete all stored turns for `session_id`; returns deleted row count."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM session_messages WHERE session_id = ?",
                (session_id,),
            )
            return int(cur.rowcount)
