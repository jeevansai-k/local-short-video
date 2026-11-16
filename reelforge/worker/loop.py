"""Background worker: claims jobs from the SQLite queue and runs them one at a
time (so at most one heavy model is ever loaded)."""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
from typing import Any

import psutil

from ..config import Settings
from ..db import Database, dumps
from ..jobs.queue import JobQueue
from ..logging_setup import setup_logging
from ..pipeline.runner import PipelineRunner
from ..projects.manager import ProjectManager
from ..runtime.resources import gpu_info
from ..settings_store import load_app_settings
from ..util.ids import new_id
from ..util.locks import GpuLock

log = logging.getLogger("reelforge.worker")

EXIT_OK = 0
EXIT_LOCKED = 3


def _harden_environment() -> None:
    """Make sure no library silently downloads models or sends telemetry."""
    for k, v in {
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
        "DO_NOT_TRACK": "1", "ANONYMIZED_TELEMETRY": "False", "TOKENIZERS_PARALLELISM": "false",
    }.items():
        os.environ.setdefault(k, v)


def _lower_priority() -> None:
    try:
        p = psutil.Process()
        if sys.platform.startswith("win"):
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(10)
    except (psutil.Error, OSError):
        pass


class Worker:
    def __init__(self, env: Settings, *, worker_id: str | None = None, parent_pid: int | None = None,
                 once: bool = False, poll_interval: float = 0.75) -> None:
        self.env = env
        self.worker_id = worker_id or new_id("w_")
        self.parent_pid = parent_pid
        self.once = once
        self.poll_interval = poll_interval
        self.db = Database(env.db_path)
        self.queue = JobQueue(self.db)
        self.projects = ProjectManager(env.projects_path)
        self.stop_event = threading.Event()
        self.state = "starting"
        self.current_job: str | None = None
        self.loaded_model: dict[str, Any] | None = None
        self.started_at = time.time()
        self.runner = PipelineRunner(env, self.db, self.queue, self.projects, on_model_event=self._on_model)

    # ------------------------------------------------------------ heartbeat
    def _on_model(self, etype: str, data: dict[str, Any]) -> None:
        if etype == "model.loaded":
            self.loaded_model = {k: data.get(k) for k in ("stage", "backend", "model", "engine")}
        elif etype in ("model.unloaded",):
            self.loaded_model = None
        elif etype == "model.loading":
            self.loaded_model = {**{k: data.get(k) for k in ("stage", "backend", "model", "engine")}, "loading": True}
        self._beat()

    def _beat(self) -> None:
        try:
            gpu = gpu_info()
            info = {"gpu_used_gb": gpu.used_gb if gpu.available else None, "pid": os.getpid(),
                    "python": sys.version.split()[0]}
            self.db.execute(
                "INSERT INTO worker_status(worker_id, pid, started_at, last_seen, state, current_job, loaded_model, info) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET last_seen=excluded.last_seen, "
                "state=excluded.state, current_job=excluded.current_job, loaded_model=excluded.loaded_model, "
                "info=excluded.info, pid=excluded.pid",
                (self.worker_id, os.getpid(), self.started_at, time.time(), self.state, self.current_job,
                 json.dumps(self.loaded_model) if self.loaded_model else None, dumps(info)))
        except Exception as exc:  # pragma: no cover
            log.debug("heartbeat failed: %s", exc)

    def _heartbeat_loop(self) -> None:
        while not self.stop_event.is_set():
            self._beat()
            if self.parent_pid and not psutil.pid_exists(self.parent_pid):
                log.warning("Parent process %s is gone; worker exits.", self.parent_pid)
                self.stop_event.set()
                os._exit(EXIT_OK)  # the main thread may be inside a model call
            self.stop_event.wait(2.0)

    # ------------------------------------------------------------------ run
    def run(self) -> int:
        _harden_environment()
        _lower_priority()
        gpu_lock = GpuLock(self.env.locks_path)
        if not gpu_lock.try_acquire(timeout=2.0):
            log.error("Another ReelForge worker holds the GPU lock (%s). Only one worker may run.", gpu_lock.path)
            return EXIT_LOCKED
        signal.signal(signal.SIGTERM, lambda *_: self.stop_event.set())
        hb = threading.Thread(target=self._heartbeat_loop, name="heartbeat", daemon=True)
        hb.start()
        log.info("Worker %s started (pid %s)", self.worker_id, os.getpid())
        self.state = "idle"
        try:
            while not self.stop_event.is_set():
                job = self.queue.claim(self.worker_id)
                if job is None:
                    if self.once:
                        break
                    self.stop_event.wait(self.poll_interval)
                    continue
                self.state = "busy"
                self.current_job = job["id"]
                self._beat()
                log.info("Running job %s (%s/%s)", job["id"], job.get("project"), job.get("story"))
                try:
                    status = self.runner.run(job)
                except Exception:  # pragma: no cover - runner already reports errors
                    log.exception("Job %s crashed", job["id"])
                    status = "failed"
                    self.queue.set_status(job["id"], "failed", message="Worker error; see data/logs/worker.log")
                log.info("Job %s finished: %s", job["id"], status)
                self.current_job = None
                self.loaded_model = None
                self.state = "idle"
                self._beat()
                if self.once:
                    break
                if self._should_recycle():
                    log.info("Recycling worker to return all memory to the OS.")
                    break
        except KeyboardInterrupt:
            pass
        finally:
            self.state = "stopped"
            self._beat()
            self.stop_event.set()
            gpu_lock.release()
        return EXIT_OK

    def _should_recycle(self) -> bool:
        if self.env.recycle_worker is not None:
            return bool(self.env.recycle_worker)
        try:
            app = load_app_settings(self.db)
        except Exception:
            return False
        if app.recycle_worker is not None:
            return bool(app.recycle_worker)
        return True  # real models: exit after each job so every byte of GPU memory is returned


def main(argv: list[str] | None = None) -> int:
    import argparse

    from ..config import get_settings

    ap = argparse.ArgumentParser(description="ReelForge background worker")
    ap.add_argument("--parent-pid", type=int, default=None)
    ap.add_argument("--worker-id", default=None)
    ap.add_argument("--once", action="store_true", help="Run at most one job, then exit.")
    args = ap.parse_args(argv)
    env = get_settings()
    env.ensure_dirs()
    setup_logging(env.log_level, env.logs_path, "worker.log")
    return Worker(env, worker_id=args.worker_id, parent_pid=args.parent_pid, once=args.once).run()
