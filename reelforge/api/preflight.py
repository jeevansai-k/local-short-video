"""Preflight report: what a run will load, whether it fits in memory, how long
it may take - shown to the user before heavy jobs start."""

from __future__ import annotations

from typing import Any

import psutil

from ..backends.registry import BackendFactory, effective_stage_models
from ..errors import ReelForgeError
from ..media.ffmpeg import locate
from ..models.workflow import resolve_stage_models
from ..pipeline.stage_visuals import motion_plan
from ..pipeline.stages import STAGE_MAP, stage_range
from ..runtime.encode_plan import plan_for_settings
from ..runtime.estimates import Estimator
from ..runtime.manager import ModelRuntimeManager
from ..runtime.profiles import get_profile
from ..runtime.resources import disk_free_gb, gpu_info
from .state import AppState


class _Ctx:
    """Light stand-in for RunContext so motion_plan() can be evaluated."""

    def __init__(self, state: AppState, project: str, story: str, app, sm, brief, factory) -> None:
        self.app, self.sm, self.brief, self.factory = app, sm, brief, factory
        self.story_id = story
        self.project = project
        self.profile = get_profile(brief.quality_profile)
        self._store = state.projects.stories(project)
        self._projects = state.projects

    def script(self):
        s = self._store.read_script(self.story_id)
        if s is None:
            raise ReelForgeError("No script yet.")
        return s

    def item(self, stage: str, scene_id: str):
        st = self._store.read_state(self.story_id).stages.get(stage)
        return st.items.get(scene_id) if st else None

    def prompt_file(self, name: str) -> str:
        return self._projects.read_prompt(self.project, name)


def build_preflight(state: AppState, project: str, story: str, from_stage: str | None = None,
                    until_stage: str | None = None, regenerate_script: bool = False,
                    model_map: dict[str, str] | None = None) -> dict[str, Any]:
    app = state.settings()
    env = state.env
    cfg = state.projects.get_config(project)
    store = state.projects.stories(project)
    brief = store.read_brief(story)
    script = store.read_script(story)
    order = stage_range(from_stage, until_stage)
    blocking: list[str] = []
    warnings: list[str] = []
    bindings: list[dict[str, Any]] = []
    try:
        resolved = resolve_stage_models(app, cfg, state.db, model_map, env=env, auto_llm=True)
        sm, bindings = resolved.sm, resolved.bindings
        warnings += resolved.warnings
    except ReelForgeError as exc:
        sm = effective_stage_models(app, cfg)
        blocking.append(exc.message)
        warnings += exc.advice
    try:
        ff = locate(env.ffmpeg_path, env.ffprobe_path)
    except ReelForgeError as exc:
        ff = None
        blocking.append(exc.message)
        warnings += exc.advice
    factory = BackendFactory(app, env, sm, ffmpeg=ff, project_dir=store.paths(story).project_dir,
                             story_type=brief.story_type)
    runtime = ModelRuntimeManager(app, env)
    profile = get_profile(brief.quality_profile)
    est = Estimator(state.db)
    scenes = len(script.scenes) if script else max(3, round(brief.target_duration_s / 5))
    ctx = _Ctx(state, project, story, app, sm, brief, factory)
    ai_items: list = []
    if script is not None:
        try:
            ai_items, _ = motion_plan(ctx)  # type: ignore[arg-type]
        except Exception:
            ai_items = []
    stages: list[dict[str, Any]] = []
    total = 0.0
    heavy_real = False
    for sid in order:
        sdef = STAGE_MAP[sid]
        seconds = est.stage_seconds(sid, scenes=scenes, duration_s=float(brief.target_duration_s),
                                    ai_clips=len(ai_items), keys={"align": "1"} if sm.align.backend != "script" else {})
        entry: dict[str, Any] = {"stage": sid, "title": sdef.title, "kind": sdef.kind, "est_seconds": round(seconds, 1),
                                 "backend": None, "model": None, "engine": "none", "fit": "ok", "warnings": [],
                                 "blocking": []}
        backend = None
        try:
            if sid == "script":
                if brief.input_mode == "full_script":
                    entry.update(note="Your script is used as written (no model is called).", est_seconds=0.2)
                elif script is not None and not regenerate_script:
                    entry.update(note="Existing script is reused.", est_seconds=0.2)
                else:
                    backend = factory.llm()
            elif sid == "voiceover":
                backend = factory.tts()
            elif sid == "keyframes":
                backend = factory.image()
            elif sid == "motion":
                if ai_items:
                    backend = factory.video()
                else:
                    entry.update(note="Ken Burns motion (no model).", est_seconds=0.2)
            elif sid == "captions":
                backend = factory.aligner()
            elif sid in ("assembly", "quality_check", "export"):
                entry["engine"] = "ffmpeg"
                if sid == "assembly" and ff is not None:
                    choice = plan_for_settings(app, env, ff)
                    entry.update(backend=choice.label, model=choice.encoder, encoder=choice.to_dict())
                    if choice.fallback:
                        entry["warnings"].append(choice.reason)
        except ReelForgeError as exc:
            entry["blocking"].append(exc.message)
            entry["warnings"] += exc.advice
        if backend is not None:
            entry.update(backend=backend.name, model=backend.model_label(), engine=backend.engine)
            try:
                backend.check()
            except ReelForgeError as exc:
                entry["blocking"].append(exc.message)
                entry["warnings"] += exc.advice
            pre = runtime.preflight(sid, backend)
            entry.update(fit=pre["fit"], need_gb=pre.get("need_gb"))
            entry["warnings"] += pre["warnings"]
            if pre["fit"] == "blocked":
                entry["blocking"].append("Not enough free memory right now (see warnings).")
            if sdef.heavy and backend.engine != "none":
                heavy_real = True
        total += entry["est_seconds"]
        stages.append(entry)
        blocking += [f"{sdef.title}: {b}" for b in entry["blocking"]]
    gpu = gpu_info()
    disk = disk_free_gb(env.projects_path)
    if disk < 2:
        blocking.append(f"Only {disk:.1f} GB free disk space on the projects drive.")
    elif disk < 10:
        warnings.append(f"Low disk space: {disk:.1f} GB free.")
    if not gpu.available and heavy_real:
        warnings.append("No NVIDIA GPU detected: image/video generation will be extremely slow.")
    return {
        "project": project, "story": story, "bindings": bindings, "profile": profile.name,
        "profile_label": profile.label, "stages": stages, "est_total_seconds": round(total, 1),
        "heavy_real": heavy_real,
        "requires_confirmation": heavy_real and app.require_heavy_confirmation,
        "blocking": blocking, "warnings": warnings,
        "system": {"gpu": gpu.to_dict(), "ram_available_gb": round(psutil.virtual_memory().available / 1024**3, 1),
                   "disk_free_gb": disk},
        "ai_motion_scenes": [it.scene.id for it in ai_items],
    }
