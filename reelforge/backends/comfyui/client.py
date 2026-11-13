"""Minimal ComfyUI HTTP/WebSocket client.

Endpoints used: POST /prompt, GET /history/{id}, GET /view, POST /upload/image,
POST /interrupt, POST /free, POST /queue, GET /object_info[/node], GET /system_stats,
WS /ws?clientId=... (progress). Falls back to polling /history if the WebSocket
cannot be opened.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from ...errors import BackendUnavailable, JobCancelled, OutOfMemory, ReelForgeError
from ..base import CancelFn, ProgressFn, _never, _noop_progress
from ..http import make_client, unreachable

log = logging.getLogger(__name__)

OOM_MARKERS = ("out of memory", "outofmemory", "allocation on device", "cuda error: out of memory",
               "not enough memory", "cudamalloc")


class ComfyUIError(ReelForgeError):
    code = "comfyui_error"
    status = 502


class ComfyUIClient:
    def __init__(self, base_url: str, *, allow_remote: bool = False,
                 transport: httpx.BaseTransport | None = None, use_websocket: bool = True) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = make_client(self.base_url, allow_remote=allow_remote, what="ComfyUI", transport=transport)
        self.client_id = uuid.uuid4().hex
        self.use_websocket = use_websocket and transport is None
        self._object_info: dict[str, Any] | None = None

    # ---------------------------------------------------------------- basic
    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            return self.client.request(method, path, **kw)
        except httpx.TransportError as exc:
            raise unreachable("ComfyUI", self.base_url, exc, "comfyui_unreachable")

    def system_stats(self, timeout: float = 5.0) -> dict[str, Any]:
        r = self._req("GET", "/system_stats", timeout=timeout)
        if r.status_code >= 400:
            raise BackendUnavailable(f"ComfyUI answered {r.status_code} on /system_stats", code="comfyui_unreachable")
        return r.json()

    def reachable(self) -> bool:
        try:
            self.system_stats(timeout=2.0)
            return True
        except ReelForgeError:
            return False

    def object_info(self, refresh: bool = False) -> dict[str, Any]:
        if self._object_info is None or refresh:
            r = self._req("GET", "/object_info", timeout=60)
            r.raise_for_status()
            self._object_info = r.json()
        return self._object_info

    def free(self, unload_models: bool = True, free_memory: bool = True) -> None:
        try:
            self.client.post("/free", json={"unload_models": unload_models, "free_memory": free_memory}, timeout=10)
        except httpx.HTTPError as exc:
            log.debug("ComfyUI /free failed: %s", exc)

    def interrupt(self, prompt_id: str | None = None) -> None:
        try:
            self.client.post("/interrupt", json={"prompt_id": prompt_id} if prompt_id else {}, timeout=10)
            if prompt_id:
                self.client.post("/queue", json={"delete": [prompt_id]}, timeout=10)
        except httpx.HTTPError as exc:
            log.debug("ComfyUI interrupt failed: %s", exc)

    def upload_image(self, path: Path, name: str | None = None) -> str:
        name = name or Path(path).name
        with open(path, "rb") as f:
            r = self._req("POST", "/upload/image", files={"image": (name, f, "image/png")},
                          data={"overwrite": "true", "type": "input"}, timeout=120)
        if r.status_code >= 400:
            raise ComfyUIError(f"Uploading the start image failed ({r.status_code}): {r.text[:200]}")
        data = r.json()
        sub = data.get("subfolder") or ""
        return f"{sub}/{data['name']}" if sub else data["name"]

    def view(self, filename: str, subfolder: str = "", folder_type: str = "output") -> bytes:
        r = self._req("GET", "/view", params={"filename": filename, "subfolder": subfolder, "type": folder_type},
                      timeout=300)
        if r.status_code >= 400:
            raise ComfyUIError(f"Downloading {filename} from ComfyUI failed ({r.status_code}).")
        return r.content

    def history(self, prompt_id: str) -> dict[str, Any] | None:
        r = self._req("GET", f"/history/{prompt_id}", timeout=30)
        if r.status_code >= 400:
            return None
        data = r.json()
        return data.get(prompt_id)

    # --------------------------------------------------------------- submit
    def queue_prompt(self, workflow: dict[str, Any]) -> str:
        r = self._req("POST", "/prompt", json={"prompt": workflow, "client_id": self.client_id}, timeout=60)
        if r.status_code >= 400:
            try:
                body = r.json()
            except json.JSONDecodeError:
                body = {"error": {"message": r.text[:500]}}
            err = body.get("error") or {}
            node_errors = body.get("node_errors") or {}
            details = []
            for node_id, ne in node_errors.items():
                for e in ne.get("errors", []):
                    details.append(f"node {node_id} ({ne.get('class_type')}): {e.get('message')} {e.get('details', '')}".strip())
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise ComfyUIError(
                f"ComfyUI rejected the workflow: {msg}",
                details={"node_errors": details},
                advice=["Check that the model files selected in Models → Stage assignment exist in ComfyUI.",
                        "Install missing custom nodes (e.g. ComfyUI-GGUF) with ComfyUI-Manager and restart ComfyUI."] +
                       details[:4],
            )
        data = r.json()
        return data["prompt_id"]

    def wait(self, prompt_id: str, *, on_progress: ProgressFn = _noop_progress, cancel: CancelFn = _never,
             timeout: float = 3600.0, expected_seconds: float = 60.0) -> dict[str, Any]:
        """Wait for a prompt to finish; returns its history entry."""
        if self.use_websocket:
            try:
                return self._wait_ws(prompt_id, on_progress, cancel, timeout)
            except (OSError, ImportError) as exc:
                log.info("ComfyUI websocket unavailable (%s); polling instead", exc)
        return self._wait_poll(prompt_id, on_progress, cancel, timeout, expected_seconds)

    def _ws_url(self) -> str:
        parts = urlsplit(self.base_url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        return f"{scheme}://{parts.netloc}{parts.path}/ws?clientId={self.client_id}"

    def _wait_ws(self, prompt_id: str, on_progress: ProgressFn, cancel: CancelFn, timeout: float) -> dict[str, Any]:
        from websockets.sync.client import connect

        deadline = time.monotonic() + timeout
        try:  # websockets >= 15 honours proxy settings; local engines must never be proxied
            conn = connect(self._ws_url(), open_timeout=5, max_size=None, proxy=None)
        except TypeError:
            conn = connect(self._ws_url(), open_timeout=5, max_size=None)
        with conn as ws:
            # the prompt may already be finished before we connected
            done = self.history(prompt_id)
            if done and (done.get("status") or {}).get("completed", True):
                return self._check_history(done)
            while True:
                if cancel():
                    self.interrupt(prompt_id)
                    raise JobCancelled()
                if time.monotonic() > deadline:
                    self.interrupt(prompt_id)
                    raise ComfyUIError("ComfyUI did not finish in time.", code="timeout")
                try:
                    raw = ws.recv(timeout=1.0)
                except TimeoutError:
                    continue
                if isinstance(raw, bytes):
                    continue  # binary preview frames
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                mtype = msg.get("type")
                data = msg.get("data") or {}
                if data.get("prompt_id") not in (None, prompt_id):
                    continue
                if mtype == "progress" and data.get("max"):
                    on_progress(min(0.99, float(data["value"]) / float(data["max"])),
                                f"step {data['value']}/{data['max']}")
                elif mtype == "execution_error":
                    raise self._execution_error(data)
                elif mtype == "execution_interrupted":
                    raise JobCancelled()
                elif mtype in ("execution_success",) or (mtype == "executing" and data.get("node") is None
                                                          and data.get("prompt_id") == prompt_id):
                    break
        hist = None
        for _ in range(20):
            hist = self.history(prompt_id)
            if hist:
                break
            time.sleep(0.25)
        if not hist:
            raise ComfyUIError("ComfyUI finished but returned no history for the prompt.")
        return self._check_history(hist)

    def _wait_poll(self, prompt_id: str, on_progress: ProgressFn, cancel: CancelFn, timeout: float,
                   expected_seconds: float) -> dict[str, Any]:
        start = time.monotonic()
        while True:
            if cancel():
                self.interrupt(prompt_id)
                raise JobCancelled()
            elapsed = time.monotonic() - start
            if elapsed > timeout:
                self.interrupt(prompt_id)
                raise ComfyUIError("ComfyUI did not finish in time.", code="timeout")
            hist = self.history(prompt_id)
            if hist and (hist.get("status") or {}).get("completed", bool(hist.get("outputs"))):
                return self._check_history(hist)
            if hist and (hist.get("status") or {}).get("status_str") == "error":
                return self._check_history(hist)
            on_progress(min(0.95, elapsed / max(5.0, expected_seconds)), "waiting for ComfyUI")
            time.sleep(1.0)

    def _check_history(self, hist: dict[str, Any]) -> dict[str, Any]:
        status = hist.get("status") or {}
        if status.get("status_str") == "error":
            for m in status.get("messages", []):
                if isinstance(m, list) and len(m) == 2 and m[0] == "execution_error":
                    raise self._execution_error(m[1])
            raise ComfyUIError("ComfyUI reported an error while running the workflow.")
        return hist

    def _execution_error(self, data: dict[str, Any]) -> ReelForgeError:
        text = f"{data.get('exception_type', '')} {data.get('exception_message', '')}".strip()
        node = data.get("node_type") or data.get("node_id")
        if any(m in text.lower() for m in OOM_MARKERS):
            return OutOfMemory(f"ComfyUI ran out of GPU memory in {node}: {text[:300]}")
        return ComfyUIError(f"ComfyUI failed in {node}: {text[:400]}",
                            details={"traceback": (data.get("traceback") or [])[-6:]})

    @staticmethod
    def collect_files(history: dict[str, Any], node_ids: list[str] | None = None) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        for node_id, out in (history.get("outputs") or {}).items():
            if node_ids and str(node_id) not in node_ids:
                continue
            for key, items in out.items():
                if not isinstance(items, list):
                    continue
                for it in items:
                    if isinstance(it, dict) and "filename" in it:
                        files.append({**it, "node": str(node_id), "key": key})
        return files
