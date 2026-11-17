"""Per-stage model assignment and workflow presets (Models → Workflow models)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel

from ...errors import ReelForgeError, ValidationFailed
from ...models.llm_discovery import discover
from ...models.workflow import (
    NONE,
    STAGES,
    check_assignment,
    delete_preset,
    get_preset,
    list_presets,
    make_lookup,
    merged_map,
    ollama_record,
    openai_record,
    resolve_stage_models,
    save_preset,
)
from ...schemas.settings import STAGE_MAP_KEYS, StageModelMap, StageModels, deep_merge
from ...settings_store import save_app_settings
from ..state import AppState, get_state

router = APIRouter(tags=["workflow"])


def _project_cfg(state: AppState, project: str | None):
    if project:
        return state.projects.get_config(project)
    active = state.settings().active_project
    if active and state.projects.exists(active):
        return state.projects.get_config(active)
    return None


def _live_records(state: AppState) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Text models the local servers (LM Studio, Ollama) list right now, as registry-style records."""
    disc = discover(state.settings(), state.env)
    out = []
    for m in disc["models"]:
        rec = (openai_record if m["provider"] == "lmstudio" else ollama_record)(m["model"])
        status = {"safe": "ok", "tight": "offload", "high": "too_large"}.get(m["risk"], "unknown")
        rec.update(vram_gb=m["vram_gb"], loaded=m["loaded"], risk=m["risk"], risk_label=m["label"],
                   provider_label=m["provider_label"], params_b=m["params_b"], quant=m["quant"],
                   weights_gb=None, compat={"status": status, "label": m["label"], "notes": []})
        out.append(rec)
    return disc, out


_RISK_FROM_FIT = {"ok": "safe", "offload": "tight", "too_large": "high"}


def _option(key: str, rec: dict[str, Any], comfy_dir: str | None = None) -> dict[str, Any]:
    c = check_assignment(key, rec)
    comp = rec.get("compat") or {}
    live = bool(rec.get("live"))
    needs_link = key in ("keyframes_model", "motion_model") and not rec.get("comfy") and rec.get("kind") in ("image", "video") \
        and rec.get("format") in ("gguf", "safetensors")
    if needs_link and comfy_dir and c.errors and "ComfyUI models/ sub-folder" in c.errors[0]:
        # selectable: it is linked into ComfyUI (with its VAE / text encoders) automatically when saved
        c.errors.pop(0)
        c.warnings.insert(0, f"Stored outside ComfyUI: when you save, it is linked into {comfy_dir} automatically "
                             "(with the VAE / text encoders it needs). Nothing is copied or moved.")
    return {"fixable": "link_comfyui" if needs_link else None,
            "provider": rec.get("provider_label") or ("ComfyUI" if rec.get("comfy") else "Local files"),
            "loaded": rec.get("loaded"), "risk": rec.get("risk") or _RISK_FROM_FIT.get(comp.get("status", ""), "unknown"),
            "risk_label": rec.get("risk_label") or comp.get("label"), "live_server": live,"id": rec["id"], "name": rec.get("name"), "family": rec.get("family"), "format": rec.get("format"),
            "quant": rec.get("quant"), "params": rec.get("params") or rec.get("params_label"),
            "size_gb": rec.get("weights_gb"), "vram_gb": rec.get("vram_gb"), "fit": comp.get("status", "unknown"),
            "fit_label": comp.get("label"), "path": rec.get("path"), "live": bool(rec.get("live")),
            "compatible": c.ok, "errors": c.errors, "warnings": c.warnings}


def _comfy_dir(state: AppState) -> str | None:
    from ...models.autodiscover import comfyui_models_dir

    d = state.scanner.comfy_models_dir() or comfyui_models_dir(state.settings())
    return str(d) if d else None


