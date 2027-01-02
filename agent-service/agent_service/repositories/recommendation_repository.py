from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from agent_service.models.plan import RecommendationTrace

RUN_TABLE = "spec_recommendation_runs"


def _connect(db_path: Path) -> sqlite3.Connection:
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path), timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass
    return connection


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {RUN_TABLE} (
            run_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            plan_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            spec_version INTEGER NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_recommendation_run_conversation
        ON {RUN_TABLE} (conversation_id, user_id, created_at DESC)
        """
    )


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def save_run(db_path: Path, trace: RecommendationTrace) -> RecommendationTrace:
    now = _utc_now()
    committed = trace.model_copy(update={"updated_at": now})
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        connection.execute(
            f"""
            INSERT INTO {RUN_TABLE}
                (run_id, conversation_id, plan_id, user_id, spec_version, status,
                 payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status=excluded.status,
                payload_json=excluded.payload_json,
                updated_at=excluded.updated_at
            """,
            (
                committed.run_id,
                committed.conversation_id,
                committed.plan_id,
                committed.user_id,
                committed.spec_version,
                committed.status,
                committed.model_dump_json(),
                committed.created_at,
                now,
            ),
        )
        connection.commit()
    return committed


def get_run(db_path: Path, run_id: str, user_id: str) -> RecommendationTrace | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"SELECT payload_json FROM {RUN_TABLE} WHERE run_id = ? AND user_id = ?",
            (run_id, user_id),
        ).fetchone()
        return RecommendationTrace.model_validate_json(row["payload_json"]) if row else None


def list_runs(
    db_path: Path,
    conversation_id: str,
    user_id: str,
) -> list[RecommendationTrace]:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        rows = connection.execute(
            f"""
            SELECT payload_json FROM {RUN_TABLE}
            WHERE conversation_id = ? AND user_id = ?
            ORDER BY created_at DESC
            """,
            (conversation_id, user_id),
        ).fetchall()
        return [RecommendationTrace.model_validate_json(row["payload_json"]) for row in rows]
