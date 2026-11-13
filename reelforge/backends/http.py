"""Shared HTTP helpers for local engines (Ollama, ComfyUI, OpenAI-compatible servers)."""

from __future__ import annotations

import httpx

from ..errors import BackendUnavailable
from ..security import check_engine_url

DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=600.0, write=60.0, pool=10.0)


def make_client(base_url: str, *, allow_remote: bool = False, what: str = "engine",
                timeout: httpx.Timeout | float | None = None,
                transport: httpx.BaseTransport | None = None) -> httpx.Client:
    url = check_engine_url(base_url, allow_remote=allow_remote, what=what)
    # trust_env=False: never route local engine traffic through system proxies.
    return httpx.Client(base_url=url, timeout=timeout or DEFAULT_TIMEOUT, transport=transport, trust_env=False)


def unreachable(what: str, url: str, exc: Exception, code: str) -> BackendUnavailable:
    return BackendUnavailable(f"Cannot reach {what} at {url} ({type(exc).__name__}).", code=code,
                              details={"url": url, "error": str(exc)})
