"""Per-stage model assignment ("workflow models") and saved workflow presets.

A *model map* binds one registered model (an id from the model registry, or ``ollama:<tag>`` for a model
the local Ollama daemon reports) to each of the five AI stages::

    script_model     -> LLM            (Ollama tag, or a GGUF served by an OpenAI-compatible server)
    voice_model      -> TTS            (Kokoro ONNX, Piper voice)
    keyframes_model  -> image model    (FLUX / SDXL / SD 1.5 through ComfyUI)
    motion_model     -> video model    (Wan 2.2 TI2V 5B through ComfyUI) or "none" (Ken Burns)
    caption_model    -> ASR model      (faster-whisper / CTranslate2) or "none" (script timing)

The map is resolved onto the stage parameters (steps, CFG, ...) when a job starts:
global map < project map < the map attached to the individual run.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..backends.registry import effective_stage_models
from ..db import Database
from ..errors import ModelNotConfigured, NotFound, ValidationFailed
from ..schemas.project import ProjectConfig
from ..schemas.settings import STAGE_MAP_KEYS, AppSettings, StageModels, deep_merge, strip_legacy_stage_models
from .scanner import ModelScanner

NONE = "none"
OLLAMA_PREFIX = "ollama:"
OPENAI_PREFIX = "openai:"  # a model id reported by an OpenAI-compatible server (LM Studio, llama.cpp)
PRESETS_KEY = "workflow_presets"


@dataclass(frozen=True)
class StageSpec:
    key: str
    stage: str          # pipeline stage id
    cfg: str            # StageModels field
    kinds: tuple[str, ...]
    label: str
    optional: bool = False   # may be set to "none"


STAGES: dict[str, StageSpec] = {
    "script_model": StageSpec("script_model", "script", "llm", ("llm",), "Script writer (LLM)"),
    "voice_model": StageSpec("voice_model", "voiceover", "tts", ("tts",), "Voice (TTS)"),
    "keyframes_model": StageSpec("keyframes_model", "keyframes", "image", ("image",), "Keyframes (image diffusion)"),
    "motion_model": StageSpec("motion_model", "motion", "video", ("video",), "AI motion (image-to-video)", True),
    "caption_model": StageSpec("caption_model", "captions", "align", ("stt",), "Caption alignment (ASR)", True),
}
assert tuple(STAGES) == STAGE_MAP_KEYS


@dataclass
class Compat:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings}


def ollama_record(tag: str, size_bytes: int = 0, params: str = "", quant: str = "") -> dict[str, Any]:
    return {"id": f"{OLLAMA_PREFIX}{tag}", "name": tag, "path": "", "kind": "llm", "family": "", "format": "ollama",
            "quant": quant, "size_bytes": size_bytes, "weights_gb": round(size_bytes / 1024**3, 2),
            "params_label": params, "stages": ["script"], "usable_with": ["ollama"], "warnings": [], "missing": [],
            "compat": {"status": "ok", "label": "Served by Ollama", "notes": []}, "details": {}, "live": True}


def openai_record(model_id: str) -> dict[str, Any]:
    return {"id": f"{OPENAI_PREFIX}{model_id}", "name": model_id, "path": "", "kind": "llm", "family": "",
            "format": "openai_compat", "quant": "", "size_bytes": 0, "weights_gb": None, "stages": ["script"],
            "usable_with": ["openai_compat"], "warnings": [], "missing": [],
            "compat": {"status": "ok", "label": "Served by LM Studio / llama.cpp server", "notes": []},
            "details": {}, "live": True}


# ------------------------------------------------------------------ compatibility
def check_assignment(key: str, rec: dict[str, Any]) -> Compat:
    """Is this registry record the right kind/architecture/format for the stage?"""
    spec = STAGES[key]
    c = Compat()
    name = rec.get("name", "?")
    kind, fam, fmt = rec.get("kind"), rec.get("family", ""), rec.get("format")
    if kind not in spec.kinds:
        c.errors.append(f"'{name}' is a {kind or 'unknown'} model; {spec.label} needs a "
                        f"{' / '.join(spec.kinds)} model.")
        return c
    if rec.get("incomplete"):
        c.errors.append(f"'{name}' looks like an incomplete download; re-download it.")
    path = rec.get("path")
    if path and not rec.get("live") and not Path(path).exists():
        c.errors.append(f"'{name}' no longer exists at {path}; rescan your model folders.")
    comfy = rec.get("comfy")
    role = (rec.get("details") or {}).get("role")
    if key == "script_model":
        if fmt == "gguf":
            c.warnings.append(f"'{name}' is a GGUF file: when the script is written, ReelForge uses it through LM Studio "
                              "if LM Studio serves this file, otherwise it imports it into Ollama once (Ollama keeps "
                              "its own copy). One of the two must be running.")
        elif fmt not in ("ollama", "openai_compat"):
            c.errors.append(f"'{name}' is a {fmt} checkpoint. ReelForge runs script models through Ollama or an "
                            "OpenAI-compatible server (llama.cpp / LM Studio); import it there first.")
    elif key == "voice_model":
        if fam not in ("kokoro", "piper"):
            c.errors.append(f"'{name}' ({fam or 'unknown family'}) is not a Kokoro ONNX or Piper voice model.")
        elif fam == "kokoro" and not (rec.get("details") or {}).get("voices_file"):
            c.warnings.append("No voices-v1.0.bin was found next to this Kokoro model; set the voices file in "
                              "Advanced stage settings.")
    elif key == "keyframes_model":
        if not comfy:
            c.errors.append(f"'{name}' is not inside a ComfyUI models/ sub-folder, so ComfyUI cannot load it.")
        elif fam == "flux":
            if fmt != "gguf":
                c.errors.append("The built-in FLUX workflow loads GGUF files (UnetLoaderGGUF); this is "
                                f"{fmt}. Use a FLUX GGUF, or add a custom workflow.")
        elif fam in ("sdxl", "sd15", "sd", "sd2"):
            if role != "checkpoint":
                c.errors.append(f"'{name}' is a {fam.upper()} component, not a full checkpoint.")
        else:
            c.errors.append(f"No built-in ComfyUI workflow for the '{fam or 'unknown'}' architecture "
                            "(supported: FLUX GGUF, SDXL, SD 1.5).")
    elif key == "motion_model":
        if not comfy:
            c.errors.append(f"'{name}' is not inside a ComfyUI models/ sub-folder, so ComfyUI cannot load it.")
        elif fam != "wan22_5b":
            c.errors.append(f"No built-in image-to-video workflow for '{fam or 'unknown'}' "
                            "(supported: Wan 2.2 TI2V 5B).")
    elif key == "caption_model":
        if fam != "faster_whisper":
            c.errors.append(f"'{name}' is not a faster-whisper (CTranslate2) model folder.")
    status = (rec.get("compat") or {}).get("status")
    if status == "too_large":
        c.warnings.append(f"'{name}' is larger than the memory available for offloading; it will likely fail.")
    elif status == "offload":
        c.warnings.append(f"'{name}' does not fit in free VRAM and will partly run from system RAM (slower).")
    for w in rec.get("warnings", []):
        c.warnings.append(w)
    for m in rec.get("missing", []):
        c.warnings.append(f"Missing: {m}")
    return c


# ------------------------------------------------------------------ applying to stage settings
def _first(records: list[dict[str, Any]], kind: str, family: str) -> str | None:
    for r in records:
        if r.get("kind") == kind and r.get("family") == family and (r.get("comfy") or {}).get("name"):
            return r["comfy"]["name"]
    return None


def _fill_companions(sm: StageModels, key: str, rec: dict[str, Any], records: list[dict[str, Any]]) -> None:
    """Pick VAE / text-encoder files from the registry for slots the user has not set explicitly."""
    fam = rec.get("family", "")
    wanted: dict[str, tuple[dict[str, str], str, str, str]] = {}
    if key == "keyframes_model" and fam == "flux":
        wanted = {"vae_name": (sm.image.models, "vae", "flux_vae", ""), "clip_name1": (sm.image.models, "text_encoder", "t5xxl", ""),
                  "clip_name2": (sm.image.models, "text_encoder", "clip_l", "")}
    elif key == "motion_model":
        wanted = {"vae_name": (sm.video.models, "vae", "wan22_vae", ""), "clip_name": (sm.video.models, "text_encoder", "umt5", "")}
    for slot, (target, kind, family, _) in wanted.items():
        if not target.get(slot):
            found = _first(records, kind, family)
            if found:
                target[slot] = found


def apply_assignment(sm: StageModels, key: str, model_id: str, rec: dict[str, Any] | None,
                     records: list[dict[str, Any]]) -> None:
    """Write one model-map entry into the stage parameters. ``rec`` is None for the "none" sentinel."""
    if model_id == NONE:
        if key == "motion_model":
            sm.video.backend = "none"
        elif key == "caption_model":
            sm.align.backend = "script"
        else:
            raise ValidationFailed(f"{STAGES[key].label} cannot be disabled.")
        return
    assert rec is not None
    fam, fmt = rec.get("family", ""), rec.get("format")
    comfy_name = (rec.get("comfy") or {}).get("name")
    if key == "script_model":
        if fmt == "ollama":
            sm.llm.backend, sm.llm.model = "ollama", rec["name"]
        elif fmt == "gguf":  # placeholder; resolve_stage_models swaps in the LM Studio id / Ollama tag
            sm.llm.backend, sm.llm.model = "openai_compat", rec["name"]
        else:  # openai_compat: always an explicit server model id, never "whatever is first"
            sm.llm.backend, sm.llm.model = "openai_compat", rec["name"]
    elif key == "voice_model":
        sm.tts.backend = "kokoro_onnx" if fam == "kokoro" else "piper"
        sm.tts.model_path = rec["path"]
        if fam == "kokoro":
            sm.tts.voices_path = (rec.get("details") or {}).get("voices_file") or sm.tts.voices_path
    elif key == "keyframes_model":
        sm.image.backend = "comfyui"
        for slot in ("unet_name", "ckpt_name"):
            sm.image.models.pop(slot, None)
        if fam == "flux":
            sm.image.template = "flux_schnell_gguf_t2i"
            sm.image.models["unet_name"] = comfy_name or ""
        else:
            sm.image.template = "sd15_t2i" if fam in ("sd15", "sd", "sd2") else "sdxl_t2i"
            sm.image.models["ckpt_name"] = comfy_name or ""
    elif key == "motion_model":
        sm.video.backend = "comfyui"
        sm.video.template = "wan22_ti2v_5b_gguf_i2v" if fmt == "gguf" else "wan22_ti2v_5b_i2v"
        sm.video.models["unet_name"] = comfy_name or ""
    elif key == "caption_model":
        sm.align.backend, sm.align.model_path = "faster_whisper", rec["path"]
    _fill_companions(sm, key, rec, records)


# ------------------------------------------------------------------ resolving
@dataclass
class Resolved:
    sm: StageModels
    bindings: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def merged_map(app: AppSettings, project: ProjectConfig | None = None,
               plan_map: dict[str, Any] | None = None) -> dict[str, str]:
    out: dict[str, str] = dict(app.model_map.assigned())
    for src in ((project.model_map if project else None) or {}, plan_map or {}):
        for k, v in src.items():
            if k in STAGES and isinstance(v, str) and v:
                out[k] = v
    return out


def make_lookup(scanner: ModelScanner, live_ollama: list[dict[str, Any]] | None = None):
    live = {r["id"]: r for r in (live_ollama or [])}

    def lookup(model_id: str) -> dict[str, Any] | None:
        if model_id.startswith(OLLAMA_PREFIX):
            return live.get(model_id) or ollama_record(model_id[len(OLLAMA_PREFIX):])
        if model_id.startswith(OPENAI_PREFIX):
            return live.get(model_id) or openai_record(model_id[len(OPENAI_PREFIX):])
        try:
            return scanner.get(model_id)
        except NotFound:
            return None
    return lookup


def _auto_script_model(res: Resolved, app: AppSettings, env: Any) -> None:
    """No script model is assigned and none is set in the stage settings: use what the local servers offer.

    LM Studio and Ollama are treated alike. Preference: a model that is already loaded, then the largest one rated
    safe for this PC (never a model that would not fit). Nothing is saved - this only decides for this run, and it
    is announced in the log so the choice is never silent."""
    from .llm_discovery import discover, lightweight_choice

    llm = res.sm.llm
    if llm.model:
        return
    found = discover(app, env)
    usable = [m for m in found["models"] if m["risk"] in ("safe", "unknown")]
    pick = lightweight_choice(usable) if usable else None
    if pick is None:
        return
    llm.backend, llm.model = ("ollama" if pick["provider"] == "ollama" else "openai_compat"), pick["model"]
    res.bindings.append({"key": "script_model", "stage": "script", "model_id": pick["id"], "name": pick["model"],
                         "backend": llm.backend, "auto": True})
    res.warnings.append(f"Script writer: no model was chosen, so {pick['model']} ({pick['provider_label']}, "
                        f"{pick['label']}) is used for this run. Pick one in Models → Workflow models to keep your own choice.")


def _bind_gguf_script(res: Resolved, rec: dict[str, Any], app: AppSettings, env: Any, import_gguf: bool,
                      on_progress: Any) -> None:
    """A GGUF file is the script model: find who serves it (LM Studio, Ollama) or import it into Ollama."""
    from .gguf_llm import resolve_gguf

    try:
        backend, model, note, pending = resolve_gguf(rec, app, env, allow_import=import_gguf, on_progress=on_progress)
    except ModelNotConfigured as exc:
        if import_gguf:  # the script is being written now: this is fatal
            raise
        res.warnings.append(f"Script writer: {exc.message} " + " ".join(exc.advice[:2]))
        return
    res.sm.llm.backend, res.sm.llm.model = backend, model
    res.warnings.append(f"Script writer: {note}")
    if res.bindings and res.bindings[-1]["key"] == "script_model":
        res.bindings[-1].update(backend=backend, served_as=model, import_pending=pending)


def resolve_stage_models(app: AppSettings, project: ProjectConfig | None, db: Database,
                         plan_map: dict[str, Any] | None = None, *, env: Any = None, auto_llm: bool = False,
                         import_gguf: bool = False, on_progress: Any = None) -> Resolved:
    """Stage parameters + the model map applied on top. Raises ModelNotConfigured with advice when a bound
    model is gone or does not fit its stage. With ``auto_llm`` (job runs and preflight) an unassigned script model
    is filled in from whatever LM Studio / Ollama offers."""
    sm = effective_stage_models(app, project)
    mapping = merged_map(app, project, plan_map)
    res = Resolved(sm=sm)
    if not mapping:
        if auto_llm and env is not None:
            _auto_script_model(res, app, env)
        return res
    scanner = ModelScanner(db)
    records = scanner.list()
    lookup = make_lookup(scanner)
    for key, mid in mapping.items():
        spec = STAGES[key]
        if mid == NONE:
            if not spec.optional:
                raise ModelNotConfigured(f"{spec.label} cannot be set to 'none'.")
            apply_assignment(sm, key, NONE, None, records)
            res.bindings.append({"key": key, "stage": spec.stage, "model_id": NONE, "name": "none",
                                 "backend": sm.video.backend if key == "motion_model" else sm.align.backend})
            continue
        rec = lookup(mid)
        if rec is None:
            raise ModelNotConfigured(
                f"The model assigned to {spec.label} ({mid}) is not in the model registry any more.",
                code="model_missing",
                advice=["Open Models, rescan your folders (or re-download it), then choose the model again."])
        compat = check_assignment(key, rec)
        if not compat.ok:
            raise ModelNotConfigured(f"{spec.label}: {compat.errors[0]}", code="model_incompatible",
                                     advice=compat.errors[1:] + ["Pick a different model in Models → Workflow models."])
        apply_assignment(sm, key, mid, rec, records)
        res.warnings += [f"{spec.label}: {w}" for w in compat.warnings]
        res.bindings.append({
            "key": key, "stage": spec.stage, "model_id": mid, "name": rec.get("name"), "family": rec.get("family"),
            "format": rec.get("format"), "quant": rec.get("quant"), "path": rec.get("path"),
            "backend": getattr(getattr(sm, spec.cfg), "backend", None)})
        if key == "script_model" and rec.get("format") == "gguf" and env is not None and auto_llm:
            _bind_gguf_script(res, rec, app, env, import_gguf, on_progress)
    if auto_llm and env is not None and "script_model" not in mapping:
        _auto_script_model(res, app, env)
    return res


# ------------------------------------------------------------------ presets
def list_presets(db: Database) -> dict[str, dict[str, Any]]:
    return db.get_setting(PRESETS_KEY, {}) or {}


def save_preset(db: Database, name: str, model_map: dict[str, str], stage_models: dict[str, Any] | None = None,
                description: str = "") -> dict[str, Any]:
    name = (name or "").strip()
    if not name or len(name) > 60:
        raise ValidationFailed("Give the workflow preset a name of 1-60 characters.")
    clean = {k: v for k, v in model_map.items() if k in STAGES and v}
    presets = list_presets(db)
    presets[name] = {"model_map": clean, "stage_models": strip_legacy_stage_models(stage_models or {}),
                     "description": description[:300], "saved_at": time.time()}
    db.set_setting(PRESETS_KEY, presets)
    return presets[name]


def delete_preset(db: Database, name: str) -> None:
    presets = list_presets(db)
    if name not in presets:
        raise NotFound("Workflow preset not found.")
    presets.pop(name)
    db.set_setting(PRESETS_KEY, presets)


def get_preset(db: Database, name: str) -> dict[str, Any]:
    p = list_presets(db).get(name)
    if p is None:
        raise NotFound("Workflow preset not found.")
    return p


def preset_stage_patch(preset: dict[str, Any], current: StageModels) -> StageModels:
    """Stage parameters of a preset laid over the current ones (model identity comes from the map)."""
    return StageModels.model_validate(deep_merge(current.model_dump(), preset.get("stage_models") or {}))
