"""Server-side supervisor that starts, watches and restarts the worker process."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ..config import Settings
from ..db import Database, loads
from ..media.ffmpeg import kill_tree
from ..util.ids import new_id
from .queue import JobQueue

log = logging.getLogger("reelforge.supervisor")

HEARTBEAT_STALE_S = 45.0
MAX_CRASHES = 5
CRASH_WINDOW_S = 300.0


class WorkerSupervisor:
    def __init__(self, env: Settings, db: Database, queue: JobQueue) -> None:
        self.env = env
        self.db = db
        self.queue = queue
        self.proc: subprocess.Popen | None = None
        self.worker_id: str | None = None
        self.crashes: list[float] = []
        self.message = ""
        self.enabled = env.autostart_worker
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._spawned_at = 0.0

    # ------------------------------------------------------------- control
    def start(self) -> None:
        if not self.enabled:
            self.message = "Auto-start is off (RF_AUTOSTART_WORKER=false). Start it with: python -m reelforge.worker"
            return
        self._spawn()
        self._thread = threading.Thread(target=self._monitor, name="worker-supervisor", daemon=True)
        self._thread.start()

    def _spawn(self) -> None:
        with self._lock:
            self.worker_id = new_id("w_")
            cmd = [sys.executable, "-m", "reelforge.worker", "--parent-pid", str(os.getpid()),
                   "--worker-id", self.worker_id]
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
            # the worker runs with cwd = RF_HOME, which may not contain the package (not pip-installed): make sure
            # the folder that holds ``reelforge`` is importable, or the worker dies at start-up and restarts forever
            pkg_root = str(Path(__file__).resolve().parents[2])
            env["PYTHONPATH"] = os.pathsep.join([pkg_root, *[p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]])
            self.env.logs_path.mkdir(parents=True, exist_ok=True)
            out = open(self.env.logs_path / "worker.out.log", "a", encoding="utf-8")  # noqa: SIM115
            kwargs: dict[str, Any] = {}
            if sys.platform.startswith("win"):
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            try:
                self.proc = subprocess.Popen(cmd, cwd=str(self.env.home), env=env, stdout=out,
                                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs)
                self._spawned_at = time.time()
                self.message = ""
                log.info("Worker started (pid %s, id %s)", self.proc.pid, self.worker_id)
            except OSError as exc:
                self.proc = None
                self.message = f"Could not start the worker: {exc}"
                log.error(self.message)

    def _monitor(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(1.0)
            if self._stop.is_set():
                break
            proc = self.proc
            if proc is None:
                continue
            code = proc.poll()
            if code is None:
                hb = self._heartbeat()
                if hb and time.time() - (hb.get("last_seen") or 0) > HEARTBEAT_STALE_S \
                        and time.time() - self._spawned_at > HEARTBEAT_STALE_S:
                    log.error("Worker heartbeat is stale; restarting it.")
                    kill_tree(proc.pid)
                continue
            wid = self.worker_id
            n = self.queue.recover_interrupted(wid)
            if code == 0:
                log.info("Worker exited normally (recycled); starting a fresh one.")
                self._spawn()
                continue
            if code == 3:
                self.message = "Another ReelForge worker is already running (GPU lock held). Not starting a second one."
                log.error(self.message)
                self.proc = None
                continue
            now = time.time()
            self.crashes = [t for t in self.crashes if now - t < CRASH_WINDOW_S] + [now]
            self.message = f"Worker stopped unexpectedly (exit code {code}); {n} job(s) marked interrupted."
            log.error(self.message)
            if len(self.crashes) > MAX_CRASHES:
                self.message += " It crashed too often; restart it from Settings → Worker after fixing the cause " \
                                "(see data/logs/worker.log)."
                self.proc = None
                continue
            self._stop.wait(min(10.0, 1.0 * len(self.crashes)))
            if not self._stop.is_set():
                self._spawn()

    def _heartbeat(self) -> dict[str, Any] | None:
        if not self.worker_id:
            return None
        try:
            return self.db.query_one("SELECT * FROM worker_status WHERE worker_id=?", (self.worker_id,))
        except Exception:
            return None

    def restart(self) -> None:
        self.crashes.clear()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            kill_tree(proc.pid)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            self.queue.recover_interrupted(self.worker_id)
        self._spawn()
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._monitor, name="worker-supervisor", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            kill_tree(proc.pid)
        self.proc = None

    # -------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        alive = self.proc is not None and self.proc.poll() is None
        hb = self._heartbeat()
        if hb is None:
            # a manually started worker (autostart off): show the freshest heartbeat
            hb = self.db.query_one("SELECT * FROM worker_status ORDER BY last_seen DESC LIMIT 1")
            if hb and time.time() - (hb.get("last_seen") or 0) < 10:
                alive = True
        fresh = bool(hb and time.time() - (hb.get("last_seen") or 0) < 10)
        return {
            "running": bool(alive and fresh) or (alive and time.time() - self._spawned_at < 15),
            "managed": self.enabled,
            "pid": (hb or {}).get("pid") or (self.proc.pid if self.proc else None),
            "worker_id": (hb or {}).get("worker_id") or self.worker_id,
            "state": (hb or {}).get("state") if fresh else ("starting" if alive else "stopped"),
            "current_job": (hb or {}).get("current_job") if fresh else None,
            "loaded_model": loads((hb or {}).get("loaded_model"), None) if fresh else None,
            "last_seen": (hb or {}).get("last_seen"),
            "crashes": len(self.crashes),
            "message": self.message,
        }
