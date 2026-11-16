"""Run context shared by all stages of one job run."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..backends.registry import BackendFactory
from ..config import Settings
from ..errors import JobCancelled, JobPaused, ValidationFailed
from ..jobs.events import JobEvents
from ..jobs.queue import JobQueue
from ..media.encoders import EncoderChoice
from ..media.ffmpeg import FFmpegInfo, locate
from ..projects.manager import ProjectManager
from ..projects.stories import StoryPaths, StoryStore
from ..runtime.encode_plan import plan_for_settings
from ..runtime.estimates import Estimator
from ..runtime.manager import ModelRuntimeManager
from ..runtime.profiles import QualityProfile, output_size
from ..schemas.brief import Brief
from ..schemas.project import ProjectConfig
from ..schemas.script import Script
from ..schemas.settings import AppSettings, StageModels
from ..schemas.state import ItemState, StoryState
from ..util.timefmt import now_iso


class Control:
    """Cooperative pause/cancel checks against the job row (cached for 0.3 s)."""

    def __init__(self, queue: JobQueue | None, job_id: str | None) -> None:
        self.queue = queue
        self.job_id = job_id
        self._cache: tuple[float, str | None] = (0.0, None)

    def _value(self) -> str | None:
        if not self.queue or not self.job_id:
            return None
        now = time.monotonic()
        if now - self._cache[0] > 0.3:
            self._cache = (now, self.queue.control(self.job_id))
        return self._cache[1]

    def cancel_requested(self) -> bool:
        return self._value() == "cancel"

    def checkpoint(self) -> None:
        v = self._value()
        if v == "cancel":
            raise JobCancelled()
        if v == "pause":
            raise JobPaused()


@dataclass
class RunContext:
    env: Settings
    app: AppSettings
    sm: StageModels
    projects: ProjectManager
    store: StoryStore
    paths: StoryPaths
    project: str
    story_id: str
    project_cfg: ProjectConfig
    brief: Brief
    profile: QualityProfile
    events: JobEvents
    control: Control
    runtime: ModelRuntimeManager
    factory: BackendFactory
    estimator: Estimator
    plan: dict[str, Any] = field(default_factory=dict)
    bindings: list[dict[str, Any]] = field(default_factory=list)
    fps: int = 30
    weights: dict[str, float] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    current_stage: str = ""
    job_started: float = field(default_factory=time.monotonic)
    stage_started: float = field(default_factory=time.monotonic)
    _ffmpeg: FFmpegInfo | None = None
    _done: set[str] = field(default_factory=set)
    _speed: float = 1.0

    # ------------------------------------------------------------ basics
    @property
    def out_size(self) -> tuple[int, int]:
        return output_size(self.brief.aspect_ratio)

    def ffmpeg(self) -> FFmpegInfo:
        if self._ffmpeg is None:
            self._ffmpeg = locate(self.env.ffmpeg_path, self.env.ffprobe_path)
        return self._ffmpeg

    def encoder_choice(self, codec: str | None = None, *, announce: bool = False) -> EncoderChoice:
        """GPU-first encoder for the next FFmpeg job, decided from live VRAM (see media/encoders.py)."""
        choice = plan_for_settings(self.app, self.env, self.ffmpeg(), codec=codec, current_model=self.runtime.current)
        if announce:
            self.log(f"Encoding backend: {choice.label} - {choice.encoder}. {choice.reason}",
                     "warning" if choice.fallback and "VRAM" in choice.label else "info")
            self.events.emit("encode.backend", f"Encoding with {choice.label}", stage=self.current_stage or None,
                             data=choice.to_dict())
        return choice

    def script(self) -> Script:
        s = self.store.read_script(self.story_id)
        if s is None:
            raise ValidationFailed("This story has no script yet. Generate or write the script first.")
        return s

    def state(self) -> StoryState:
        return self.store.read_state(self.story_id)

    def update_state(self, fn: Callable[[StoryState], None]) -> StoryState:
        return self.store.update_state(self.story_id, fn)

    def set_item(self, stage: str, scene_id: str, **fields: Any) -> None:
        def apply(st: StoryState) -> None:
            item = st.stage(stage).items.get(scene_id) or ItemState()
            data = item.model_dump()
            data.update(fields)
            data["updated_at"] = now_iso()
            st.stage(stage).items[scene_id] = ItemState.model_validate(data)
        self.update_state(apply)

    def item(self, stage: str, scene_id: str) -> ItemState | None:
        st = self.state().stages.get(stage)
        return st.items.get(scene_id) if st else None

    def is_forced(self, stage: str, scene_id: str) -> bool:
        forced = (self.plan.get("force") or {}).get(stage, [])
        if "*" in forced or scene_id in forced:
            return True
        st = self.state()
        return scene_id in st.force_regen.get(stage, [])

    def clear_forced(self, stage: str, scene_id: str) -> None:
        def apply(st: StoryState) -> None:
            if scene_id in st.force_regen.get(stage, []):
                st.force_regen[stage].remove(scene_id)
                if not st.force_regen[stage]:
                    st.force_regen.pop(stage)
        self.update_state(apply)

    def prompt_file(self, name: str) -> str:
        return self.projects.read_prompt(self.project, name)

    # -------------------------------------------------------- reporting
    def log(self, message: str, level: str = "info", **data: Any) -> None:
        self.events.log(message, level=level, stage=self.current_stage or None, **data)

    def warn(self, message: str) -> None:
        self.log(message, "warning")

        def apply(st: StoryState) -> None:
            w = st.stage(self.current_stage).warnings
            if message not in w:
                w.append(message)
        if self.current_stage:
            self.update_state(apply)

    def checkpoint(self) -> None:
        self.control.checkpoint()

    def cancel_requested(self) -> bool:
        return self.control.cancel_requested()

    def overall(self, stage_frac: float) -> float:
        total = sum(self.weights.get(s, 0.0) for s in self.order) or 1.0
        done = sum(self.weights.get(s, 0.0) for s in self.order if s in self._done)
        cur = self.weights.get(self.current_stage, 0.0) * max(0.0, min(1.0, stage_frac))
        return max(0.0, min(1.0, (done + cur) / total))

    def eta(self, stage_frac: float) -> float | None:
        remaining = sum(self.weights.get(s, 0.0) for s in self.order if s not in self._done and s != self.current_stage)
        remaining += self.weights.get(self.current_stage, 0.0) * (1 - max(0.0, min(1.0, stage_frac)))
        return max(0.0, remaining * self._speed)

    def progress(self, frac: float, message: str | None = None, *, force: bool = False, **extra: Any) -> None:
        frac = max(0.0, min(1.0, frac))
        self.events.progress(stage=self.current_stage, stage_frac=frac, overall=self.overall(frac), message=message,
                             eta_seconds=self.eta(frac), elapsed=time.monotonic() - self.job_started, force=force,
                             extra=extra or None)

    def mark_stage_done(self, stage: str, elapsed: float) -> None:
        self._done.add(stage)
        est_done = sum(self.weights.get(s, 0.0) for s in self._done)
        actual = time.monotonic() - self.job_started
        if est_done > 3:
            self._speed = max(0.3, min(3.0, actual / est_done))
