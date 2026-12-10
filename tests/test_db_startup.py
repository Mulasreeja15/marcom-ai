"""Regression: startup must initialise a persistent schema before RAG ingestion.

Bug: a blank `MARCOM_DB=` line in .env resolved db_path to "", and sqlite3.connect("")
opens a private temp database per connection, so `rag.ingest_folder()` failed with
"no such table: documents" right after `db.init_db()`.
"""
import sqlite3

import pytest

from app import config, db, rag


@pytest.fixture()
def fresh_env(tmp_path, monkeypatch):
    def use(path):
        monkeypatch.setenv("MARCOM_DB", str(path))
        monkeypatch.setenv("MARCOM_SEED", "0")
        config.reload_settings()
    yield use
    config.reload_settings()


def test_blank_env_values_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("MARCOM_DB", "")
    monkeypatch.setenv("WRIKE_TOKEN", "   ")
    s = config.reload_settings()
    assert s.db_path == str(config.ROOT / "data" / "marcom.db")
    assert s.wrike_token == "mock-wrike-token"
    config.reload_settings()


@pytest.mark.parametrize("bad", [":memory:"])
def test_init_db_rejects_non_persistent_path(monkeypatch, bad):
    monkeypatch.setenv("MARCOM_DB", bad)
    config.reload_settings()
    try:
        with pytest.raises(RuntimeError, match="not a persistent database path"):
            db.init_db()
    finally:
        monkeypatch.undo()
        config.reload_settings()


def test_app_startup_with_fresh_database(tmp_path, fresh_env):
    path = tmp_path / "nested" / "fresh.db"   # neither the file nor its folder exists yet
    fresh_env(path)
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert db.REQUIRED_TABLES <= tables
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] >= 1


def test_check_llm_init_sequence_on_fresh_database(tmp_path, fresh_env):
    """Same sequence scripts/check_llm.py runs before talking to the LLM."""
    fresh_env(tmp_path / "check.db")
    db.init_db()
    assert rag.ingest_folder() >= 1
    rag.rebuild()
    assert rag.ingest_folder() == 0  # idempotent


def test_init_db_is_non_destructive_on_existing_database(tmp_path, fresh_env):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:  # an older DB: some tables missing, with user data
        conn.execute("CREATE TABLE campaigns (id TEXT PRIMARY KEY, name TEXT NOT NULL, product TEXT, audience TEXT,"
                     " objective TEXT, key_messages TEXT, channels TEXT, budget REAL, region TEXT, start_date TEXT,"
                     " end_date TEXT, owner TEXT, status TEXT NOT NULL, plan TEXT, wrike_folder_id TEXT,"
                     " created_at TEXT, updated_at TEXT)")
        conn.execute("INSERT INTO campaigns (id, name, status) VALUES ('cmp_keep', 'Keep me', 'draft')")
    fresh_env(path)
    db.init_db()
    db.init_db()
    assert db.one("SELECT name FROM campaigns WHERE id = 'cmp_keep'")["name"] == "Keep me"
    assert rag.ingest_folder() >= 1
