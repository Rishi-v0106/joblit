"""SQLite persistence. Postgres + pgvector in production; SQLite keeps the
prototype at zero infrastructure. The schema mirrors the spec so migrating is
mechanical."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS resumes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    filename TEXT,
    raw_text TEXT,
    parsed_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id TEXT PRIMARY KEY,
    resume_id INTEGER,
    data TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT, source_job_id TEXT, url TEXT,
    title TEXT, company TEXT, location TEXT, work_mode TEXT,
    description TEXT,
    salary_min REAL, salary_max REAL, currency TEXT,
    employment_type TEXT, posted_at TEXT,
    content_hash TEXT UNIQUE,
    first_seen_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS job_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    job_id INTEGER NOT NULL,
    vector_score REAL, rubric_score REAL, final_score REAL,
    reasoning TEXT, gaps TEXT,
    status TEXT DEFAULT 'new',
    notified_at TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, job_id)
);

CREATE TABLE IF NOT EXISTS critiques (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL, resume_id INTEGER, job_id INTEGER,
    data TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL, kind TEXT, payload TEXT,
    read INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT, agent TEXT, model TEXT,
    input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0, latency_ms INTEGER,
    status TEXT, error TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS llm_cache (
    prompt_hash TEXT PRIMARY KEY,
    response TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


_DB_PATH = config.DB_PATH


def db_path() -> str:
    return _DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass  # some mounts reject WAL; rollback journal is fine for a prototype
    return conn


@contextmanager
def cursor():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Apply the schema, relocating the database if the configured location
    cannot host SQLite. Network shares, some FUSE mounts and cloud-sync folders
    (Dropbox, OneDrive) reject the file locking SQLite requires -- refusing to
    boot over that is a worse outcome than moving the file."""
    global _DB_PATH
    try:
        with cursor() as conn:
            conn.executescript(SCHEMA)
        return
    except sqlite3.OperationalError as exc:
        fallback = str(Path(tempfile.gettempdir()) / "jobpilot.db")
        if _DB_PATH == fallback:
            raise
        print(f"[jobpilot] {_DB_PATH} cannot host SQLite ({exc}); "
              f"using {fallback} instead", file=sys.stderr)
        _DB_PATH = fallback
        with cursor() as conn:
            conn.executescript(SCHEMA)


def loads(value, default=None) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
