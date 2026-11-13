"""Control of external engine processes that hold GPU memory (Ollama, ComfyUI)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import Settings
from ..schemas.settings import AppSettings
from ..security import check_engine_url

log = logging.getLogger(__name__)


class EngineControl:
    def __init__(self, app: AppSettings, env: Settings) -> None:
        self.app = app
        self.env = env

    def _client(self, url: str) -> httpx.Client:
        return httpx.Client(base_url=check_engine_url(url, allow_remote=self.env.allow_remote_backends),
                            timeout=httpx.Timeout(3.0, read=30.0), trust_env=False)

    # ------------------------------------------------------------ Ollama
    def ollama_loaded(self) -> list[dict[str, Any]]:
        try:
            with self._client(self.app.ollama_url) as c:
                r = c.get("/api/ps", timeout=2.0)
                if r.status_code == 200:
                    return r.json().get("models", [])
        except (httpx.HTTPError, ValueError):
            pass
        except Exception as exc:  # invalid URL etc.
            log.debug("ollama_loaded: %s", exc)
        return []

    def ollama_unload_all(self) -> list[str]:
        unloaded = []
        models = self.ollama_loaded()
        if not models:
            return unloaded
        try:
            with self._client(self.app.ollama_url) as c:
                for m in models:
                    name = m.get("name") or m.get("model")
                    try:
                        c.post("/api/generate", json={"model": name, "keep_alive": 0}, timeout=30)
                        unloaded.append(name)
                    except httpx.HTTPError as exc:
                        log.warning("Could not unload Ollama model %s: %s", name, exc)
        except Exception as exc:
            log.debug("ollama_unload_all: %s", exc)
        return unloaded

    # ----------------------------------------------------------- ComfyUI
    def comfy_free(self) -> bool:
        try:
            with self._client(self.app.comfyui.url) as c:
                r = c.post("/free", json={"unload_models": True, "free_memory": True}, timeout=5.0)
                return r.status_code < 400
        except Exception:
            return False

    def comfy_stats(self) -> dict[str, Any] | None:
        try:
            with self._client(self.app.comfyui.url) as c:
                r = c.get("/system_stats", timeout=2.0)
                return r.json() if r.status_code == 200 else None
        except Exception:
            return None

    def release(self, engines: set[str]) -> list[str]:
        """Ask the given engines to drop their models. Returns human readable notes."""
        notes = []
        if "ollama" in engines:
            for name in self.ollama_unload_all():
                notes.append(f"Unloaded Ollama model {name}")
        if "comfyui" in engines and self.comfy_free():
            notes.append("Asked ComfyUI to free its models")
        return notes
