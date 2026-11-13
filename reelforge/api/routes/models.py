"""Model folders, scanning, detected models, stage assignment, engine status."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import threading
import time
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, ValidationError

from ...backends.comfyui.templates import list_templates
from ...backends.registry import BackendFactory, effective_stage_models
from ...errors import NotFound, ValidationFailed
from ...models.catalog import load_catalog
from ...models.compat import hardware_budget
from ...schemas.settings import StageModels, deep_merge
from ...security import check_engine_url
from ...settings_store import save_app_settings
from ..state import AppState, get_state

router = APIRouter(tags=["models"])
_object_info_cache: dict[str, Any] = {"t": 0.0, "url": None, "data": None}


class FolderBody(BaseModel):
    path: str
    label: str = ""
    scan: bool = True


def _scan_async(state: AppState, folder_ids: list[int] | None = None) -> None:
    reserve = state.settings().vram_reserve_gb

    def go() -> None:
        try:
            state.scanner.scan(folder_ids, reserve_gb=reserve)
        except Exception as exc:  # already running / folder issues are reported via status
            state.scanner.status.message = str(exc)
    threading.Thread(target=go, name="model-scan", daemon=True).start()


@router.get("/models/folders")
def folders(state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return state.scanner.folders()


@router.post("/models/folders")
def add_folder(body: FolderBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    row = state.scanner.add_folder(body.path, body.label)
    if body.scan:
        _scan_async(state, [row["id"]])
    return row


@router.delete("/models/folders/{folder_id}")
def remove_folder(folder_id: int, state: AppState = Depends(get_state)) -> dict[str, bool]:
    state.scanner.remove_folder(folder_id)
    return {"ok": True}


@router.get("/models/folders/suggestions")
def suggestions(state: AppState = Depends(get_state)) -> list[dict[str, str]]:
    return state.scanner.suggestions()


@router.post("/models/scan")
def scan(body: dict[str, Any] = Body(default={}), state: AppState = Depends(get_state)) -> dict[str, Any]:
    if state.scanner.status.running:
        return state.scanner.status.to_dict()
    _scan_async(state, body.get("folder_ids"))
    time.sleep(0.05)
    return state.scanner.status.to_dict()


@router.get("/models/scan")
def scan_status(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return state.scanner.status.to_dict()


@router.get("/models")
def list_models(kind: str | None = None, state: AppState = Depends(get_state)) -> dict[str, Any]:
    return {"models": state.scanner.list(kind), "hardware": hardware_budget(state.settings().vram_reserve_gb),
            "scan": state.scanner.status.to_dict()}


# ------------------------------------------------------------ stage config
def _project_cfg(state: AppState, project: str | None):
    if project:
        return state.projects.get_config(project)
    active = state.settings().active_project
    if active and state.projects.exists(active):
        return state.projects.get_config(active)
    return None


@router.get("/models/stages")
def stages(project: str | None = None, state: AppState = Depends(get_state)) -> dict[str, Any]:
    app = state.settings()
    cfg = _project_cfg(state, project)
    return {"mode": app.mode, "global": app.stage_models.model_dump(mode="json"),
            "project": cfg.slug if cfg else None, "project_overrides": cfg.stage_models if cfg else {},
            "effective": effective_stage_models(app, cfg).model_dump(mode="json")}


class StageUpdate(BaseModel):
    config: dict[str, Any]
    scope: Literal["global", "project"] = "global"
    project: str | None = None
    replace: bool = False


@router.put("/models/stages/{stage}")
def update_stage(stage: Literal["llm", "tts", "image", "video", "align"], body: StageUpdate,
                 state: AppState = Depends(get_state)) -> dict[str, Any]:
    app = state.settings()
    if body.scope == "project":
        cfg = _project_cfg(state, body.project)
        if cfg is None:
            raise ValidationFailed("No project selected for a project-level override.")
        cur = dict(cfg.stage_models)
        cur[stage] = body.config if body.replace else deep_merge(cur.get(stage, {}), body.config)
        if not cur[stage]:
            cur.pop(stage)
        try:
            StageModels.model_validate(deep_merge(app.stage_models.model_dump(), cur))
        except ValidationError as exc:
            raise ValidationFailed(f"Invalid {stage} settings: {exc.errors()[0]['msg']}")
        cfg.stage_models = cur
        state.projects.save_config(cfg.slug, cfg)
    else:
        merged = app.stage_models.model_dump()
        merged[stage] = body.config if body.replace else deep_merge(merged[stage], body.config)
        try:
            app.stage_models = StageModels.model_validate(merged)
        except ValidationError as exc:
            raise ValidationFailed(f"Invalid {stage} settings: {exc.errors()[0]['msg']}")
        save_app_settings(state.db, app)
    return stages(body.project, state)


@router.post("/models/{model_id}/use")
def use_model(model_id: str, body: dict[str, Any] = Body(default={}), state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Assign a detected model to the stage it fits (fills the stage config for you)."""
    rec = state.scanner.get(model_id)
    app = state.settings()
    sm = app.stage_models
    kind, fam, fmt = rec.get("kind"), rec.get("family", ""), rec.get("format")
    comfy_name = (rec.get("comfy") or {}).get("name")
    note = ""
    if kind == "llm" and fmt == "ollama":
        sm.llm.backend, sm.llm.model = "ollama", rec["name"]
    elif kind == "llm":
        sm.llm.backend = "openai_compat"
        sm.llm.model = ""
        note = "Load this GGUF in LM Studio / llama.cpp server, then ReelForge uses the server's loaded model."
    elif kind == "tts" and fam == "kokoro":
        sm.tts.backend, sm.tts.model_path = "kokoro_onnx", rec["path"]
        sm.tts.voices_path = rec.get("details", {}).get("voices_file") or sm.tts.voices_path
    elif kind == "tts" and fam == "piper":
        sm.tts.backend, sm.tts.model_path = "piper", rec["path"]
    elif kind == "stt" and fam == "faster_whisper":
        sm.align.backend, sm.align.model_path = "faster_whisper", rec["path"]
    elif kind == "image" and comfy_name:
        role = rec.get("details", {}).get("role")
        if fam == "flux":
            sm.image.backend, sm.image.template = "comfyui", "flux_schnell_gguf_t2i"
            sm.image.models["unet_name"] = comfy_name
            if rec.get("format") != "gguf":
                note = "The built-in FLUX template loads GGUF files; for .safetensors use a custom workflow."
        elif fam in ("sdxl", "sd15", "sd", "sd2") and role == "checkpoint":
            sm.image.backend = "comfyui"
            sm.image.template = "sd15_t2i" if fam in ("sd15", "sd", "sd2") else "sdxl_t2i"
            sm.image.models["ckpt_name"] = comfy_name
        else:
            raise ValidationFailed(f"No built-in template for this {fam or 'image'} model; add a custom ComfyUI workflow.")
    elif kind == "video" and comfy_name and fam == "wan22_5b":
        sm.video.backend = "comfyui"
        sm.video.template = "wan22_ti2v_5b_gguf_i2v" if fmt == "gguf" else "wan22_ti2v_5b_i2v"
        sm.video.models["unet_name"] = comfy_name
    elif kind == "vae" and comfy_name:
        if fam == "flux_vae":
            sm.image.models["vae_name"] = comfy_name
        elif fam == "wan22_vae":
            sm.video.models["vae_name"] = comfy_name
        else:
            raise ValidationFailed("This VAE does not match a built-in template slot.")
    elif kind == "text_encoder" and comfy_name:
        if fam == "t5xxl":
            sm.image.models["clip_name1"] = comfy_name
        elif fam == "clip_l":
            sm.image.models["clip_name2"] = comfy_name
        elif fam == "umt5":
            sm.video.models["clip_name"] = comfy_name
        else:
            raise ValidationFailed("This text encoder does not match a built-in template slot.")
    else:
        raise ValidationFailed("ReelForge cannot use this model directly (see its notes).")
    app.stage_models = sm
    save_app_settings(state.db, app)
    return {"note": note, **stages(None, state)}


