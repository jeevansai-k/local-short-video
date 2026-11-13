"""Job events: written to SQLite (for live SSE streaming) and to the story's
logs/events.jsonl + logs/pipeline.log (permanent record inside the project)."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from ..db import Database, dumps
from ..logging_setup import redact

log = logging.getLogger("reelforge.pipeline")
LEVELS = ("debug", "info", "warning", "error")


class JobEvents:
    def __init__(self, db: Database, job_id: str | None, story_logs: Path | None = None) -> None:
        self.db = db
        self.job_id = job_id
        self.logs_dir = Path(story_logs) if story_logs else None
        self._lock = threading.Lock()
        self._last_progress = 0.0
        self._last_frac = -1.0
        if self.logs_dir:
            self.logs_dir.mkdir(parents=True, exist_ok=True)

    def emit(self, etype: str, message: str = "", *, level: str = "info", stage: str | None = None,
             data: dict[str, Any] | None = None) -> None:
        level = level if level in LEVELS else "info"
        message = redact(message or "")
        ts = time.time()
        with self._lock:
            try:
                self.db.execute(
                    "INSERT INTO job_events(job_id, ts, type, stage, level, message, data) VALUES(?,?,?,?,?,?,?)",
                    (self.job_id, ts, etype, stage, level, message, dumps(data or {})))
            except Exception as exc:  # pragma: no cover - never let logging break the pipeline
                log.warning("event insert failed: %s", exc)
            if self.logs_dir and etype != "progress":
                try:
                    with open(self.logs_dir / "events.jsonl", "a", encoding="utf-8") as f:
                        f.write(json.dumps({"ts": ts, "job": self.job_id, "type": etype, "stage": stage,
                                            "level": level, "message": message, "data": data or {}},
                                           ensure_ascii=False, default=str) + "\n")
                    if message:
                        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
                        with open(self.logs_dir / "pipeline.log", "a", encoding="utf-8") as f:
                            f.write(f"{stamp} {level.upper():7s} [{stage or '-'}] {message}\n")
                except OSError:
                    pass
        if message and etype != "progress":
            getattr(log, level if level != "debug" else "debug")("[%s] %s", stage or "-", message)

    def log(self, message: str, level: str = "info", stage: str | None = None, **data: Any) -> None:
        self.emit("log", message, level=level, stage=stage, data=data or None)

    def progress(self, *, stage: str, stage_frac: float, overall: float, message: str | None,
                 eta_seconds: float | None, elapsed: float, force: bool = False, extra: dict[str, Any] | None = None) -> None:
        now = time.monotonic()
        if not force and now - self._last_progress < 0.25 and abs(stage_frac - self._last_frac) < 0.05:
            return
        self._last_progress = now
        self._last_frac = stage_frac
        if self.job_id:
            try:
                self.db.execute(
                    "UPDATE jobs SET current_stage=?, stage_progress=?, overall_progress=?, message=COALESCE(?, message), "
                    "eta_seconds=?, updated_at=? WHERE id=?",
                    (stage, round(stage_frac, 4), round(overall, 4), message, eta_seconds, time.time(), self.job_id))
            except Exception as exc:  # pragma: no cover
                log.warning("progress update failed: %s", exc)
        self.emit("progress", message or "", stage=stage,
                  data={"stage_progress": round(stage_frac, 4), "overall_progress": round(overall, 4),
                        "eta_seconds": None if eta_seconds is None else round(eta_seconds, 1),
                        "elapsed_seconds": round(elapsed, 1), **(extra or {})})
