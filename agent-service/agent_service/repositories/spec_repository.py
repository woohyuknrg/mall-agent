from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from agent_service.models.spec import ProcurementSpec
from agent_service.repositories.conversation_repository import (
    META_TABLE,
    ConversationAccessError,
)

SPEC_TABLE = "procurement_spec_snapshots"


class SpecVersionConflictError(RuntimeError):
    pass


def _connect(db_path: Path) -> sqlite3.Connection:
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path), timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass
    return connection


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SPEC_TABLE} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            spec_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            turn INTEGER NOT NULL,
            source_message TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (conversation_id, version),
            UNIQUE (conversation_id, turn)
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_procurement_spec_conversation_user
        ON {SPEC_TABLE} (conversation_id, user_id, version DESC)
        """
    )


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def get_latest_spec(
    db_path: Path,
    conversation_id: str,
    user_id: str,
) -> ProcurementSpec | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"""
            SELECT snapshot_json FROM {SPEC_TABLE}
            WHERE conversation_id = ? AND user_id = ?
            ORDER BY version DESC
            LIMIT 1
            """,
            (conversation_id, user_id),
        ).fetchone()
        return ProcurementSpec.model_validate_json(row["snapshot_json"]) if row else None


def list_spec_snapshots(
    db_path: Path,
    conversation_id: str,
    user_id: str,
) -> list[ProcurementSpec]:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        rows = connection.execute(
            f"""
            SELECT snapshot_json FROM {SPEC_TABLE}
            WHERE conversation_id = ? AND user_id = ?
            ORDER BY version ASC
            """,
            (conversation_id, user_id),
        ).fetchall()
        return [ProcurementSpec.model_validate_json(row["snapshot_json"]) for row in rows]


def save_spec_snapshot(
    db_path: Path,
    *,
    user_id: str,
    snapshot: ProcurementSpec,
    source_message: str,
) -> ProcurementSpec:
    connection = _connect(db_path)
    try:
        _ensure_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        if _table_exists(connection, META_TABLE):
            owner = connection.execute(
                f"SELECT user_id FROM {META_TABLE} WHERE conversation_id = ?",
                (snapshot.conversation_id,),
            ).fetchone()
            if owner and owner["user_id"] != user_id:
                raise ConversationAccessError("conversation belongs to another user")

        latest = connection.execute(
            f"""
            SELECT spec_id, user_id, version, turn FROM {SPEC_TABLE}
            WHERE conversation_id = ?
            ORDER BY version DESC
            LIMIT 1
            """,
            (snapshot.conversation_id,),
        ).fetchone()
        if latest and latest["user_id"] != user_id:
            raise ConversationAccessError("conversation belongs to another user")

        latest_version = int(latest["version"]) if latest else 0
        if snapshot.version != latest_version + 1:
            raise SpecVersionConflictError("SPEC 已被另一轮对话更新，请重试")
        if latest and snapshot.spec_id != latest["spec_id"]:
            raise SpecVersionConflictError("SPEC 标识与上一版不一致")

        now = _utc_now()
        committed = snapshot.model_copy(update={"version": latest_version + 1, "updated_at": now})
        connection.execute(
            f"""
            INSERT INTO {SPEC_TABLE}
                (spec_id, conversation_id, user_id, version, turn, source_message,
                 snapshot_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                committed.spec_id,
                committed.conversation_id,
                user_id,
                committed.version,
                committed.turn,
                source_message,
                committed.model_dump_json(),
                now,
            ),
        )
        connection.commit()
        return committed
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
