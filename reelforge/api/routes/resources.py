"""Dashboard "Resources" hub: GPU / RAM / CPU, disk breakdown, loaded models, active assignments, services."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from ...errors import ReelForgeError
from ...models.llm_discovery import discover
from ...models.workflow import STAGES, resolve_stage_models
from ...runtime import services as svc
from ...runtime import storage
from ...runtime.resources import system_snapshot
from ..state import AppState, get_state

router = APIRouter(tags=["resources"])

SOURCE_LABEL = {"script_model": "Script", "voice_model": "Voice", "keyframes_model": "Keyframes",
                "motion_model": "Motion", "caption_model": "Captions"}


def _assignments(state: AppState) -> dict[str, Any]:
    app = state.settings()
    active = app.active_project if app.active_project and state.projects.exists(app.active_project) else None
    cfg = state.projects.get_config(active) if active else None
    try:
        res = resolve_stage_models(app, cfg, state.db)
    except ReelForgeError as exc:
        return {"project": active, "error": exc.message, "stages": []}
    sm = res.sm
    bound = {b["key"]: b for b in res.bindings}
    rows = []
    for key, spec in STAGES.items():
        c = getattr(sm, spec.cfg)
        b = bound.get(key)
        if spec.cfg == "llm":
            name, backend = c.model or "(not set)", c.backend
        elif spec.cfg == "tts":
            name, backend = (c.model_path.replace("\\", "/").rsplit("/", 1)[-1] or "(not set)"), c.backend
        elif spec.cfg == "image":
            name, backend = (c.models.get("unet_name") or c.models.get("ckpt_name") or c.template), c.backend
        elif spec.cfg == "video":
            name, backend = ((c.models.get("unet_name") or c.template) if c.backend != "none" else "Ken Burns (no model)"), c.backend
        else:
            name, backend = ((c.model_path.replace("\\", "/").rsplit("/", 1)[-1]) if c.backend != "script"
                             else "Script / TTS timing (no model)"), c.backend
        rows.append({"key": key, "label": SOURCE_LABEL[key], "stage": spec.stage, "name": (b or {}).get("name") or name,
                     "backend": backend, "from_workflow": b is not None})
    return {"project": active, "stages": rows, "warnings": res.warnings}


def _detail(state: AppState) -> dict[str, Any]:
    app, env = state.settings(), state.env
    snap = system_snapshot({"models": env.models_path, "projects": env.projects_path}, with_processes=True)
    models_bytes = int((state.db.query_one("SELECT COALESCE(SUM(size),0) AS n, COUNT(*) AS c FROM models") or {}).get("n") or 0)
    models_count = int((state.db.query_one("SELECT COUNT(*) AS c FROM models") or {}).get("c") or 0)
    disc = discover(app, env)
    loaded = [{"provider": m["provider_label"], "model": m["model"], "vram_gb": m["vram_gb"]}
              for m in disc["models"] if m.get("loaded")]
    sup = state.supervisor.status()
    return {
        "gpu": snap["gpu"], "ram": snap["ram"], "cpu": snap["cpu"], "disk": snap["disk"],
        "worker": {"running": sup.get("running"), "state": sup.get("state"), "pid": sup.get("pid"),
                   "current_job": sup.get("current_job"), "loaded_model": sup.get("loaded_model")},
        "storage": {**storage.breakdown(env.projects_path, env.cache_path, models_bytes), "models_count": models_count},
        "loaded_models": loaded, "servers": disc["providers"],
        "assignments": _assignments(state),
        "services": svc.status_all(app, env, state.supervisor),
    }


@router.get("/system/resources/detail")
async def resources_detail(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return await asyncio.to_thread(_detail, state)


@router.post("/system/cache/clear")
async def clear_cache(state: AppState = Depends(get_state)) -> dict[str, Any]:
    """"Clear Temp Cache": story temp/ folders and data/cache. Stories with a running job are skipped."""
    busy = {(j["project"], j["story"]) for j in state.queue.list(status="active", limit=500) if j.get("story")}
    result = await asyncio.to_thread(storage.clear_temp, state.env.projects_path, state.env.cache_path, busy)
    return result

