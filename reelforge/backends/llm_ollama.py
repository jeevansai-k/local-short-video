"""Ollama LLM backend (http://127.0.0.1:11434).

* Structured output: the script JSON schema is passed as ``format``.
* ``think: false`` is only sent to models that report the ``thinking`` capability.
* The model is unloaded explicitly (``keep_alive: 0``) when the stage ends so the
  GPU is free for the next heavy model.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from ..errors import BackendUnavailable, JobCancelled, ModelNotConfigured, OutOfMemory, ReelForgeError
from .base import CancelFn, LLMBackend, ProgressFn, _never, _noop_progress
from .http import make_client, unreachable

log = logging.getLogger(__name__)

_OOM_MARKERS = ("out of memory", "requires more system memory", "cudaMalloc failed", "insufficient memory")


class OllamaLLM(LLMBackend):
    engine = "ollama"
    name = "ollama"
    heavy = True
    supports_offload = True

    def __init__(self, base_url: str, model: str, *, num_ctx: int = 4096, temperature: float = 0.8,
                 max_tokens: int = 2048, allow_remote: bool = False,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url
        self.model = model.strip()
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.client = make_client(base_url, allow_remote=allow_remote, what="Ollama", transport=transport)
        self._caps: list[str] | None = None
        self._size: int | None = None

    def model_label(self) -> str:
        return self.model or "(no model selected)"

    # -------------------------------------------------------------- helpers
    def _get(self, path: str, **kw) -> httpx.Response:
        try:
            return self.client.get(path, **kw)
        except httpx.TransportError as exc:
            raise unreachable("Ollama", self.base_url, exc, "ollama_unreachable")

    def _post(self, path: str, payload: dict[str, Any], **kw) -> httpx.Response:
        try:
            return self.client.post(path, json=payload, **kw)
        except httpx.TransportError as exc:
            raise unreachable("Ollama", self.base_url, exc, "ollama_unreachable")

    def version(self) -> str:
        r = self._get("/api/version", timeout=5)
        r.raise_for_status()
        return r.json().get("version", "?")

    def list_models(self) -> list[dict[str, Any]]:
        r = self._get("/api/tags", timeout=10)
        r.raise_for_status()
        return r.json().get("models", [])

    def running(self) -> list[dict[str, Any]]:
        r = self._get("/api/ps", timeout=5)
        r.raise_for_status()
        return r.json().get("models", [])

    def capabilities(self) -> list[str]:
        if self._caps is None:
            try:
                r = self._post("/api/show", {"model": self.model}, timeout=30)
                self._caps = r.json().get("capabilities", []) if r.status_code == 200 else []
            except ReelForgeError:
                raise
            except Exception:  # pragma: no cover - older servers
                self._caps = []
        return self._caps

    # ------------------------------------------------------------ lifecycle
    def check(self) -> None:
        if not self.model:
            raise ModelNotConfigured(
                "No script model is selected, and none was found on LM Studio or Ollama.",
                advice=["Start LM Studio (or Ollama) with a model installed, then open Models → Workflow models → "
                        "Script writer and choose it. LM Studio and Ollama models are both supported.",
                        "For 6 GB of VRAM a 4B model fits (for example qwen3.5-4b or qwen3:4b)."])
        self.version()
        names = {m.get("name") for m in self.list_models()} | {m.get("model") for m in self.list_models()}
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        if self.model not in names and wanted not in names:
            raise ModelNotConfigured(
                f"Ollama does not have the model '{self.model}' installed.",
                code="model_missing",
                advice=[f"Install it yourself with: ollama pull {self.model}",
                        "Or approve a download in the Downloads page, or choose an installed model."],
            )
        for m in self.list_models():
            if m.get("name") in (self.model, wanted) or m.get("model") in (self.model, wanted):
                self._size = int(m.get("size") or 0)

    def load(self) -> None:
        # An empty prompt loads the model into memory (documented Ollama behaviour).
        r = self._post("/api/generate", {"model": self.model, "prompt": "", "keep_alive": "2m"}, timeout=600)
        self._raise_for(r)

    def unload(self) -> None:
        try:
            self.client.post("/api/generate", json={"model": self.model, "keep_alive": 0}, timeout=30)
        except httpx.HTTPError as exc:
            log.warning("Ollama unload failed: %s", exc)

    def vram_estimate_gb(self) -> float | None:
        if self._size:
            # weights + KV cache for num_ctx + runtime buffers
            return round(self._size / 1e9 * 1.05 + self.num_ctx / 4096 * 0.45 + 0.35, 2)
        return None

    # -------------------------------------------------------------- generate
    def _raise_for(self, r: httpx.Response) -> None:
        if r.status_code < 400:
            return
        try:
            msg = r.json().get("error", r.text)
        except Exception:
            msg = r.text
        if any(m in str(msg).lower() for m in _OOM_MARKERS):
            raise OutOfMemory(f"Ollama ran out of memory: {msg}",
                              advice=["Use a smaller model (e.g. llama3.2:3b) or reduce the context size (num_ctx)."])
        if r.status_code == 404:
            raise ModelNotConfigured(f"Ollama: {msg}", code="model_missing",
                                     advice=[f"Install it yourself with: ollama pull {self.model}"])
        raise ReelForgeError(f"Ollama error ({r.status_code}): {msg}", code="llm_error", status=502)

    def generate(self, system: str, user: str, *, json_schema: dict[str, Any] | None = None,
                 expected_tokens: int = 800, on_progress: ProgressFn = _noop_progress,
                 cancel: CancelFn = _never) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": True,
            "format": json_schema if json_schema else "json",
            "options": {"num_ctx": self.num_ctx, "temperature": self.temperature, "num_predict": self.max_tokens},
            "keep_alive": "2m",
        }
        if "thinking" in self.capabilities():
            payload["think"] = False
        try:
            return self._stream(payload, expected_tokens, on_progress, cancel)
        except ReelForgeError as exc:
            if json_schema and "format" in exc.message.lower():
                payload["format"] = "json"  # very old Ollama: no JSON-schema support
                return self._stream(payload, expected_tokens, on_progress, cancel)
            raise

    def _stream(self, payload: dict[str, Any], expected_tokens: int, on_progress: ProgressFn,
                cancel: CancelFn) -> str:
        parts: list[str] = []
        n = 0
        try:
            with self.client.stream("POST", "/api/chat", json=payload, timeout=httpx.Timeout(10.0, read=900.0)) as r:
                if r.status_code >= 400:
                    r.read()
                    self._raise_for(r)
                for line in r.iter_lines():
                    if cancel():
                        raise JobCancelled()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if data.get("error"):
                        err = str(data["error"])
                        if any(m in err.lower() for m in _OOM_MARKERS):
                            raise OutOfMemory(f"Ollama ran out of memory: {err}")
                        raise ReelForgeError(f"Ollama error: {err}", code="llm_error", status=502)
                    chunk = (data.get("message") or {}).get("content", "")
                    if chunk:
                        parts.append(chunk)
                        n += 1
                        if n % 8 == 0:
                            on_progress(min(0.97, n / max(50, expected_tokens)), f"{n} tokens")
                    if data.get("done"):
                        break
        except httpx.TransportError as exc:
            raise unreachable("Ollama", self.base_url, exc, "ollama_unreachable")
        on_progress(1.0, None)
        text = "".join(parts)
        if not text.strip():
            raise BackendUnavailable("Ollama returned an empty answer.", code="llm_bad_output")
        return text
