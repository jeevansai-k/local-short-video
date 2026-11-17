"""Pipeline runner: executes a job's stage range with resumability, events,
progress, pause/cancel and actionable error reporting."""

from __future__ import annotations

import logging
import time
import traceback
from collections.abc import Callable
from typing import Any

from ..backends.registry import BackendFactory, engines_in_use
from ..config import Settings
from ..db import Database
from ..errors import (
    AwaitingApproval,
    JobCancelled,
    JobPaused,
    ReelForgeError,
    ResourceBlocked,
    error_payload,
)
from ..jobs.events import JobEvents
from ..jobs.queue import JobQueue
from ..models.workflow import resolve_stage_models
from ..projects.manager import ProjectManager
from ..runtime.estimates import Estimator
from ..runtime.manager import ModelRuntimeManager
from ..runtime.profiles import get_profile
from ..schemas.settings import AppSettings
from ..schemas.state import StoryState
from ..settings_store import load_app_settings
from ..util.timefmt import now_iso
from .common import StageResult
from .context import Control, RunContext
from .gates import GATE_FOR_STAGE, run_gate
from .stage_assembly import run_assembly
from .stage_captions import run_captions
from .stage_export import run_export
from .stage_qc import run_quality_check
from .stage_script import run_brief, run_script
from .stage_visuals import motion_plan, run_keyframes, run_motion
from .stage_voice import run_timing, run_voiceover
from .stages import STAGE_MAP, stage_range

log = logging.getLogger(__name__)

STAGE_FUNCS: dict[str, Callable[[RunContext], StageResult]] = {
    "brief": run_brief, "script": run_script, "voiceover": run_voiceover, "timing": run_timing,
    "keyframes": run_keyframes, "motion": run_motion, "captions": run_captions, "assembly": run_assembly,
    "quality_check": run_quality_check, "export": run_export,
}


