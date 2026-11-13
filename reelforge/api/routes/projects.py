"""Project (story-type folder) endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from ...errors import NotFound, ValidationFailed
from ...projects.presets import preset_summaries
from ...schemas.project import ProjectConfig
from ...settings_store import patch_app_settings
from ..state import AppState, get_state

router = APIRouter(tags=["projects"])

SERVE_EXT = {".mp4", ".srt", ".vtt", ".jpg", ".jpeg", ".png", ".webp", ".txt", ".json", ".wav", ".mp3", ".m4a",
             ".ogg", ".flac", ".aac", ".ttf", ".otf", ".ass"}


class CreateProject(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    preset: str = "custom"
    slug: str | None = None
    description: str = ""
    activate: bool = True


@router.get("/presets")
def presets() -> list[dict[str, Any]]:
    return preset_summaries()


@router.get("/projects")
def list_projects(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return {"projects": state.projects.list(), "active": state.settings().active_project}


@router.post("/projects")
def create_project(body: CreateProject, state: AppState = Depends(get_state)) -> dict[str, Any]:
    cfg = state.projects.create(body.name, body.preset, slug=body.slug, description=body.description)
    if body.activate:
        patch_app_settings(state.db, {"active_project": cfg.slug})
    return {"project": state.projects.summary(cfg.slug), "config": cfg.model_dump(mode="json")}


@router.get("/projects/{project}")
def get_project(project: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    cfg = state.projects.get_config(project)
    return {"project": state.projects.summary(project), "config": cfg.model_dump(mode="json"),
            "stories": state.projects.stories(project).list()}


@router.put("/projects/{project}/config")
def put_config(project: str, body: dict[str, Any] = Body(...), state: AppState = Depends(get_state)) -> dict[str, Any]:
    current = state.projects.get_config(project).model_dump(mode="json")
    current.update({k: v for k, v in body.items() if k not in ("slug", "created_at", "schema_version")})
    try:
        cfg = ProjectConfig.model_validate(current)
    except ValidationError as exc:
        raise ValidationFailed(f"Invalid project config: {exc.errors()[0]['msg']}",
                               details={"errors": exc.errors(include_url=False)})
    cfg = state.projects.save_config(project, cfg)
    return {"config": cfg.model_dump(mode="json")}


@router.post("/projects/{project}/activate")
def activate(project: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    state.projects.get_config(project)
    patch_app_settings(state.db, {"active_project": project})
    return {"active": project}


# ------------------------------------------------------------------ prompts
@router.get("/projects/{project}/prompts")
def get_prompts(project: str, state: AppState = Depends(get_state)) -> dict[str, str]:
    return state.projects.prompts(project)


@router.put("/projects/{project}/prompts/{name}")
def put_prompt(project: str, name: str, body: dict[str, str] = Body(...),
               state: AppState = Depends(get_state)) -> dict[str, str]:
    state.projects.write_prompt(project, name, body.get("content", ""))
    return {"name": name, "content": state.projects.read_prompt(project, name)}


@router.delete("/projects/{project}/prompts/{name}")
def reset_prompt(project: str, name: str, state: AppState = Depends(get_state)) -> dict[str, str]:
    return {"name": name, "content": state.projects.reset_prompt(project, name)}


# ------------------------------------------------------------ brief templates
@router.get("/projects/{project}/brief-templates")
def list_brief_templates(project: str, state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return state.projects.brief_templates(project)


@router.post("/projects/{project}/brief-templates")
def save_brief_template(project: str, body: dict[str, Any] = Body(...),
                        state: AppState = Depends(get_state)) -> dict[str, str]:
    name = str(body.get("name") or "").strip()
    brief = body.get("brief")
    if not name or not isinstance(brief, dict):
        raise ValidationFailed("Send {name, brief}.")
    return {"name": state.projects.save_brief_template(project, name, brief)}


@router.delete("/projects/{project}/brief-templates/{name}")
def delete_brief_template(project: str, name: str, state: AppState = Depends(get_state)) -> dict[str, bool]:
    state.projects.delete_brief_template(project, name)
    return {"ok": True}


# ------------------------------------------------------------------- assets
@router.get("/projects/{project}/assets/{kind}")
def list_assets(project: str, kind: str, state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return state.projects.list_assets(project, kind)


@router.post("/projects/{project}/assets/{kind}")
async def upload_asset(project: str, kind: str, file: UploadFile = File(...),
                       state: AppState = Depends(get_state)) -> dict[str, Any]:
    data = await file.read(61 * 1024 * 1024)
    return state.projects.save_asset(project, kind, file.filename or kind, data)


@router.delete("/projects/{project}/assets/{kind}/{name}")
def delete_asset(project: str, kind: str, name: str, state: AppState = Depends(get_state)) -> dict[str, bool]:
    state.projects.delete_asset(project, kind, name)
    return {"ok": True}


# ------------------------------------------------------------------ outputs
@router.get("/projects/{project}/outputs")
def outputs(project: str, state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return state.projects.outputs(project)


@router.get("/projects/{project}/files/{relpath:path}")
def project_file(project: str, relpath: str, state: AppState = Depends(get_state)) -> FileResponse:
    p = state.projects.project_file(project, relpath)
    if p.suffix.lower() not in SERVE_EXT or not p.is_file():
        raise NotFound("File not found.")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@router.get("/recent")
def recent(limit: int = 12, state: AppState = Depends(get_state)) -> dict[str, Any]:
    return state.projects.recent(limit=max(1, min(50, limit)))
