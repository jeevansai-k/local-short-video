"""Story endpoints: brief, script editing, approvals, runs, regeneration, files."""

from __future__ import annotations

import asyncio
import random
import time
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, ValidationError

from ...errors import Conflict, NotFound, ValidationFailed
from ...jobs.queue import BUSY_STATES
from ...pipeline.gates import STAGE_FOR_GATE, approve, restamp_if_approved
from ...pipeline.stages import STAGE_IDS
from ...schemas.brief import Brief, brief_with_defaults
from ...schemas.script import Script, renumber_scenes
from ...security import validate_scene_id
from ...util.atomic import read_json
from ..preflight import build_preflight
from ..state import AppState, get_state

router = APIRouter(tags=["stories"])

MEDIA_DIRS = ("audio", "images", "clips", "subtitles", "final")
SERVE_EXT = {".wav", ".mp3", ".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".srt", ".vtt", ".ass", ".json",
             ".txt", ".log", ".jsonl"}


def _busy(state: AppState, project: str, story: str) -> dict[str, Any] | None:
    job = state.queue.active_for_story(project, story)
    return job if job and job["status"] in BUSY_STATES else None


def _require_idle(state: AppState, project: str, story: str) -> None:
    job = _busy(state, project, story)
    if job:
        raise Conflict("This story is being generated right now. Pause or cancel the job, or wait until it finishes.",
                       details={"job_id": job["id"], "status": job["status"]})


def _files(paths) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for d in MEDIA_DIRS:
        folder = paths.root / d
        items = []
        if folder.is_dir():
            for f in sorted(folder.iterdir()):
                if f.is_file() and f.suffix.lower() in SERVE_EXT and not f.name.endswith((".part.mp4", ".tmp")):
                    st = f.stat()
                    items.append({"name": f.name, "path": f"{d}/{f.name}", "size": st.st_size, "mtime": int(st.st_mtime)})
        out[d] = items
    return out


def story_detail(state: AppState, project: str, story: str) -> dict[str, Any]:
    store = state.projects.stories(project)
    paths = store.paths(story)
    brief = store.read_brief(story)
    script = store.read_script(story)
    st = store.read_state(story)
    tl = store.read_timeline(story)
    job = state.queue.active_for_story(project, story)
    if job is None and st.last_job_id:
        job = state.queue.get(st.last_job_id)
    return {
        "summary": store.summary(story),
        "brief": brief.model_dump(mode="json"),
        "script": script.model_dump(mode="json") if script else None,
        "state": st.model_dump(mode="json"),
        "timeline": tl.model_dump(mode="json") if tl else None,
        "job": job,
        "files": _files(paths),
        "qc_report": read_json(paths.final / "qc_report.json"),
        "metadata": read_json(paths.final / "metadata.json"),
        "path": str(paths.root),
        "brief_changed_since_script": bool(script and script.generated_by.get("brief_fingerprint") and
                                           script.generated_by.get("brief_fingerprint") != _brief_fp(brief)),
    }


def _brief_fp(brief: Brief) -> str:
    from ...util.ids import fingerprint

    return fingerprint(brief.model_dump(mode="json", exclude={"created_at", "updated_at"}))


def _needs_confirmation(state: AppState, project: str, story: str, confirm: bool, from_stage: str | None,
                        until_stage: str | None = None, regenerate_script: bool = False,
                        model_map: dict[str, str] | None = None) -> None:
    app = state.settings()
    if confirm or not app.require_heavy_confirmation:
        return
    pf = build_preflight(state, project, story, from_stage, until_stage, regenerate_script, model_map)
    if pf["requires_confirmation"]:
        raise Conflict("This run loads AI models on your GPU. Please review and confirm.", code="confirmation_required",
                       details={"preflight": pf})


# ----------------------------------------------------------------- stories
@router.get("/projects/{project}/stories")
def list_stories(project: str, state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return state.projects.stories(project).list()


@router.post("/projects/{project}/stories")
def create_story(project: str, body: dict[str, Any] = Body(...), state: AppState = Depends(get_state)) -> dict[str, Any]:
    cfg = state.projects.get_config(project)
    try:
        brief = brief_with_defaults(body, cfg.defaults)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValidationFailed(f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}",
                               details={"errors": exc.errors(include_url=False)})
    store = state.projects.stories(project)
    sid = store.create(brief)
    if brief.input_mode == "full_script":
        # fast track: use the pasted script as written (no model); script + approval are recorded as skipped
        from ...pipeline.fullscript import install_user_script

        install_user_script(store, sid, brief, state.projects.read_prompt(project, "image_style.txt").strip())
    return story_detail(state, project, sid)


