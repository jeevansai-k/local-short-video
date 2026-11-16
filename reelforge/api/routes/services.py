"""System Doctor remediation: start the local services ReelForge needs, verify them, store executable paths."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ...errors import ValidationFailed
from ...runtime import services as svc
from ...settings_store import save_app_settings
from ..state import AppState, get_state

router = APIRouter(tags=["services"])


@router.get("/system/services")
async def list_services(state: AppState = Depends(get_state)) -> dict[str, Any]:
    items = await asyncio.to_thread(svc.status_all, state.settings(), state.env, state.supervisor)
    return {"services": items, "healthy": all(s["status"] in ("ok", "info") or not s["used"] for s in items)}


@router.post("/system/services/fix-all")
async def fix_all(state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Start every service your current settings use that is not healthy, in parallel, then re-check them all."""
    app, env, sup = state.settings(), state.env, state.supervisor
    before = await asyncio.to_thread(svc.status_all, app, env, sup)
    targets = [s["id"] for s in before if s["status"] not in ("ok", "info") and s["can_start"] and s["used"]]
    skipped = [{"service": s["id"], "reason": ("not used by your current settings" if not s["used"] else
                                                s["detail"] if not s["can_start"] else "healthy")}
               for s in before if s["id"] not in targets and s["status"] not in ("ok", "info")]

    def go(sid: str) -> dict[str, Any]:
        return svc.start(sid, app, env, sup).to_dict(env)

    def run_all() -> list[dict[str, Any]]:
        if not targets:
            return []
        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            return list(pool.map(go, targets))

    results = await asyncio.to_thread(run_all)
    after = await asyncio.to_thread(svc.status_all, app, env, sup)
    return {"results": results, "skipped": skipped, "services": after,
            "all_healthy": all(s["status"] in ("ok", "info") or not s["used"] for s in after)}


@router.post("/system/services/{service}/start")
async def start_service(service: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    if service not in svc.SERVICE_IDS:
        raise ValidationFailed(f"Unknown service '{service}'.")
    app, env, sup = state.settings(), state.env, state.supervisor
    result = await asyncio.to_thread(lambda: svc.start(service, app, env, sup).to_dict(env))
    result["status"] = await asyncio.to_thread(svc.status, service, app, env, sup)
    return result


class PathBody(BaseModel):
    path: str


@router.put("/system/services/{service}/path")
async def set_service_path(service: str, body: PathBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Tell ReelForge where the executable is (a file, or the folder that contains it)."""
    resolved = svc.resolve_user_path(service, body.path)
    app = state.settings()
    app.service_paths = {**app.service_paths, service: resolved}
    save_app_settings(state.db, app)
    return {"path": resolved, "status": await asyncio.to_thread(svc.status, service, app, state.env, state.supervisor)}
