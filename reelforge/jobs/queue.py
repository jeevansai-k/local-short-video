"""SQLite-backed job queue shared by the API server and the worker process."""

from __future__ import annotations

import time
from typing import Any

from ..db import Database, dumps, loads
from ..errors import Conflict, NotFound
from ..util.ids import new_id

ACTIVE_STATES = ("queued", "running", "cancelling", "paused", "awaiting_approval", "blocked")
BUSY_STATES = ("queued", "running", "cancelling")
TERMINAL_STATES = ("completed", "failed", "cancelled", "interrupted")


def _decode(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    row = dict(row)
    row["plan"] = loads(row.get("plan"), {})
    row["error"] = loads(row.get("error"), None)
    return row


class JobQueue:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------------------------------------------------------- read
    def get(self, job_id: str) -> dict[str, Any] | None:
        return _decode(self.db.query_one("SELECT * FROM jobs WHERE id=?", (job_id,)))

    def require(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id)
        if job is None:
            raise NotFound(f"Job {job_id} not found.")
        return job

    def list(self, *, status: str | None = None, project: str | None = None, story: str | None = None,
             limit: int = 50) -> list[dict[str, Any]]:
        sql = "SELECT * FROM jobs WHERE 1=1"
        params: list[Any] = []
        if status:
            if status == "active":
                sql += f" AND status IN ({','.join('?' * len(ACTIVE_STATES))})"
                params += list(ACTIVE_STATES)
            else:
                sql += " AND status=?"
                params.append(status)
        if project:
            sql += " AND project=?"
            params.append(project)
        if story:
            sql += " AND story=?"
            params.append(story)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(500, limit)))
        return [_decode(r) for r in self.db.query(sql, tuple(params))]  # type: ignore[misc]

    def active_for_story(self, project: str, story: str) -> dict[str, Any] | None:
        row = self.db.query_one(
            f"SELECT * FROM jobs WHERE project=? AND story=? AND status IN ({','.join('?' * len(ACTIVE_STATES))}) "
            "ORDER BY created_at DESC LIMIT 1", (project, story, *ACTIVE_STATES))
        return _decode(row)

    def queue_position(self, job_id: str) -> int | None:
        job = self.get(job_id)
        if not job or job["status"] != "queued":
            return None
        row = self.db.query_one(
            "SELECT COUNT(*) AS n FROM jobs WHERE status='queued' AND (priority > ? OR (priority = ? AND created_at < ?))",
            (job["priority"], job["priority"], job["created_at"]))
        return int(row["n"]) + 1 if row else None

    # --------------------------------------------------------------- write
    def enqueue(self, project: str | None, story: str | None, kind: str, plan: dict[str, Any],
                priority: int = 0) -> dict[str, Any]:
        now = time.time()
        job_id = new_id("job_")
        with self.db.transaction():
            if project and story:
                row = self.db.conn.execute(
                    f"SELECT id, status FROM jobs WHERE project=? AND story=? AND status IN "
                    f"({','.join('?' * len(ACTIVE_STATES))}) LIMIT 1", (project, story, *ACTIVE_STATES)).fetchone()
                if row:
                    raise Conflict(
                        f"Story {story} already has a job ({row['status']}). Resume, approve or cancel it first.",
                        details={"job_id": row["id"], "status": row["status"]})
            self.db.conn.execute(
                "INSERT INTO jobs(id, project, story, kind, status, plan, priority, created_at, updated_at) "
                "VALUES(?,?,?,?, 'queued', ?, ?, ?, ?)",
                (job_id, project, story, kind, dumps(plan), priority, now, now))
        self.db.execute("INSERT INTO job_events(job_id, ts, type, level, message, data) VALUES(?,?,?,?,?,?)",
                        (job_id, now, "job.status", "info", "Job queued", dumps({"status": "queued", "kind": kind})))
        return self.require(job_id)

    def claim(self, worker_id: str) -> dict[str, Any] | None:
        now = time.time()
        with self.db.transaction():
            row = self.db.conn.execute(
                "SELECT id FROM jobs WHERE status='queued' ORDER BY priority DESC, created_at ASC LIMIT 1").fetchone()
            if not row:
                return None
            self.db.conn.execute(
                "UPDATE jobs SET status='running', worker_id=?, started_at=COALESCE(started_at, ?), updated_at=?, "
                "control=NULL WHERE id=? AND status='queued'", (worker_id, now, now, row["id"]))
        return self.get(row["id"])

    def update(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        if "plan" in fields:
            fields["plan"] = dumps(fields["plan"])
        if "error" in fields and fields["error"] is not None and not isinstance(fields["error"], str):
            fields["error"] = dumps(fields["error"])
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))

    def set_status(self, job_id: str, status: str, *, message: str | None = None,
                   error: dict[str, Any] | None = None, **extra: Any) -> None:
        fields: dict[str, Any] = {"status": status, **extra}
        if message is not None:
            fields["message"] = message
        if error is not None:
            fields["error"] = error
        if status in TERMINAL_STATES:
            fields["finished_at"] = time.time()
        if status in ("queued",):
            fields["finished_at"] = None
        self.update(job_id, **fields)
        self.db.execute("INSERT INTO job_events(job_id, ts, type, level, message, data) VALUES(?,?,?,?,?,?)",
                        (job_id, time.time(), "job.status", "error" if status == "failed" else "info",
                         message or f"Job {status}", dumps({"status": status, "error": error})))

    def control(self, job_id: str) -> str | None:
        row = self.db.query_one("SELECT control FROM jobs WHERE id=?", (job_id,))
        return row["control"] if row else None

    # ------------------------------------------------------------- actions
    def request(self, job_id: str, action: str) -> dict[str, Any]:
        job = self.require(job_id)
        st = job["status"]
        if action == "cancel":
            if st in ("running",):
                self.update(job_id, control="cancel")
                self.set_status(job_id, "cancelling", message="Cancelling…")
            elif st in ("queued", "paused", "awaiting_approval", "blocked", "interrupted", "failed"):
                self.set_status(job_id, "cancelled", message="Cancelled", control=None)
            else:
                raise Conflict(f"Job is {st}; it cannot be cancelled.")
        elif action == "pause":
            if st == "running":
                self.update(job_id, control="pause")
                self.db.execute("INSERT INTO job_events(job_id, ts, type, level, message, data) VALUES(?,?,?,?,?,?)",
                                (job_id, time.time(), "log", "info", "Pause requested: will pause after the current step.", "{}"))
            elif st == "queued":
                self.set_status(job_id, "paused", message="Paused")
            else:
                raise Conflict(f"Job is {st}; only running or queued jobs can be paused.")
        elif action == "resume":
            if st in ("paused", "blocked", "interrupted"):
                self.set_status(job_id, "queued", message="Resumed", control=None)
            else:
                raise Conflict(f"Job is {st}; only paused, blocked or interrupted jobs can be resumed.")
        elif action == "retry":
            if st in ("failed", "interrupted", "cancelled", "blocked"):
                plan = dict(job["plan"])
                if job.get("current_stage"):
                    plan["from_stage"] = job["current_stage"]
                self.update(job_id, plan=plan, attempt=int(job["attempt"]) + 1, error=None, control=None)
                self.set_status(job_id, "queued", message=f"Retrying from {plan.get('from_stage') or 'start'}")
            else:
                raise Conflict(f"Job is {st}; only failed, cancelled or interrupted jobs can be retried.")
        else:
            raise NotFound(f"Unknown action '{action}'.")
        return self.require(job_id)

    def requeue(self, job_id: str, *, plan_update: dict[str, Any] | None = None, message: str = "Re-queued") -> None:
        job = self.require(job_id)
        plan = {**job["plan"], **(plan_update or {})}
        self.update(job_id, plan=plan, control=None, error=None)
        self.set_status(job_id, "queued", message=message)

    def recover_interrupted(self, worker_id: str | None = None) -> int:
        """Mark running jobs whose worker vanished as interrupted (resumable)."""
        sql = "SELECT id FROM jobs WHERE status IN ('running','cancelling')"
        params: tuple = ()
        if worker_id:
            sql += " AND worker_id=?"
            params = (worker_id,)
        ids = [r["id"] for r in self.db.query(sql, params)]
        for jid in ids:
            job = self.get(jid)
            if job and job["status"] == "cancelling":
                self.set_status(jid, "cancelled", message="Cancelled")
            else:
                self.set_status(jid, "interrupted", message="The worker stopped unexpectedly. Press Resume to continue "
                                "where it left off.", control=None)
        return len(ids)

    def prune_events(self, older_than_days: float = 7.0) -> int:
        cutoff = time.time() - older_than_days * 86400
        cur = self.db.execute("DELETE FROM job_events WHERE ts < ?", (cutoff,))
        return cur.rowcount or 0
