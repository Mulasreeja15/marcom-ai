"""SQLite persistence (stdlib only). One short-lived connection per operation."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app import config

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, product TEXT, audience TEXT,
    objective TEXT, key_messages TEXT, channels TEXT, budget REAL, region TEXT,
    start_date TEXT, end_date TEXT, owner TEXT, status TEXT NOT NULL,
    plan TEXT, wrike_folder_id TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, channel TEXT NOT NULL,
    title TEXT, body TEXT, version INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL,
    compliance_score INTEGER, first_pass_score INTEGER, revisions INTEGER NOT NULL DEFAULT 0,
    requires_legal INTEGER NOT NULL DEFAULT 0, wrike_task_id TEXT,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY, asset_id TEXT, asset_version INTEGER, rule_id TEXT,
    severity TEXT, category TEXT, message TEXT, excerpt TEXT, suggestion TEXT,
    citation TEXT, source TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, campaign_id TEXT NOT NULL,
    stage INTEGER NOT NULL, stage_name TEXT NOT NULL, approver_role TEXT NOT NULL,
    status TEXT NOT NULL, decided_by TEXT, comment TEXT, asset_version INTEGER,
    created_at TEXT, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY, campaign_id TEXT, agent TEXT, action TEXT,
    detail TEXT, mode TEXT, duration_ms INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY, channel TEXT, target TEXT, subject TEXT, body TEXT,
    mode TEXT, status TEXT, error TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT, content TEXT NOT NULL,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS llm_usage (
    day TEXT NOT NULL, provider TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
    failures INTEGER NOT NULL DEFAULT 0, tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (day, provider)
);
CREATE TABLE IF NOT EXISTS embeddings (
    key TEXT PRIMARY KEY, model TEXT NOT NULL, vector TEXT NOT NULL
);
-- State of the MOCK Wrike API (not the platform's own data model)
CREATE TABLE IF NOT EXISTS wrike_folders (
    id TEXT PRIMARY KEY, title TEXT, description TEXT, project TEXT, created_date TEXT
);
CREATE TABLE IF NOT EXISTS wrike_tasks (
    id TEXT PRIMARY KEY, folder_id TEXT, title TEXT, description TEXT, status TEXT,
    importance TEXT, due_date TEXT, custom_status TEXT, created_date TEXT, updated_date TEXT
);
CREATE TABLE IF NOT EXISTS wrike_comments (
    id TEXT PRIMARY KEY, task_id TEXT, text TEXT, created_date TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _connect() -> sqlite3.Connection:
    path = config.settings.db_path
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    with _lock:
        conn = _connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


REQUIRED_TABLES = frozenset(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", SCHEMA))


def init_db() -> None:
    """Create any missing tables (idempotent, non-destructive: never drops or alters existing data).

    Verifies from a *separate* connection that the schema persisted, because each operation
    opens its own connection: a non-persistent path ("" or ":memory:") would give every
    connection a fresh empty database and fail later with a confusing "no such table".
    """
    path = config.settings.db_path
    if path in ("", ":memory:"):
        raise RuntimeError(f"MARCOM_DB={path!r} is not a persistent database path; "
                           "leave MARCOM_DB unset/blank for data/marcom.db or give a file path.")
    with connect() as conn:
        conn.executescript(SCHEMA)
    with connect() as conn:
        present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    missing = REQUIRED_TABLES - present
    if missing:
        raise RuntimeError(f"Database schema did not persist at {path!r}; missing tables: {sorted(missing)}")


JSON_COLUMNS = {"channels", "plan", "key_messages"}


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    out = dict(row)
    for k in JSON_COLUMNS & out.keys():
        if out[k]:
            try:
                out[k] = json.loads(out[k])
            except (TypeError, json.JSONDecodeError):
                pass
    return out


def query(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with connect() as conn:
        return [_row(r) for r in conn.execute(sql, params).fetchall()]


def one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    with connect() as conn:
        return _row(conn.execute(sql, params).fetchone())


def insert(table: str, data: dict[str, Any]) -> dict[str, Any]:
    data = {k: (json.dumps(v) if k in JSON_COLUMNS and not isinstance(v, str) and v is not None else v)
            for k, v in data.items()}
    cols = ", ".join(data)
    marks = ", ".join("?" for _ in data)
    with connect() as conn:
        conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(data.values()))
    return data


def update(table: str, row_id: str, data: dict[str, Any]) -> None:
    data = {k: (json.dumps(v) if k in JSON_COLUMNS and not isinstance(v, str) and v is not None else v)
            for k, v in data.items()}
    sets = ", ".join(f"{k} = ?" for k in data)
    with connect() as conn:
        conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*data.values(), row_id])


def execute(sql: str, params: tuple | list = ()) -> None:
    with connect() as conn:
        conn.execute(sql, params)
