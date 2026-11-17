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
                                         on_complete=self._download_done)
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self.latest_resources: dict[str, Any] | None = None

    def settings(self) -> AppSettings:
        return load_app_settings(self.db)

    def _download_done(self, row: dict[str, Any]) -> None:
        """Index every finished download so it shows up in Models (and the stage selectors) immediately."""
        reserve = self.settings().vram_reserve_gb
        try:
            if row.get("kind") == "http" and row.get("dest"):
                self.scanner.register_download(Path(row["dest"]), reserve_gb=reserve)
            else:  # Ollama pull: the model lives in Ollama's store
                self.scanner.scan(reserve_gb=reserve)
        except Exception as exc:
            log.warning("Could not index the downloaded model: %s", exc)
            self.hub.publish({"type": "download_index_failed", "id": row.get("id"), "error": str(exc)})

    async def _register_configured_paths(self) -> None:
        """Models whose path is saved in Settings are always visible: register their folder if nothing covers it."""
        app = self.settings()
        sm = app.stage_models
        paths = [sm.tts.model_path, sm.tts.voices_path, sm.align.model_path]
        try:
            added = await asyncio.to_thread(self.scanner.ensure_registered, paths)
            if added:
                log.info("Registered model folder(s) from your saved settings: %s", ", ".join(added))
                await asyncio.to_thread(self.scanner.scan, None, app.vram_reserve_gb)
        except Exception as exc:
            log.info("Could not register configured model paths: %s", exc)

    async def _sanitize_models(self) -> None:
        """Startup config sanitizer: never keep a text-model name the local server does not offer."""
        from ..models.sanitizer import sanitize

        try:
            changes = await asyncio.wait_for(asyncio.to_thread(sanitize, self.db, self.env, self.projects), 15)
            if changes:
                log.warning("Config sanitizer migrated %d stale model reference(s); see Models → Workflow models.",
                            len(changes))
        except Exception as exc:  # a slow / absent server must never block start-up
            log.info("Config sanitizer skipped: %s", exc)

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
        await self._sanitize_models()
        await self._register_configured_paths()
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
