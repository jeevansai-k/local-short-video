"""Shared server state (one instance per app)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from fastapi import Request

from ..config import Settings
from ..db import Database
from ..downloads.manager import DownloadManager
from ..jobs.queue import JobQueue
from ..jobs.supervisor import WorkerSupervisor
from ..models.scanner import ModelScanner
from ..projects.manager import ProjectManager
from ..runtime.resources import system_snapshot
from ..schemas.settings import AppSettings
from ..settings_store import load_app_settings
from .hub import EventHub

log = logging.getLogger(__name__)


class AppState:
    def __init__(self, env: Settings, *, start_worker: bool = True) -> None:
        self.env = env
        env.ensure_dirs()
        self.db = Database(env.db_path)
        self.queue = JobQueue(self.db)
        self.projects = ProjectManager(env.projects_path)
        self.hub = EventHub(self.db)
        self.scanner = ModelScanner(self.db, publish=self.hub.publish)
        self.supervisor = WorkerSupervisor(env, self.db, self.queue)
        self.supervisor.enabled = env.autostart_worker and start_worker
        self.downloads = DownloadManager(self.db, env, settings_loader=self.settings, publish=self.hub.publish,
                                         allowed_roots=self.download_roots, on_complete=self._download_done)
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self.latest_resources: dict[str, Any] | None = None

    def settings(self) -> AppSettings:
        return load_app_settings(self.db)

    def download_roots(self) -> list[Path]:
        roots = [self.env.models_path]
        roots += [Path(f["path"]) for f in self.scanner.folders()]
        return roots

    def _download_done(self, row: dict[str, Any]) -> None:
        try:
            self.scanner.scan(reserve_gb=self.settings().vram_reserve_gb)
        except Exception as exc:  # scan already running etc.
            log.debug("post-download rescan skipped: %s", exc)

    def resource_paths(self) -> dict[str, Path]:
        return {"projects": self.env.projects_path, "models": self.env.models_path}

    # ----------------------------------------------------------- lifecycle
    async def startup(self) -> None:
        loop = asyncio.get_running_loop()
        self.hub.bind(loop)
        if self.supervisor.enabled:
            n = self.queue.recover_interrupted()
            if n:
                log.info("%d job(s) from a previous run were marked interrupted (resumable).", n)
        self.queue.prune_events(7)
        self.downloads.recover()
        try:
            self.scanner.add_folder(str(self.env.models_path), "ReelForge models folder", builtin=True)
        except Exception as exc:  # pragma: no cover
            log.debug("builtin models folder: %s", exc)
        self.supervisor.start()
        self._tasks.append(asyncio.create_task(self.hub.pump_job_events(self._stop)))
        self._tasks.append(asyncio.create_task(self._sample_loop()))

    async def shutdown(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        self.supervisor.stop()

    async def _sample_loop(self) -> None:
        while not self._stop.is_set():
            try:
                snap = await asyncio.to_thread(system_snapshot, self.resource_paths())
                self.latest_resources = snap
                self.hub.publish({"type": "resources", **snap})
                self.hub.publish({"type": "worker", **self.supervisor.status()})
            except Exception as exc:  # pragma: no cover
                log.debug("resource sampling failed: %s", exc)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=2.0)
            except TimeoutError:
                pass


def get_state(request: Request) -> AppState:
    return request.app.state.rf
