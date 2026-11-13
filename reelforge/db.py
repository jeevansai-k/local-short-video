"""SQLite storage for operational state: job queue, events, model-scan cache,
downloads, performance statistics and runtime settings.

Story content itself lives as JSON inside the project folders.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at REAL
    );
    CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY,
        project TEXT,
        story TEXT,
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        plan TEXT NOT NULL DEFAULT '{}',
        current_stage TEXT,
        stage_progress REAL NOT NULL DEFAULT 0,
        overall_progress REAL NOT NULL DEFAULT 0,
        message TEXT,
        control TEXT,
        error TEXT,
        eta_seconds REAL,
        model TEXT,
        priority INTEGER NOT NULL DEFAULT 0,
        attempt INTEGER NOT NULL DEFAULT 0,
        worker_id TEXT,
        created_at REAL,
        started_at REAL,
        updated_at REAL,
        finished_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, priority, created_at);
    CREATE INDEX IF NOT EXISTS idx_jobs_story ON jobs(project, story);
    CREATE TABLE IF NOT EXISTS job_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT,
        ts REAL NOT NULL,
        type TEXT NOT NULL,
        stage TEXT,
        level TEXT,
        message TEXT,
        data TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_events_job ON job_events(job_id, id);
    CREATE TABLE IF NOT EXISTS worker_status (
        worker_id TEXT PRIMARY KEY,
        pid INTEGER,
        started_at REAL,
        last_seen REAL,
        state TEXT,
        current_job TEXT,
        loaded_model TEXT,
        info TEXT
    );
    CREATE TABLE IF NOT EXISTS model_folders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        path TEXT NOT NULL UNIQUE,
        label TEXT,
        added_at REAL,
        last_scan_at REAL,
        enabled INTEGER NOT NULL DEFAULT 1,
        builtin INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS models (
        id TEXT PRIMARY KEY,
        folder_id INTEGER,
        path TEXT NOT NULL,
        size INTEGER,
        mtime REAL,
        data TEXT NOT NULL,
        scanned_at REAL
    );
    CREATE INDEX IF NOT EXISTS idx_models_folder ON models(folder_id);
    CREATE TABLE IF NOT EXISTS downloads (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        url TEXT,
        dest TEXT,
        total INTEGER,
        downloaded INTEGER NOT NULL DEFAULT 0,
        sha256 TEXT,
        data TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        created_at REAL,
        updated_at REAL
    );
    CREATE TABLE IF NOT EXISTS perf_stats (
        key TEXT PRIMARY KEY,
        ema REAL NOT NULL,
        count INTEGER NOT NULL DEFAULT 0,
        updated_at REAL
    );
    """,
]


class Database:
    """Thread-safe SQLite access (one connection per thread, WAL mode)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._migrate_lock = threading.Lock()
        self.migrate()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15.0, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = self._connect()
            self._local.conn = c
        return c

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None

    def migrate(self) -> None:
        with self._migrate_lock:
            conn = self._connect()
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
                    conn.executescript(script)
                    conn.execute(f"PRAGMA user_version={i}")
            finally:
                conn.close()

    # ---------------------------------------------------------------- helpers
    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    @contextmanager
    def transaction(self, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")

    # --------------------------------------------------------------- settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.query_one("SELECT value FROM settings WHERE key=?", (key,))
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, json.dumps(value), time.time()),
        )

    # ------------------------------------------------------------ perf stats
    def perf_get(self, key: str) -> float | None:
        row = self.query_one("SELECT ema FROM perf_stats WHERE key=?", (key,))
        return float(row["ema"]) if row else None

    def perf_record(self, key: str, seconds: float, alpha: float = 0.35) -> None:
        if seconds <= 0:
            return
        with self.transaction():
            row = self.conn.execute("SELECT ema, count FROM perf_stats WHERE key=?", (key,)).fetchone()
            if row:
                ema = (1 - alpha) * float(row["ema"]) + alpha * seconds
                self.conn.execute(
                    "UPDATE perf_stats SET ema=?, count=count+1, updated_at=? WHERE key=?",
                    (ema, time.time(), key),
                )
            else:
                self.conn.execute(
                    "INSERT INTO perf_stats(key, ema, count, updated_at) VALUES(?,?,1,?)",
                    (key, seconds, time.time()),
                )


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default
