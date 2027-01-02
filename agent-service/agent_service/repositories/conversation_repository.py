from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from agent_service.models.chat import ConversationSummary

META_TABLE = "chat_conversation_meta"


class ConversationAccessError(PermissionError):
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
        CREATE TABLE IF NOT EXISTS {META_TABLE} (
            conversation_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            preview TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_chat_conversation_user_updated
        ON {META_TABLE} (user_id, updated_at DESC)
        """
    )
    connection.commit()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _collapse_text(value: str) -> str:
    return " ".join(value.split())


def derive_title(message: str, max_length: int = 36) -> str:
    normalized = _collapse_text(message)
    if len(normalized) <= max_length:
        return normalized or "新对话"
    return f"{normalized[: max_length - 1].rstrip()}…"


def derive_preview(message: str, max_length: int = 76) -> str:
    normalized = _collapse_text(message)
    if len(normalized) <= max_length:
        return normalized
    return f"{normalized[: max_length - 1].rstrip()}…"


def _row_to_summary(row: sqlite3.Row) -> ConversationSummary:
    return ConversationSummary(
        conversation_id=row["conversation_id"],
        title=row["title"],
        preview=row["preview"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def get_owner(db_path: Path, conversation_id: str) -> str | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"SELECT user_id FROM {META_TABLE} WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        return str(row["user_id"]) if row else None


def claim_legacy_conversation(
    db_path: Path,
    conversation_id: str,
    user_id: str,
    *,
    title_source: str,
    preview: str = "",
) -> str:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"SELECT user_id, title FROM {META_TABLE} WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        if row:
            if row["user_id"] != user_id:
                raise ConversationAccessError("conversation belongs to another user")
            return str(row["title"])

        now = _utc_now()
        title = derive_title(title_source)
        connection.execute(
            f"""
            INSERT INTO {META_TABLE}
                (conversation_id, user_id, title, preview, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (conversation_id, user_id, title, derive_preview(preview), now, now),
        )
        connection.commit()
        return title


def record_turn(
    db_path: Path,
    conversation_id: str,
    user_id: str,
    *,
    message: str,
    output: str,
) -> str:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"SELECT user_id, title FROM {META_TABLE} WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        now = _utc_now()
        preview = derive_preview(output)
        if row:
            if row["user_id"] != user_id:
                raise ConversationAccessError("conversation belongs to another user")
            connection.execute(
                f"""
                UPDATE {META_TABLE}
                SET preview = ?, updated_at = ?
                WHERE conversation_id = ? AND user_id = ?
                """,
                (preview, now, conversation_id, user_id),
            )
            connection.commit()
            return str(row["title"])

        title = derive_title(message)
        connection.execute(
            f"""
            INSERT INTO {META_TABLE}
                (conversation_id, user_id, title, preview, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (conversation_id, user_id, title, preview, now, now),
        )
        connection.commit()
        return title


def list_conversations(db_path: Path, user_id: str) -> list[ConversationSummary]:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        rows = connection.execute(
            f"""
            SELECT conversation_id, title, preview, created_at, updated_at
            FROM {META_TABLE}
            WHERE user_id = ?
            ORDER BY updated_at DESC, conversation_id DESC
            """,
            (user_id,),
        ).fetchall()
        return [_row_to_summary(row) for row in rows]


def get_conversation(
    db_path: Path,
    conversation_id: str,
    user_id: str,
) -> ConversationSummary | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"""
            SELECT conversation_id, title, preview, created_at, updated_at
            FROM {META_TABLE}
            WHERE conversation_id = ? AND user_id = ?
            """,
            (conversation_id, user_id),
        ).fetchone()
        return _row_to_summary(row) if row else None


def rename_conversation(
    db_path: Path,
    conversation_id: str,
    user_id: str,
    title: str,
) -> ConversationSummary | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        cursor = connection.execute(
            f"""
            UPDATE {META_TABLE}
            SET title = ?, updated_at = ?
            WHERE conversation_id = ? AND user_id = ?
            """,
            (title, _utc_now(), conversation_id, user_id),
        )
        if cursor.rowcount == 0:
            connection.rollback()
            return None
        connection.commit()
    return get_conversation(db_path, conversation_id, user_id)


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def delete_conversation(db_path: Path, conversation_id: str, user_id: str) -> bool:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            f"""
            SELECT user_id FROM {META_TABLE}
            WHERE conversation_id = ? AND user_id = ?
            """,
            (conversation_id, user_id),
        ).fetchone()
        if row is None:
            connection.rollback()
            return False

        if _table_exists(connection, "agent_messages"):
            connection.execute(
                "DELETE FROM agent_messages WHERE session_id = ?",
                (conversation_id,),
            )
        if _table_exists(connection, "agent_sessions"):
            connection.execute(
                "DELETE FROM agent_sessions WHERE session_id = ?",
                (conversation_id,),
            )
        if _table_exists(connection, "procurement_spec_snapshots"):
            connection.execute(
                "DELETE FROM procurement_spec_snapshots WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        if _table_exists(connection, "purchase_plans"):
            plan_ids = [
                row["plan_id"]
                for row in connection.execute(
                    "SELECT plan_id FROM purchase_plans WHERE conversation_id = ? AND user_id = ?",
                    (conversation_id, user_id),
                ).fetchall()
            ]
            if _table_exists(connection, "plan_context_cache"):
                for plan_id in plan_ids:
                    connection.execute(
                        "DELETE FROM plan_context_cache WHERE plan_id = ? AND user_id = ?",
                        (plan_id, user_id),
                    )
            connection.execute(
                "DELETE FROM purchase_plans WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        if _table_exists(connection, "purchase_plan_events"):
            connection.execute(
                """DELETE FROM purchase_plan_events WHERE plan_id NOT IN
                   (SELECT plan_id FROM purchase_plans)"""
            )
        if _table_exists(connection, "spec_recommendation_runs"):
            connection.execute(
                "DELETE FROM spec_recommendation_runs WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        connection.execute(
            f"DELETE FROM {META_TABLE} WHERE conversation_id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        connection.commit()
        return True