def _auto_link(state: AppState, mapping: dict[str, str | None]) -> tuple[dict[str, str | None], list[str]]:
    """Keyframes / motion models stored outside ComfyUI are linked into it (with companions) before saving."""
    from pathlib import Path

    notes: list[str] = []
    out = dict(mapping)
    for key in ("keyframes_model", "motion_model"):
        mid = out.get(key)
        if not mid or mid == NONE or mid.startswith(("openai:", "ollama:")):
            continue
        try:
            rec = state.scanner.get(mid)
        except Exception:
            continue
        if rec.get("comfy") or rec.get("kind") not in ("image", "video") or rec.get("format") not in ("gguf", "safetensors"):
            continue
        root = _comfy_dir(state)
        if root is None:
            raise ValidationFailed(
                f"'{rec.get('name')}' is stored outside ComfyUI, and ComfyUI's models folder was not found.",
                advice=["Install ComfyUI (Getting Started, step 9) or add its models folder in 'Where are your models?'.",
                        "Then save again: the model is linked into ComfyUI automatically."])
        res = state.scanner.link_with_companions(mid, Path(root))
        out[key] = res["model_id"]
        notes.append(f"Linked into ComfyUI: {', '.join(Path(x).name for x in res['linked'])}")
    return out, notes


def build_workflow(state: AppState, project: str | None) -> dict[str, Any]:
    app = state.settings()
    comfy_dir = _comfy_dir(state)
    cfg = _project_cfg(state, project)
    records = state.scanner.list()
    disc, live = _live_records(state)
    reachable = disc["providers"]["ollama"]["reachable"]
    openai_ok = disc["providers"]["lmstudio"]["reachable"]
    known = {r["id"] for r in records}
    have_tags = {r["name"] for r in records if r.get("format") == "ollama"}
    records = [r for r in records if r.get("format") != "ollama" or r["name"] not in {x["name"] for x in live}] \
        + [r for r in live if r["id"] not in known and r["name"] not in have_tags]
    effective = merged_map(app, cfg)
    stages = []
    for key, spec in STAGES.items():
        kinds = set(spec.kinds)
        options = [_option(key, r, comfy_dir) for r in records if r.get("kind") in kinds]
        options.sort(key=lambda o: (not o["compatible"], str(o["name"]).lower()))
        sel = effective.get(key)
        source = ("project" if cfg and cfg.model_map.get(key) else "global") if sel else None
        sel_opt = next((o for o in options if o["id"] == sel), None)
        problem = None
        if sel and sel != NONE and sel_opt is None:
            problem = "The selected model is no longer in the registry. Rescan your folders or choose another model."
        elif sel_opt and not sel_opt["compatible"]:
            problem = sel_opt["errors"][0]
        stages.append({"key": key, "stage": spec.stage, "label": spec.label, "optional": spec.optional,
                       "selected": sel, "source": source, "problem": problem, "options": options})
    resolved: dict[str, Any]
    try:
        r = resolve_stage_models(app, cfg, state.db)
        resolved = {"ok": True, "bindings": r.bindings, "warnings": r.warnings}
    except ReelForgeError as exc:
        resolved = {"ok": False, "error": exc.message, "advice": exc.advice}
    return {"project": cfg.slug if cfg else None, "global_map": app.model_map.model_dump(),
            "project_map": cfg.model_map if cfg else {}, "effective_map": effective, "stages": stages,
            "resolved": resolved, "ollama_reachable": reachable, "openai_reachable": openai_ok,
            "hardware": disc["hardware"], "providers": disc["providers"],
            "folders": [{"id": f["id"], "path": f["path"], "label": f["label"], "model_count": f["model_count"],
                         "exists": f["exists"]} for f in state.scanner.folders()],
            "comfyui_models_dir": comfy_dir, "presets": list_presets(state.db)}


@router.get("/models/workflow")
def get_workflow(project: str | None = None, state: AppState = Depends(get_state)) -> dict[str, Any]:
    return build_workflow(state, project)


class MapBody(BaseModel):
    model_map: dict[str, str | None]
    scope: Literal["global", "project"] = "global"
    project: str | None = None
    replace: bool = False
    dry_run: bool = False


def _validate_map(state: AppState, mapping: dict[str, str | None]) -> dict[str, dict[str, Any]]:
    bad = [k for k in mapping if k not in STAGE_MAP_KEYS]
    if bad:
        raise ValidationFailed(f"Unknown stage key(s): {', '.join(bad)}. Use {', '.join(STAGE_MAP_KEYS)}.")
    lookup = make_lookup(state.scanner, _live_records(state)[1])
    report: dict[str, dict[str, Any]] = {}
    for key, mid in mapping.items():
        if not mid:
            continue
        spec = STAGES[key]
        if mid == NONE:
            report[key] = {"ok": spec.optional, "errors": [] if spec.optional else [f"{spec.label} cannot be disabled."],
                           "warnings": []}
            continue
        rec = lookup(mid)
        if rec is None:
            report[key] = {"ok": False, "errors": [f"Model '{mid}' is not in the registry (rescan your folders)."],
                           "warnings": []}
            continue
        report[key] = check_assignment(key, rec).to_dict()
    return report


