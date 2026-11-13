"""UI-editable settings."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from pydantic import ValidationError

from ...errors import ValidationFailed
from ...schemas.settings import AppSettings, deep_merge
from ...security import check_engine_url
from ...settings_store import save_app_settings
from ..state import AppState, get_state

router = APIRouter(tags=["settings"])


def _env_info(state: AppState) -> dict[str, Any]:
    env = state.env
    return {"host": env.host, "port": env.port, "projects_dir": str(env.projects_path),
            "data_dir": str(env.data_path), "models_dir": str(env.models_path), "offline": env.offline,
            "allow_remote_backends": env.allow_remote_backends, "dev": env.dev,
            "hf_token_set": env.hf_token is not None, "autostart_worker": env.autostart_worker,
            "mock_delay_scale": env.mock_delay_scale}


@router.get("/settings")
def get_settings(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return {"settings": state.settings().model_dump(mode="json"), "env": _env_info(state)}


@router.put("/settings")
def put_settings(patch: dict[str, Any] = Body(...), state: AppState = Depends(get_state)) -> dict[str, Any]:
    current = state.settings().model_dump(mode="json")
    merged = deep_merge(current, patch)
    try:
        new = AppSettings.model_validate(merged)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValidationFailed(f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}",
                               details={"errors": exc.errors(include_url=False)})
    allow = state.env.allow_remote_backends
    new.ollama_url = check_engine_url(new.ollama_url, allow_remote=allow, what="Ollama")
    new.comfyui.url = check_engine_url(new.comfyui.url, allow_remote=allow, what="ComfyUI")
    new.openai_compat_url = check_engine_url(new.openai_compat_url, allow_remote=allow, what="OpenAI-compatible server")
    if new.active_project and not state.projects.exists(new.active_project):
        new.active_project = None
    save_app_settings(state.db, new)
    state.hub.publish({"type": "settings", "settings": new.model_dump(mode="json")})
    return {"settings": new.model_dump(mode="json"), "env": _env_info(state)}