# --------------------------------------------------------------- engines
def _get_json(url: str, timeout: float = 2.0) -> tuple[bool, Any]:
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as c:
            r = c.get(url)
            if r.status_code >= 400:
                return False, f"HTTP {r.status_code}"
            return True, r.json()
    except Exception as exc:
        return False, type(exc).__name__


def _backends_status(state: AppState) -> dict[str, Any]:
    app = state.settings()
    allow = state.env.allow_remote_backends
    out: dict[str, Any] = {}
    try:
        base = check_engine_url(app.ollama_url, allow_remote=allow, what="Ollama")
        ok, ver = _get_json(base + "/api/version")
        info: dict[str, Any] = {"url": base, "reachable": ok}
        if ok:
            info["version"] = ver.get("version")
            _, tags = _get_json(base + "/api/tags", 4)
            _, ps = _get_json(base + "/api/ps")
            info["models"] = [{"name": m.get("name"), "size_gb": round((m.get("size") or 0) / 1024**3, 2),
                               "params": (m.get("details") or {}).get("parameter_size"),
                               "quant": (m.get("details") or {}).get("quantization_level")}
                              for m in (tags or {}).get("models", [])] if isinstance(tags, dict) else []
            info["loaded"] = [{"name": m.get("name"), "vram_gb": round((m.get("size_vram") or 0) / 1024**3, 2)}
                              for m in (ps or {}).get("models", [])] if isinstance(ps, dict) else []
        else:
            info["error"] = ver
        out["ollama"] = info
    except ValidationFailed as exc:
        out["ollama"] = {"url": app.ollama_url, "reachable": False, "error": exc.message}
    try:
        base = check_engine_url(app.comfyui.url, allow_remote=allow, what="ComfyUI")
        ok, stats = _get_json(base + "/system_stats")
        info = {"url": base, "reachable": ok, "managed": app.comfyui.managed}
        if ok and isinstance(stats, dict):
            dev = (stats.get("devices") or [{}])[0]
            info.update(version=(stats.get("system") or {}).get("comfyui_version"), device=dev.get("name"),
                        vram_total_gb=round((dev.get("vram_total") or 0) / 1024**3, 2),
                        vram_free_gb=round((dev.get("vram_free") or 0) / 1024**3, 2))
            ok2, gguf = _get_json(base + "/object_info/UnetLoaderGGUF")
            info["gguf_nodes"] = bool(ok2 and isinstance(gguf, dict) and gguf)
        else:
            info["error"] = stats
        out["comfyui"] = info
    except ValidationFailed as exc:
        out["comfyui"] = {"url": app.comfyui.url, "reachable": False, "error": exc.message}
    try:
        base = check_engine_url(app.openai_compat_url, allow_remote=allow, what="OpenAI-compatible server")
        ok, data = _get_json(base + "/models")
        out["openai_compat"] = {"url": base, "reachable": ok,
                                "models": [m.get("id") for m in (data or {}).get("data", [])] if ok and isinstance(data, dict) else [],
                                "error": None if ok else data}
    except ValidationFailed as exc:
        out["openai_compat"] = {"url": app.openai_compat_url, "reachable": False, "error": exc.message}
    out["packages"] = {m: importlib.util.find_spec(m) is not None for m in ("kokoro_onnx", "piper", "faster_whisper")}
    return out


