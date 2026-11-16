"""FastAPI application factory."""

from __future__ import annotations

import inspect
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..config import Settings, get_settings
from ..errors import ReelForgeError, error_payload
from ..logging_setup import setup_logging
from .routes import (
    downloads,
    fs,
    jobs,
    llm,
    models,
    projects,
    resources,
    services,
    settings,
    stories,
    system,
    workflow,
)
from .security_mw import LocalSecurityMiddleware
from .state import AppState

log = logging.getLogger("reelforge.api")

NO_UI_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>ReelForge</title></head>
<body style="font-family:system-ui;background:#0b0d12;color:#e6e8ee;padding:40px;max-width:720px;margin:auto">
<h1>ReelForge API is running</h1>
<p>The web UI build was not found at <code>{dist}</code>.</p>
<p>Build it once with Node.js 20+:</p>
<pre style="background:#151923;padding:12px;border-radius:8px">cd frontend
npm install
npm run build</pre>
<p>Then reload this page. API health: <a style="color:#7aa2ff" href="/api/health">/api/health</a></p>
</body></html>"""


def create_app(env: Settings | None = None, *, start_worker: bool = True) -> FastAPI:
    env = env or get_settings()
    setup_logging(env.log_level, env.logs_path, "app.log")
    state = AppState(env, start_worker=start_worker)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await state.startup()
        log.info("ReelForge %s ready on %s", __version__, env.base_url)
        try:
            yield
        finally:
            await state.shutdown()

    kwargs = {}
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        # newer FastAPI versions ship optional OpenTelemetry hooks: keep everything local
        kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False, "auto_configure": False}
    app = FastAPI(title="ReelForge", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url="/api/openapi.json", lifespan=lifespan, **kwargs)
    app.state.rf = state
    app.add_middleware(LocalSecurityMiddleware, port=env.port, dev=env.dev,
                       extra_hosts=[env.host] if env.allow_lan else [])

    @app.exception_handler(ReelForgeError)
    async def _rf_error(request: Request, exc: ReelForgeError):
        return JSONResponse(status_code=exc.status, content={"error": exc.to_dict()})

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        errs = exc.errors()
        first = errs[0] if errs else {}
        loc = ".".join(str(x) for x in first.get("loc", []) if x != "body")
        return JSONResponse(status_code=422, content={"error": {
            "code": "validation_error", "message": f"{loc}: {first.get('msg', 'invalid request')}".strip(": "),
            "advice": [], "details": {"errors": [{k: v for k, v in e.items() if k in ("loc", "msg", "type")} for e in errs]}}})

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": {
            "code": "http_error", "message": str(exc.detail), "advice": [], "details": {}}})

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"error": error_payload(exc)})

    for r in (system.router, settings.router, projects.router, stories.router, jobs.router, workflow.router, llm.router, services.router, resources.router,
              models.router, downloads.router, fs.router):
        app.include_router(r, prefix="/api")

    dist = env.frontend_path
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": "Unknown API route.",
                                                                     "advice": [], "details": {}}})
        index = dist / "index.html"
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(dist.resolve()) and candidate.name != "index.html":
                return FileResponse(candidate)
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(NO_UI_PAGE.format(dist=Path(dist)))

    return app
