"""Pipeline state (state.json) and timeline (timeline.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

StageStatus = Literal[
    "pending", "running", "done", "skipped", "failed", "stale",
    "awaiting_approval", "approved", "blocked", "cancelled", "paused",
]


class ItemState(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: StageStatus = "pending"
    fingerprint: str | None = None
    output: str | None = None
    seed: int | None = None
    duration_s: float | None = None
    notes: list[str] = Field(default_factory=list)
    error: str | None = None
    attempts: int = 0
    updated_at: str | None = None


class StageState(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: StageStatus = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    duration_s: float | None = None
    attempts: int = 0
    message: str | None = None
    error: dict[str, Any] | None = None
    backend: str | None = None
    model: str | None = None
    fingerprint: str | None = None
    warnings: list[str] = Field(default_factory=list)
    items: dict[str, ItemState] = Field(default_factory=dict)


class Approval(BaseModel):
    approved: bool = False
    at: str | None = None
    by: Literal["user", "auto", "user_script"] = "user"
    fingerprint: str | None = None


class StoryState(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: int = 1
    story_id: str
    project: str
    stages: dict[str, StageState] = Field(default_factory=dict)
    approvals: dict[str, Approval] = Field(default_factory=dict)
    force_regen: dict[str, list[str]] = Field(default_factory=dict)
    outputs: dict[str, str] = Field(default_factory=dict)
    last_job_id: str | None = None
    exported_at: str | None = None
    updated_at: str | None = None

    def stage(self, name: str) -> StageState:
        if name not in self.stages:
            self.stages[name] = StageState()
        return self.stages[name]


class WordTiming(BaseModel):
    w: str
    start: float
    end: float


class TimelineScene(BaseModel):
    id: str
    index: int
    start: float
    end: float
    audio_file: str
    audio_duration: float
    gap_after: float
    words: list[WordTiming] = Field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


class Timeline(BaseModel):
    schema_version: int = 1
    total_duration: float
    width: int
    height: int
    fps: int = 30
    narration_file: str = "audio/narration.wav"
    sample_rate: int = 24000
    target_duration: float | None = None
    deviation_pct: float | None = None
    word_timing_source: Literal["tts", "estimate", "whisper"] = "estimate"
    scenes: list[TimelineScene]