@router.get("/projects/{project}/stories/{story}")
def get_story(project: str, story: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    return story_detail(state, project, story)


@router.delete("/projects/{project}/stories/{story}")
async def delete_story(project: str, story: str, delete_exports: bool = True,
                       state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Permanently delete a story in any state (failed, stalled, running, completed).

    1. any job for the story is aborted - for a running job the worker is asked to stop and we wait until it has;
    2. its jobs and events are removed from the database;
    3. the story folder (and, by default, its exported copies in output/) is deleted from disk.
    """
    state.projects.stories(project).paths(story)                      # 404 when it does not exist
    jobs = state.queue.list(project=project, story=story, limit=200)
    for j in jobs:
        if j["status"] in ("running", "cancelling"):
            if j["status"] == "running":
                state.queue.request(j["id"], "cancel")
        elif j["status"] in ("queued", "paused", "awaiting_approval", "blocked", "interrupted", "failed"):
            state.queue.request(j["id"], "cancel")
    deadline = time.monotonic() + 20
    while any(state.queue.require(j["id"])["status"] in ("running", "cancelling") for j in jobs):
        if time.monotonic() > deadline:
            raise Conflict("The running job is still stopping. Wait a few seconds and delete again.",
                           code="job_still_running")
        await asyncio.sleep(0.25)
    result = await asyncio.to_thread(state.projects.delete_story, project, story, delete_exports=delete_exports)
    ids = [j["id"] for j in jobs]
    if ids:
        marks = ",".join("?" * len(ids))
        state.db.execute(f"DELETE FROM job_events WHERE job_id IN ({marks})", tuple(ids))
        state.db.execute(f"DELETE FROM jobs WHERE id IN ({marks})", tuple(ids))
    state.hub.publish({"type": "story_deleted", "project": project, "story": story})
    return {"deleted": True, "project": project, "story": story, "jobs_removed": len(ids), **result}


@router.post("/projects/{project}/stories/{story}/duplicate")
def duplicate_story(project: str, story: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    store = state.projects.stories(project)
    brief = store.read_brief(story)
    brief = brief.model_copy(update={"title": (brief.title + " (copy)").strip() if brief.title else ""})
    sid = store.create(brief)
    return story_detail(state, project, sid)


@router.put("/projects/{project}/stories/{story}/brief")
def put_brief(project: str, story: str, body: dict[str, Any] = Body(...),
              state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_idle(state, project, story)
    store = state.projects.stories(project)
    current = store.read_brief(story).model_dump(mode="json")
    current.update(body)
    try:
        brief = Brief.model_validate(current)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValidationFailed(f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}",
                               details={"errors": exc.errors(include_url=False)})
    store.write_brief(story, brief)
    return story_detail(state, project, story)


class UseTextBody(BaseModel):
    text: str | None = None  # default: the story's current idea / topic text
    run: bool = True
    confirm_heavy: bool = False


@router.post("/projects/{project}/stories/{story}/use-text-as-script")
def use_text_as_script(project: str, story: str, body: UseTextBody = Body(default=UseTextBody()),
                       state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Treat the story's text as the finished script: no AI writer, no script approval, start at the voiceover."""
    from ...pipeline.fullscript import install_user_script

    _require_idle(state, project, story)
    store = state.projects.stories(project)
    current = store.read_brief(story).model_dump(mode="json")
    current["input_mode"] = "full_script"
    if body.text is not None:
        current["idea"] = body.text
    if not (current.get("idea") or "").strip():
        raise ValidationFailed("There is no text to use as the script. Paste your script first.")
    try:
        brief = Brief.model_validate(current)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValidationFailed(f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}",
                               details={"errors": exc.errors(include_url=False)})
    if body.run:
        _needs_confirmation(state, project, story, body.confirm_heavy, "voiceover")
    store.write_brief(story, brief)
    install_user_script(store, story, brief, state.projects.read_prompt(project, "image_style.txt").strip())
    job = None
    if body.run:
        job = state.queue.active_for_story(project, story)
        if job and job["status"] in ("awaiting_approval", "paused", "blocked", "interrupted"):
            state.queue.requeue(job["id"], plan_update={"from_stage": "voiceover", "until_stage": None, "regenerate_script": False},
                                message="Using your text as the script - starting at the voiceover")
        else:
            job = state.queue.enqueue(project, story, "pipeline", {"from_stage": "voiceover"})
    return {"job": job, "detail": story_detail(state, project, story)}


class ScriptBody(BaseModel):
    script: dict[str, Any]
    renumber: bool = True


@router.put("/projects/{project}/stories/{story}/script")
def put_script(project: str, story: str, body: ScriptBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_idle(state, project, story)
    store = state.projects.stories(project)
    data = dict(body.script)
    if body.renumber and isinstance(data.get("scenes"), list):
        data["scenes"] = renumber_scenes(data["scenes"])
    old = store.read_script(story)
    data.setdefault("generated_by", old.generated_by if old else {"backend": "manual"})
    data["edited_by_user"] = True
    try:
        script = Script.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ValidationFailed(f"Script is invalid - {'.'.join(str(x) for x in first['loc'])}: {first['msg']}",
                               details={"errors": exc.errors(include_url=False)})
    store.write_script(story, script)
    restamp_if_approved(store, story, "script")
    return story_detail(state, project, story)


class ScenePatch(BaseModel):
    narration: str | None = None
    caption_text: str | None = None
    on_screen_text: str | None = None
    image_prompt: str | None = None
    negative_prompt: str | None = None
    motion_prompt: str | None = None
    camera_move: str | None = None
    use_ai_motion: bool | None = None
    seed: int | None = None


@router.patch("/projects/{project}/stories/{story}/scenes/{scene_id}")
def patch_scene(project: str, story: str, scene_id: str, body: ScenePatch,
                state: AppState = Depends(get_state)) -> dict[str, Any]:
    validate_scene_id(scene_id)
    _require_idle(state, project, story)
    store = state.projects.stories(project)
    script = store.read_script(story)
    if script is None:
        raise NotFound("This story has no script yet.")
    data = script.model_dump(mode="json")
    found = False
    for s in data["scenes"]:
        if s["id"] == scene_id:
            for k, v in body.model_dump(exclude_unset=True).items():
                s[k] = v
            found = True
    if not found:
        raise NotFound(f"Scene {scene_id} not found.")
    data["edited_by_user"] = True
    try:
        new = Script.model_validate(data)
    except ValidationError as exc:
        raise ValidationFailed(f"Invalid scene: {exc.errors()[0]['msg']}",
                               details={"errors": exc.errors(include_url=False, include_context=False)})
    store.write_script(story, new)
    restamp_if_approved(store, story, "script")
    return story_detail(state, project, story)


# ----------------------------------------------------------------- running
class RunBody(BaseModel):
    from_stage: str | None = None
    until_stage: str | None = None
    confirm_heavy: bool = False
    regenerate_script: bool = False
    force_assembly: bool = False
    model_map: dict[str, str] | None = Field(
        None, description="Per-run model bindings (script_model, voice_model, keyframes_model, motion_model, "
                          "caption_model -> registry id) that override the global and project maps.")


def _clean_map(m: dict[str, str] | None) -> dict[str, str]:
    from ...schemas.settings import STAGE_MAP_KEYS

    bad = [k for k in (m or {}) if k not in STAGE_MAP_KEYS]
    if bad:
        raise ValidationFailed(f"Unknown model-map key(s): {', '.join(bad)}. Use {', '.join(STAGE_MAP_KEYS)}.")
    return {k: v for k, v in (m or {}).items() if v}


def _check_stage(name: str | None) -> None:
    if name is not None and name not in STAGE_IDS:
        raise ValidationFailed(f"Unknown stage '{name}'. Stages: {', '.join(STAGE_IDS)}")


@router.post("/projects/{project}/stories/{story}/preflight")
def preflight(project: str, story: str, body: RunBody = Body(default=RunBody()),
              state: AppState = Depends(get_state)) -> dict[str, Any]:
    _check_stage(body.from_stage)
    _check_stage(body.until_stage)
    return build_preflight(state, project, story, body.from_stage, body.until_stage, body.regenerate_script,
                           body.model_map)


@router.post("/projects/{project}/stories/{story}/run")
def run(project: str, story: str, body: RunBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _check_stage(body.from_stage)
    _check_stage(body.until_stage)
    state.projects.stories(project).paths(story)
    _needs_confirmation(state, project, story, body.confirm_heavy, body.from_stage, body.until_stage,
                        body.regenerate_script, body.model_map)
    plan = {"from_stage": body.from_stage, "until_stage": body.until_stage,
            "regenerate_script": body.regenerate_script, "force_assembly": body.force_assembly,
            "model_map": _clean_map(body.model_map)}
    job = state.queue.enqueue(project, story, "pipeline", plan)
    return {"job": job}


@router.post("/projects/{project}/stories/{story}/generate-script")
def generate_script(project: str, story: str, body: dict[str, Any] = Body(default={}),
                    state: AppState = Depends(get_state)) -> dict[str, Any]:
    store = state.projects.stories(project)
    has = store.read_script(story) is not None
    if has and not body.get("overwrite"):
        raise Conflict("This story already has a script. Regenerating replaces it (your edits are lost).",
                       code="overwrite_required")
    _needs_confirmation(state, project, story, bool(body.get("confirm_heavy")), "brief", "script", True)
    job = state.queue.enqueue(project, story, "pipeline",
                              {"from_stage": "brief", "until_stage": "script", "regenerate_script": True})
    return {"job": job}


class ApproveBody(BaseModel):
    gate: Literal["script", "final"]
    continue_: bool = Field(True, alias="continue")
    confirm_heavy: bool = False


@router.post("/projects/{project}/stories/{story}/approve")
def approve_gate(project: str, story: str, body: ApproveBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_idle(state, project, story)
    store = state.projects.stories(project)
    gate_stage = STAGE_FOR_GATE[body.gate]
    if body.continue_ and body.gate == "script":
        _needs_confirmation(state, project, story, body.confirm_heavy, gate_stage)
    approval = approve(store, story, body.gate)
    job = state.queue.active_for_story(project, story)
    if body.continue_:
        if job and job["status"] in ("awaiting_approval", "paused", "blocked", "interrupted"):
            state.queue.requeue(job["id"], plan_update={"from_stage": gate_stage}, message="Approved - continuing")
        elif job is None:
            job = state.queue.enqueue(project, story, "pipeline", {"from_stage": gate_stage})
    return {"approval": approval.model_dump(mode="json"), "detail": story_detail(state, project, story)}


class RegenBody(BaseModel):
    targets: list[Literal["voice", "image", "motion"]] = ["image"]
    new_seed: bool = True
    confirm_heavy: bool = False


@router.post("/projects/{project}/stories/{story}/scenes/{scene_id}/regenerate")
def regenerate_scene(project: str, story: str, scene_id: str, body: RegenBody,
                     state: AppState = Depends(get_state)) -> dict[str, Any]:
    validate_scene_id(scene_id)
    _require_idle(state, project, story)
    store = state.projects.stories(project)
    script = store.read_script(story)
    if script is None or script.scene(scene_id) is None:
        raise NotFound(f"Scene {scene_id} not found.")
    stage_for = {"voice": "voiceover", "image": "keyframes", "motion": "motion"}
    from_stage = min((stage_for[t] for t in body.targets), key=STAGE_IDS.index)
    _needs_confirmation(state, project, story, body.confirm_heavy, from_stage)
    if body.new_seed and ({"image", "motion"} & set(body.targets)):
        data = script.model_dump(mode="json")
        for s in data["scenes"]:
            if s["id"] == scene_id:
                s["seed"] = random.randint(0, 2**31 - 2)
        store.write_script(story, Script.model_validate(data))
        restamp_if_approved(store, story, "script")

    def mark(st) -> None:
        for t in body.targets:
            lst = st.force_regen.setdefault(stage_for[t], [])
            if scene_id not in lst:
                lst.append(scene_id)
    store.update_state(story, mark)
    job = state.queue.active_for_story(project, story)
    if job and job["status"] in ("awaiting_approval", "paused", "blocked", "interrupted"):
        state.queue.requeue(job["id"], plan_update={"from_stage": from_stage, "until_stage": None},
                            message=f"Regenerating scene {scene_id}")
        job = state.queue.get(job["id"])
    else:
        job = state.queue.enqueue(project, story, "pipeline", {"from_stage": from_stage})
    return {"job": job, "detail": story_detail(state, project, story)}


@router.post("/projects/{project}/stories/{story}/export")
def export(project: str, story: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_idle(state, project, story)
    store = state.projects.stories(project)
    approve(store, story, "final")
    job = state.queue.active_for_story(project, story)
    if job and job["status"] in ("awaiting_approval", "paused", "blocked", "interrupted"):
        state.queue.requeue(job["id"], plan_update={"from_stage": "final_review"}, message="Exporting")
        job = state.queue.get(job["id"])
    else:
        job = state.queue.enqueue(project, story, "pipeline", {"from_stage": "final_review"})
    return {"job": job}


@router.delete("/projects/{project}/stories/{story}/temp")
def clean_temp(project: str, story: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    _require_idle(state, project, story)
    return {"freed_bytes": state.projects.delete_story_temp(project, story)}


# ------------------------------------------------------------------- files
@router.get("/projects/{project}/stories/{story}/files/{relpath:path}")
def story_file(project: str, story: str, relpath: str, state: AppState = Depends(get_state)):
    from ...security import safe_join

    paths = state.projects.stories(project).paths(story)
    p = safe_join(paths.root, relpath)
    if p.suffix.lower() not in SERVE_EXT or not p.is_file():
        raise NotFound("File not found.")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@router.get("/projects/{project}/stories/{story}/log")
def story_log(project: str, story: str, tail: int = 400, state: AppState = Depends(get_state)) -> PlainTextResponse:
    paths = state.projects.stories(project).paths(story)
    f = paths.logs / "pipeline.log"
    if not f.is_file():
        return PlainTextResponse("")
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, min(5000, tail)):]
    return PlainTextResponse("\n".join(lines))