@router.put("/models/workflow")
def put_workflow(body: MapBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    link_notes: list[str] = []
    if not body.dry_run:
        body.model_map, link_notes = _auto_link(state, body.model_map)
    report = _validate_map(state, body.model_map)
    failed = {k: v for k, v in report.items() if not v["ok"]}
    if failed:
        first = next(iter(failed.items()))
        raise ValidationFailed(first[1]["errors"][0], details={"report": report})
    if body.dry_run:
        return {"validation": report}
    if body.scope == "project":
        cfg = _project_cfg(state, body.project)
        if cfg is None:
            raise ValidationFailed("Select a project to save a project-level model map.")
        cur = {} if body.replace else dict(cfg.model_map)
        for k, v in body.model_map.items():
            if v:
                cur[k] = v
            else:
                cur.pop(k, None)
        cfg.model_map = cur
        state.projects.save_config(cfg.slug, cfg)
    else:
        app = state.settings()
        cur = {} if body.replace else app.model_map.model_dump()
        for k, v in body.model_map.items():
            cur[k] = v or None
        app.model_map = StageModelMap.model_validate(cur)
        save_app_settings(state.db, app)
    out = build_workflow(state, body.project)
    out["validation"] = report
    out["linked"] = link_notes
    return out


class PresetBody(BaseModel):
    name: str
    description: str = ""
    project: str | None = None
    include_stage_params: bool = True


@router.post("/models/workflow/presets")
def create_preset(body: PresetBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Save the effective model map (and, optionally, the stage parameters) under a name."""
    app = state.settings()
    cfg = _project_cfg(state, body.project)
    mapping = merged_map(app, cfg)
    if not mapping:
        raise ValidationFailed("Assign at least one stage model before saving a preset.")
    params: dict[str, Any] = {}
    if body.include_stage_params:
        from ...backends.registry import effective_stage_models

        params = effective_stage_models(app, cfg).model_dump(mode="json")
    save_preset(state.db, body.name, mapping, params, body.description)
    return {"presets": list_presets(state.db)}


class ApplyBody(BaseModel):
    scope: Literal["global", "project"] = "global"
    project: str | None = None
    apply_stage_params: bool = True


@router.post("/models/workflow/presets/{name}/apply")
def apply_preset(name: str, body: ApplyBody = Body(default=ApplyBody()),
                 state: AppState = Depends(get_state)) -> dict[str, Any]:
    preset = get_preset(state.db, name)
    mapping = {k: v for k, v in preset["model_map"].items() if v}
    report = _validate_map(state, mapping)
    problems = {k: v["errors"] for k, v in report.items() if not v["ok"]}
    if problems:
        raise ValidationFailed(
            "This preset refers to models that are missing or no longer fit: "
            + "; ".join(f"{STAGES[k].label}: {e[0]}" for k, e in problems.items()),
            details={"report": report})
    stage_params = preset.get("stage_models") or {}
    if body.scope == "project":
        cfg = _project_cfg(state, body.project)
        if cfg is None:
            raise ValidationFailed("Select a project to apply a preset to it.")
        cfg.model_map = mapping
        if body.apply_stage_params and stage_params:
            cfg.stage_models = stage_params
        state.projects.save_config(cfg.slug, cfg)
    else:
        app = state.settings()
        app.model_map = StageModelMap.model_validate(mapping)
        if body.apply_stage_params and stage_params:
            app.stage_models = StageModels.model_validate(deep_merge(app.stage_models.model_dump(), stage_params))
        save_app_settings(state.db, app)
    return build_workflow(state, body.project)


@router.delete("/models/workflow/presets/{name}")
def remove_preset(name: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    delete_preset(state.db, name)
    return {"presets": list_presets(state.db)}
