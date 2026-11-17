"""A tiny local HTTP server that speaks enough of LM Studio's and Ollama's APIs for the tests.

It records every chat request body, so tests can assert exactly which ``"model"`` string was sent, and it can
simulate LM Studio crashing (SIGSEGV) while loading a model that is too big.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SEGV = ('Failed to load model "{m}". Error: Engine protocol runtime llama-server for kzoFp0s5FecxhteSTPpu4lFZ exited '
        "before becoming healthy. exitCode=null, signal=SIGSEGV")


class FakeLLMServers:
    def __init__(self, script_json: str = "{}") -> None:
        self.lm_models: list[dict[str, Any]] = []        # LM Studio /api/v0/models rows
        self.ollama_models: list[dict[str, Any]] = []    # Ollama /api/tags rows
        self.ollama_loaded: list[str] = []
        self.fail_models: set[str] = set()               # chat requests for these -> 400 + SIGSEGV text
        self.chat_requests: list[dict[str, Any]] = []
        self.script_json = script_json
        self.native_api = True                           # False -> only /v1/models (llama.cpp style)
        self.blobs: dict[str, int] = {}                  # Ollama blob digest -> bytes received
        self.created: list[dict[str, Any]] = []          # Ollama /api/create bodies
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _json(self, code: int, body: Any) -> None:
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/v0/models" and owner.native_api:
                    return self._json(200, {"data": owner.lm_models})
                if self.path == "/v1/models":
                    return self._json(200, {"data": [{"id": m["id"]} for m in owner.lm_models]})
                if self.path == "/api/tags":
                    return self._json(200, {"models": owner.ollama_models})
                if self.path == "/api/ps":
                    return self._json(200, {"models": [{"name": n} for n in owner.ollama_loaded]})
                if self.path == "/api/version":
                    return self._json(200, {"version": "0.0-test"})
                self._json(404, {"error": "not found"})

            def do_HEAD(self) -> None:  # noqa: N802
                code = 200 if self.path.startswith("/api/blobs/") and self.path.split("/")[-1] in owner.blobs else 404
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _raw(self) -> bytes:
                if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                    out = b""
                    while True:
                        size = int(self.rfile.readline().strip() or b"0", 16)
                        if size == 0:
                            self.rfile.readline()
                            return out
                        out += self.rfile.read(size)
                        self.rfile.readline()
                return self.rfile.read(int(self.headers.get("Content-Length", 0)))

            def do_POST(self) -> None:  # noqa: N802
                if self.path.startswith("/api/blobs/"):
                    owner.blobs[self.path.split("/")[-1]] = len(self._raw())
                    self.send_response(201)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/api/create":
                    body = json.loads(self._raw() or b"{}")
                    if not all(d in owner.blobs for d in (body.get("files") or {}).values()):
                        return self._json(400, {"error": "blob not found"})
                    owner.created.append(body)
                    owner.ollama_models.append({"name": f"{body['model']}:latest", "model": f"{body['model']}:latest",
                                                "size": 1, "details": {"format": "gguf"}})
                    return self._json(200, {"status": "success"})
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path == "/__control":      # lets an external harness change what the "server" offers
                    for m in body.get("add_lm", []):
                        owner.add_lm(m["id"], bool(m.get("loaded")))
                    owner.fail_models = set(body.get("fail", owner.fail_models))
                    return self._json(200, {"ok": True, "models": [m["id"] for m in owner.lm_models],
                                            "requests": [r.get("model") for r in owner.chat_requests]})
                if self.path == "/v1/chat/completions":
                    owner.chat_requests.append(body)
                    model = body.get("model", "")
                    if model in owner.fail_models:
                        return self._json(400, {"error": {"message": SEGV.format(m=model),
                                                          "type": "invalid_request_error", "param": "model"}})
                    if not body.get("stream"):
                        return self._json(200, {"choices": [{"message": {"content": "H"}}]})
                    content = owner.script_json
                    chunks = [content[i:i + 400] for i in range(0, len(content), 400)]
                    payload = "".join("data: " + json.dumps({"choices": [{"delta": {"content": c}}]}) + "\n\n"
                                      for c in chunks) + "data: [DONE]\n\n"
                    data = payload.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if self.path == "/api/generate":
                    owner.chat_requests.append(body)
                    if body.get("model") in owner.fail_models:
                        return self._json(500, {"error": "model requires more system memory than is available"})
                    return self._json(200, {"response": "H", "done": True})
                self._json(404, {"error": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def lmstudio_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def ollama_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def add_lm(self, model_id: str, loaded: bool = False, quant: str = "Q4_K_M", arch: str = "qwen3") -> None:
        self.lm_models.append({"id": model_id, "type": "llm", "state": "loaded" if loaded else "not-loaded",
                               "quantization": quant, "arch": arch, "max_context_length": 32768})

    def stop(self) -> None:
        self.httpd.shutdown()
