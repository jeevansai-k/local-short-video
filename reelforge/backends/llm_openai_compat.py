"""OpenAI-compatible local server backend (LM Studio, llama.cpp ``llama-server``,
KoboldCpp, vLLM, ...). Lets GGUF files be used without Ollama.

Note: the API has no way to unload the model; the runtime manager warns that the
server keeps its VRAM until you stop it.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from ..errors import (
    BackendUnavailable,
    JobCancelled,
    ModelLoadFailed,
    ModelNotConfigured,
    OutOfMemory,
    ReelForgeError,
)
from .base import CancelFn, LLMBackend, ProgressFn, _never, _noop_progress
from .failures import is_load_failure
from .http import make_client, unreachable


class OpenAICompatLLM(LLMBackend):
    engine = "openai_compat"
    name = "openai_compat"
    heavy = True
    supports_offload = True

    def __init__(self, base_url: str, model: str, *, temperature: float = 0.8, max_tokens: int = 2048,
                 allow_remote: bool = False, transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.client = make_client(self.base_url, allow_remote=allow_remote, what="OpenAI-compatible server",
                                  transport=transport)

    def model_label(self) -> str:
        return self.model or "(server default)"

    def list_models(self) -> list[str]:
        try:
            r = self.client.get("/models", timeout=8)
        except httpx.TransportError as exc:
            raise unreachable("the OpenAI-compatible server", self.base_url, exc, "openai_compat_unreachable")
        if r.status_code >= 400:
            raise BackendUnavailable(f"Server answered {r.status_code} on /models.", code="openai_compat_unreachable")
        return [m.get("id", "") for m in r.json().get("data", [])]

    def check(self) -> None:
        models = self.list_models()
        if not self.model:
            if not models:
                raise ModelNotConfigured("The server reports no model. Load one in LM Studio / llama-server.")
            if len(models) > 1:  # never guess: the first one may be a huge model that cannot load
                raise ModelNotConfigured(
                    f"The server lists {len(models)} models and no model is selected, so ReelForge will not guess.",
                    code="model_not_configured",
                    advice=["Open Models → Workflow models and choose the LM Studio model for the Script writer.",
                            "Server models: " + ", ".join(models[:8])])
            self.model = models[0]
        elif models and self.model not in models:
            raise ModelNotConfigured(
                f"The server has no model named '{self.model}'.", code="model_missing",
                advice=["Server models: " + ", ".join(models[:8]), "Re-select the model in Workflow models."])

    def generate(self, system: str, user: str, *, json_schema: dict[str, Any] | None = None,
                 expected_tokens: int = 800, on_progress: ProgressFn = _noop_progress,
                 cancel: CancelFn = _never) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": True,
            "response_format": {"type": "json_object"},
        }
        try:
            return self._stream(payload, expected_tokens, on_progress, cancel)
        except ReelForgeError as exc:
            if exc.details.get("status") == 400 and "response_format" in payload and not exc.details.get("load_failure"):
                payload.pop("response_format")  # not every server supports it
                return self._stream(payload, expected_tokens, on_progress, cancel)
            raise

    def _stream(self, payload: dict[str, Any], expected_tokens: int, on_progress: ProgressFn,
                cancel: CancelFn) -> str:
        parts: list[str] = []
        n = 0
        try:
            with self.client.stream("POST", "/chat/completions", json=payload,
                                    timeout=httpx.Timeout(10.0, read=900.0)) as r:
                if r.status_code >= 400:
                    body = r.read().decode("utf-8", "replace")
                    if "out of memory" in body.lower():
                        raise OutOfMemory(f"The LLM server ran out of memory: {body[:300]}")
                    if is_load_failure(body):
                        raise ModelLoadFailed(
                            f"The server could not load the model '{self.model}' (it is probably too large for this "
                            f"PC). Server said: {body[:300]}",
                            advice=["Choose a smaller model below, then retry this step.",
                                    "Eject the model in LM Studio if it is half-loaded."],
                            details={"status": r.status_code, "load_failure": True, "model": self.model,
                                     "provider": "lmstudio"})
                    raise ReelForgeError(f"LLM server error {r.status_code}: {body[:300]}", code="llm_error",
                                         status=502, details={"status": r.status_code})
                for line in r.iter_lines():
                    if cancel():
                        raise JobCancelled()
                    if not line or not line.startswith("data:"):
                        continue
                    data_s = line[5:].strip()
                    if data_s == "[DONE]":
                        break
                    try:
                        data = json.loads(data_s)
                    except json.JSONDecodeError:
                        continue
                    for ch in data.get("choices", []):
                        delta = (ch.get("delta") or {}).get("content") or (ch.get("message") or {}).get("content")
                        if delta:
                            parts.append(delta)
                            n += 1
                            if n % 8 == 0:
                                on_progress(min(0.97, n / max(50, expected_tokens)), f"{n} tokens")
        except httpx.TransportError as exc:
            raise unreachable("the OpenAI-compatible server", self.base_url, exc, "openai_compat_unreachable")
        on_progress(1.0, None)
        text = "".join(parts)
        if not text.strip():
            raise BackendUnavailable("The LLM server returned an empty answer.", code="llm_bad_output")
        return text
