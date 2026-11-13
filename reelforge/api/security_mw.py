"""Local-only request guard (pure ASGI so streaming responses are unaffected).

* Host header must be a loopback name (blocks DNS-rebinding attacks).
* State-changing requests from a browser must come from our own origin
  (blocks other websites from driving the local API - CSRF).
* JSON endpoints only accept ``application/json`` bodies; uploads use multipart.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from starlette.types import ASGIApp, Receive, Scope, Send

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class LocalSecurityMiddleware:
    def __init__(self, app: ASGIApp, *, port: int, extra_hosts: Iterable[str] = (), dev: bool = False) -> None:
        self.app = app
        hosts = {"127.0.0.1", "localhost", "::1", "[::1]", *extra_hosts}
        self.allowed_hosts = {h.lower() for h in hosts}
        origins = set()
        for h in hosts:
            hh = f"[{h}]" if ":" in h and not h.startswith("[") else h
            origins.add(f"http://{hh}:{port}")
            if port == 80:
                origins.add(f"http://{hh}")
        if dev:
            origins |= {"http://localhost:5173", "http://127.0.0.1:5173"}
        self.allowed_origins = origins

    async def _reject(self, send: Send, status: int, code: str, message: str) -> None:
        body = json.dumps({"error": {"code": code, "message": message, "advice": [], "details": {}}}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = headers.get("host", "")
        hostname = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        if hostname.lower() not in self.allowed_hosts:
            await self._reject(send, 400, "invalid_host",
                               f"Host '{host}' is not allowed. Open ReelForge via http://127.0.0.1 or http://localhost.")
            return
        if scope["type"] == "http" and scope.get("method", "GET").upper() in UNSAFE:
            origin = headers.get("origin")
            if origin and origin.lower() not in self.allowed_origins:
                await self._reject(send, 403, "forbidden_origin",
                                   "Cross-site request blocked: requests must come from the ReelForge page itself.")
                return
            path = scope.get("path", "")
            ctype = headers.get("content-type", "").split(";")[0].strip().lower()
            has_body = headers.get("content-length", "0") not in ("", "0") or "transfer-encoding" in headers
            if path.startswith("/api/") and has_body and ctype not in ("application/json", "multipart/form-data"):
                await self._reject(send, 415, "unsupported_media_type", "Send JSON (Content-Type: application/json).")
                return
            if ctype == "multipart/form-data" and "/assets/" not in path:
                await self._reject(send, 415, "unsupported_media_type", "File uploads are only accepted for assets.")
                return
        await self.app(scope, receive, send)