@router.get("/models/backends")
async def backends(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return await asyncio.to_thread(_backends_status, state)


@router.get("/models/comfyui/templates")
async def comfy_templates(project: str | None = None, state: AppState = Depends(get_state)) -> dict[str, Any]:
    cfg = _project_cfg(state, project)
    extra = [state.projects.project_dir(cfg.slug) / "models" / "workflows"] if cfg else []
    templates = list_templates(extra)
    app = state.settings()
    info = None
    now = time.time()
    if _object_info_cache["url"] == app.comfyui.url and now - _object_info_cache["t"] < 60:
        info = _object_info_cache["data"]
    else:
        try:
            base = check_engine_url(app.comfyui.url, allow_remote=state.env.allow_remote_backends, what="ComfyUI")
            ok, data = await asyncio.to_thread(_get_json, base + "/object_info", 20.0)
            info = data if ok and isinstance(data, dict) else None
        except ValidationFailed:
            info = None
        _object_info_cache.update(t=now, url=app.comfyui.url, data=info)
    out = []
    for t in templates.values():
        pub = t.to_public()
        if info:
            pub["model_options"] = {slot: t.model_options_for(info, slot) for slot in t.required_models}
            pub["problems"] = t.validate(info)
        out.append(pub)
    return {"templates": out, "comfyui_reachable": info is not None}


@router.get("/models/tts/voices")
def tts_voices(project: str | None = None, state: AppState = Depends(get_state)) -> dict[str, Any]:
    app = state.settings()
    cfg = _project_cfg(state, project)
    sm = effective_stage_models(app, cfg)
    factory = BackendFactory(app, state.env, sm)
    try:
        backend = factory.tts()
        voices = [v.to_dict() for v in backend.voices()]
        return {"backend": backend.name, "voices": voices, "default": backend.default_voice("en") if voices else ""}
    except Exception as exc:
        return {"backend": sm.tts.backend, "voices": [], "error": str(exc)}


@router.get("/models/recommendations")
def recommendations(state: AppState = Depends(get_state)) -> dict[str, Any]:
    hw = hardware_budget(state.settings().vram_reserve_gb)
    installed_names = {Path(m["path"]).name for m in state.scanner.list()} | {m["name"] for m in state.scanner.list()}
    out = []
    for e in load_catalog():
        src = e["source"]
        fname = Path(src.get("file") or src.get("url", "") or "").name
        installed = (fname and fname in installed_names) or (src.get("model") in installed_names)
        fits = "ok" if (e.get("vram_gb") or 0) <= hw["vram_budget_gb"] else (
            "offload" if (e.get("ram_gb") or 0) <= hw["ram_total_gb"] - 2 else "too_large")
        out.append({**e, "installed": bool(installed), "fit": fits})
    return {"hardware": hw, "entries": out}


@router.get("/models/{model_id}")
def get_model(model_id: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        return state.scanner.get(model_id)
    except NotFound:
        raise


def _jsonable(o: Any) -> Any:
    return json.loads(json.dumps(o, default=str))