class PipelineRunner:
    def __init__(self, env: Settings, db: Database, queue: JobQueue, projects: ProjectManager, *,
                 settings_loader: Callable[[], AppSettings] | None = None,
                 on_model_event: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self.env = env
        self.db = db
        self.queue = queue
        self.projects = projects
        self.settings_loader = settings_loader or (lambda: load_app_settings(db))
        self.on_model_event = on_model_event

    # -------------------------------------------------------------- context
    def build_context(self, job: dict[str, Any]) -> RunContext:
        project, story = job["project"], job["story"]
        app = self.settings_loader()
        cfg = self.projects.get_config(project)
        store = self.projects.stories(project)
        paths = store.paths(story)
        paths.ensure()
        brief = store.read_brief(story)
        resolved = resolve_stage_models(app, cfg, self.db, (job.get("plan") or {}).get("model_map"),
                                        env=self.env, auto_llm=True)
        sm = resolved.sm
        events = JobEvents(self.db, job["id"], paths.logs)

        def emit(etype: str, message: str, data: dict[str, Any]) -> None:
            level = data.get("level", "info") if etype == "log" else "info"
            events.emit(etype, message, level=level, stage=ctx.current_stage or None,
                        data={k: v for k, v in data.items() if k != "level"})
            if self.on_model_event and etype.startswith("model."):
                self.on_model_event(etype, data)

        runtime = ModelRuntimeManager(app, self.env, engines_in_use=engines_in_use(app, sm), emit=emit)
        factory = BackendFactory(app, self.env, sm, ffmpeg=None, project_dir=paths.project_dir,
                                 story_type=brief.story_type,
                                 encoder_planner=lambda codec: ctx.encoder_choice(codec))
        ctx = RunContext(
            env=self.env, app=app, sm=sm, projects=self.projects, store=store, paths=paths, project=project,
            story_id=story, project_cfg=cfg, brief=brief, profile=get_profile(brief.quality_profile),
            events=events, control=Control(self.queue, job["id"]), runtime=runtime, factory=factory,
            estimator=Estimator(self.db), plan=job.get("plan") or {}, bindings=resolved.bindings,
        )
        for w in resolved.warnings:
            events.emit("log", w, level="warning")
        try:
            factory.ffmpeg = ctx.ffmpeg()
        except ReelForgeError:
            factory.ffmpeg = None  # reported by the first stage that needs FFmpeg
        return ctx

    def _weights(self, ctx: RunContext, order: list[str]) -> dict[str, float]:
        script = ctx.store.read_script(ctx.story_id)
        scenes = len(script.scenes) if script else max(3, round(ctx.brief.target_duration_s / 5))
        try:
            ai = len(motion_plan(ctx)[0]) if script else 0
        except Exception:
            ai = 0
        w: dict[str, float] = {}
        for sid in order:
            if STAGE_MAP[sid].kind == "gate":
                w[sid] = 0.2
            elif sid == "script" and (ctx.brief.input_mode == "full_script"
                                      or (script is not None and not ctx.plan.get("regenerate_script"))):
                w[sid] = 0.2
            else:
                w[sid] = max(0.2, ctx.estimator.stage_seconds(
                    sid, scenes=scenes, duration_s=float(ctx.brief.target_duration_s), ai_clips=ai))
        return w

    # ------------------------------------------------------------------ run
    def run(self, job: dict[str, Any]) -> str:
        job_id = job["id"]
        plan = job.get("plan") or {}
        try:
            ctx = self.build_context(job)
        except ReelForgeError as exc:
            self.queue.set_status(job_id, "failed", message=exc.message, error=exc.to_dict())
            return "failed"
        order = stage_range(plan.get("from_stage"), plan.get("until_stage"))
        ctx.order = order
        ctx.weights = self._weights(ctx, order)
        ctx.events.emit("job.started", f"Running {order[0]} → {order[-1]}",
                        data={"order": order, "weights": ctx.weights, "profile": ctx.profile.name,
                              "attempt": job.get("attempt", 0)})
        ctx.events.emit("models.plan", "Models for this run: " + (", ".join(
            f"{b['stage']}={b['name']}" for b in ctx.bindings) or "stage settings (no per-stage model map)"),
                        data={"bindings": ctx.bindings})

        def mark_job(st: StoryState) -> None:
            st.last_job_id = job_id
        ctx.update_state(mark_job)

        current = order[0]
        try:
            for sid in order:
                current = sid
                ctx.checkpoint()
                self._run_stage(ctx, sid)
            self.queue.set_status(job_id, "completed", message="All stages finished", current_stage=current,
                                  overall_progress=1.0, stage_progress=1.0, eta_seconds=0)
            ctx.events.emit("job.completed", "Pipeline finished", data={"elapsed": time.monotonic() - ctx.job_started})
            return "completed"
        except AwaitingApproval as gate:
            msg = ("Script ready - review and approve it to start production." if gate.gate == "script"
                   else "Reel ready - watch it and approve the export.")
            self._mark_stage(ctx, current, "awaiting_approval", msg)
            self.queue.update(job_id, plan={**plan, "from_stage": current})
            self.queue.set_status(job_id, "awaiting_approval", message=msg, current_stage=current, eta_seconds=None)
            ctx.events.emit("job.awaiting_approval", msg, stage=current, data={"gate": gate.gate})
            return "awaiting_approval"
        except JobPaused:
            self._mark_stage(ctx, current, "paused", "Paused by user")
            self.queue.update(job_id, plan={**plan, "from_stage": current})
            self.queue.set_status(job_id, "paused", message=f"Paused at {current}", current_stage=current, control=None)
            return "paused"
        except JobCancelled:
            self._mark_stage(ctx, current, "cancelled", "Cancelled by user")
            self.queue.update(job_id, plan={**plan, "from_stage": current})
            self.queue.set_status(job_id, "cancelled", message=f"Cancelled at {current}", current_stage=current,
                                  control=None)
            return "cancelled"
        except ResourceBlocked as exc:
            self._mark_stage(ctx, current, "blocked", exc.message, error=exc.to_dict())
            self.queue.update(job_id, plan={**plan, "from_stage": current})
            self.queue.set_status(job_id, "blocked", message=exc.message, error=exc.to_dict(), current_stage=current)
            ctx.events.emit("job.blocked", exc.message, level="warning", stage=current, data=exc.to_dict())
            return "blocked"
        except Exception as exc:  # ReelForgeError or unexpected
            payload = error_payload(exc)
            if not isinstance(exc, ReelForgeError):
                log.error("Stage %s crashed:\n%s", current, traceback.format_exc())
                payload["details"] = {"traceback": traceback.format_exc()[-3000:]}
            self._mark_stage(ctx, current, "failed", payload["message"], error=payload)
            self.queue.update(job_id, plan={**plan, "from_stage": current})
            self.queue.set_status(job_id, "failed", message=payload["message"], error=payload, current_stage=current)
            ctx.events.emit("job.failed", payload["message"], level="error", stage=current, data=payload)
            return "failed"

    def _mark_stage(self, ctx: RunContext, sid: str, status: str, message: str,
                    error: dict[str, Any] | None = None) -> None:
        def apply(st: StoryState) -> None:
            s = st.stage(sid)
            s.status = status  # type: ignore[assignment]
            s.message = message
            s.finished_at = now_iso()
            if error is not None:
                s.error = error
        try:
            ctx.update_state(apply)
        except Exception:  # pragma: no cover
            log.exception("Could not record stage state")
        ctx.events.emit(f"stage.{status}", message, level="error" if status == "failed" else "info", stage=sid,
                        data={"error": error} if error else None)

    MODEL_STAGES = {"script": "llm", "voiceover": "tts", "keyframes": "image", "motion": "video", "captions": "align"}

    @staticmethod
    def _needs_llm(ctx: RunContext) -> bool:
        """Will the script stage actually call the LLM? (Not for a pasted full script or a kept script.)"""
        if ctx.brief.input_mode == "full_script":
            return False
        return ctx.store.read_script(ctx.story_id) is None or bool(ctx.plan.get("regenerate_script"))

    def _refresh_models(self, ctx: RunContext, sid: str) -> None:
        """Re-read the saved model configuration right before a model stage runs, so a change made while the job
        waited (approval, pause, retry) is used - never the snapshot taken when the job was claimed."""
        cfg_name = self.MODEL_STAGES.get(sid)
        if cfg_name is None:
            return
        try:
            job = self.queue.get(ctx.events.job_id) or {}
            app = self.settings_loader()
            resolved = resolve_stage_models(app, self.projects.get_config(ctx.project), self.db,
                                            (job.get("plan") or {}).get("model_map"), env=self.env,
                                            auto_llm=cfg_name == "llm",
                                            import_gguf=cfg_name == "llm" and self._needs_llm(ctx),
                                            on_progress=lambda m: ctx.log(m, "info"))
        except ReelForgeError as exc:
            if exc.code == "gguf_unavailable":
                raise
            ctx.log(f"Could not re-read the saved models ({exc.message}); using the ones from the start of this run.",
                    "warning")
            return
        before = getattr(ctx.sm, cfg_name).model_dump()
        ctx.app, ctx.sm, ctx.bindings = app, resolved.sm, resolved.bindings
        ctx.factory.app = app
        ctx.factory.sm = resolved.sm
        ctx.runtime.app = app
        # a model switched mid-run (e.g. a GGUF imported into Ollama) must still be unloaded before the next heavy stage
        ctx.runtime.engines_in_use |= engines_in_use(app, resolved.sm)
        after = getattr(resolved.sm, cfg_name).model_dump()
        if before != after:
            ctx.log(f"Saved {cfg_name} settings changed since this run started; using the new ones.", "info")

    def _run_stage(self, ctx: RunContext, sid: str) -> None:
        sdef = STAGE_MAP[sid]
        self._refresh_models(ctx, sid)
        ctx.current_stage = sid
        ctx.stage_started = time.monotonic()
        self.queue.update(ctx.events.job_id, current_stage=sid, stage_progress=0.0)  # type: ignore[arg-type]

        def start(st: StoryState) -> None:
            s = st.stage(sid)
            s.status = "running"
            s.started_at = now_iso()
            s.finished_at = None
            s.attempts += 1
            s.error = None
            s.message = None
            s.warnings = []
        ctx.update_state(start)
        ctx.events.emit("stage.started", sdef.title, stage=sid)
        ctx.progress(0.0, sdef.title, force=True)
        t0 = time.monotonic()
        if sdef.kind == "gate":
            result = run_gate(ctx, sid)
        else:
            result = STAGE_FUNCS[sid](ctx)
        elapsed = time.monotonic() - t0

        def finish(st: StoryState) -> None:
            s = st.stage(sid)
            s.status = result.status  # type: ignore[assignment]
            s.finished_at = now_iso()
            s.duration_s = round(elapsed, 2)
            s.message = result.message
            s.backend = result.backend
            s.model = result.model
            if result.fingerprint:
                s.fingerprint = result.fingerprint
        ctx.update_state(finish)
        ctx.mark_stage_done(sid, elapsed)
        ctx.progress(1.0, result.message or sdef.title, force=True)
        ctx.events.emit("stage.completed", f"{sdef.title}: {result.message}".rstrip(": "), stage=sid,
                        data={"status": result.status, "seconds": round(elapsed, 2), "backend": result.backend,
                              "model": result.model})
        if sid in ("script",) and result.status == "done":
            ctx.estimator.record("script", elapsed)


def gate_stage_for(gate: str) -> str:
    return {v: k for k, v in GATE_FOR_STAGE.items()}[gate]
