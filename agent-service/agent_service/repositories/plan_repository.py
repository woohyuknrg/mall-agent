from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from agent_service.models.plan import PlanContextSnapshot, PurchasePlan

PLAN_TABLE = "purchase_plans"
CACHE_TABLE = "plan_context_cache"
EVENT_TABLE = "purchase_plan_events"


class PlanVersionConflictError(RuntimeError):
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
        CREATE TABLE IF NOT EXISTS {PLAN_TABLE} (
            plan_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            status TEXT NOT NULL,
            version INTEGER NOT NULL,
            spec_version INTEGER NOT NULL,
            category TEXT,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_purchase_plan_conversation
        ON {PLAN_TABLE} (conversation_id, user_id, updated_at DESC)
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {CACHE_TABLE} (
            cache_key TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            source TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT,
            error TEXT,
            fetched_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_plan_cache_plan
        ON {CACHE_TABLE} (plan_id, user_id)
        """
    )
    connection.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {EVENT_TABLE} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def get_plan(db_path: Path, plan_id: str, user_id: str) -> PurchasePlan | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"SELECT payload_json FROM {PLAN_TABLE} WHERE plan_id = ? AND user_id = ?",
            (plan_id, user_id),
        ).fetchone()
        return PurchasePlan.model_validate_json(row["payload_json"]) if row else None


def get_latest_plan(
    db_path: Path,
    conversation_id: str,
    user_id: str,
) -> PurchasePlan | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"""
            SELECT payload_json FROM {PLAN_TABLE}
            WHERE conversation_id = ? AND user_id = ? AND status != 'cancelled'
            ORDER BY updated_at DESC, version DESC
            LIMIT 1
            """,
            (conversation_id, user_id),
        ).fetchone()
        return PurchasePlan.model_validate_json(row["payload_json"]) if row else None


def create_plan(db_path: Path, plan: PurchasePlan) -> PurchasePlan:
    now = _utc_now()
    committed = plan.model_copy(update={"version": 1, "created_at": now, "updated_at": now})
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        connection.execute(
            f"""
            INSERT INTO {PLAN_TABLE}
                (plan_id, conversation_id, user_id, status, version, spec_version,
                 category, payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                committed.plan_id,
                committed.conversation_id,
                committed.user_id,
                committed.status,
                committed.version,
                committed.spec_version,
                committed.category,
                committed.model_dump_json(),
                now,
                now,
            ),
        )
        connection.execute(
            f"INSERT INTO {EVENT_TABLE} (plan_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
            (committed.plan_id, "plan_created", committed.model_dump_json(), now),
        )
        connection.commit()
    return committed


def save_plan(
    db_path: Path,
    plan: PurchasePlan,
    *,
    expected_version: int,
    event_type: str = "plan_updated",
) -> PurchasePlan:
    now = _utc_now()
    committed = plan.model_copy(update={"version": expected_version + 1, "updated_at": now})
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        cursor = connection.execute(
            f"""
            UPDATE {PLAN_TABLE}
            SET status = ?, version = ?, spec_version = ?, category = ?, payload_json = ?, updated_at = ?
            WHERE plan_id = ? AND user_id = ? AND version = ?
            """,
            (
                committed.status,
                committed.version,
                committed.spec_version,
                committed.category,
                committed.model_dump_json(),
                now,
                committed.plan_id,
                committed.user_id,
                expected_version,
            ),
        )
        if cursor.rowcount == 0:
            connection.rollback()
            raise PlanVersionConflictError("采购 Plan 已被更新，请刷新后重试")
        connection.execute(
            f"INSERT INTO {EVENT_TABLE} (plan_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
            (committed.plan_id, event_type, committed.model_dump_json(), now),
        )
        connection.commit()
    return committed


def get_context_snapshot(
    db_path: Path,
    cache_key: str,
    user_id: str,
) -> PlanContextSnapshot | None:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        row = connection.execute(
            f"SELECT * FROM {CACHE_TABLE} WHERE cache_key = ? AND user_id = ?",
            (cache_key, user_id),
        ).fetchone()
        if not row:
            return None
        return PlanContextSnapshot(
            cache_key=row["cache_key"],
            plan_id=row["plan_id"],
            user_id=row["user_id"],
            source=row["source"],
            status=row["status"],
            payload=json.loads(row["payload_json"]) if row["payload_json"] else None,
            error=row["error"],
            fetched_at=row["fetched_at"],
            expires_at=row["expires_at"],
        )


def save_context_snapshot(db_path: Path, snapshot: PlanContextSnapshot) -> PlanContextSnapshot:
    with _connect(db_path) as connection:
        _ensure_schema(connection)
        connection.execute(
            f"""
            INSERT INTO {CACHE_TABLE}
                (cache_key, plan_id, user_id, source, status, payload_json, error, fetched_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                plan_id=excluded.plan_id,
                user_id=excluded.user_id,
                source=excluded.source,
                status=excluded.status,
                payload_json=excluded.payload_json,
                error=excluded.error,
                fetched_at=excluded.fetched_at,
                expires_at=excluded.expires_at
            """,
            (
                snapshot.cache_key,
                snapshot.plan_id,
                snapshot.user_id,
                snapshot.source,
                snapshot.status,
                json.dumps(snapshot.payload, ensure_ascii=False)
                if snapshot.payload is not None
                else None,
                snapshot.error,
                snapshot.fetched_at,
                snapshot.expires_at,
            ),
        )
        connection.commit()
    return snapshot
