"""Story brief: everything the user decides before generation (brief.json)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .common import AspectRatio, CaptionPosition, CaptionStyleName, InputMode, MotionMode, QualityProfileName


class VoiceSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    voice_id: str = Field("", max_length=120, description="Voice name for the TTS backend (empty = backend default).")
    speed: float = Field(1.0, ge=0.5, le=2.0)


class CaptionSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    enabled: bool = True
    style: CaptionStyleName = "bold_pop"
    highlight_words: bool = True
    uppercase: bool = False
    position: CaptionPosition = "lower_third"
    max_words: int = Field(4, ge=1, le=10)
    font: str | None = Field(None, max_length=120, description="Font family name (system or project assets/fonts).")
    font_size: int | None = Field(None, ge=20, le=200)


class MusicSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    enabled: bool = False
    track: str = Field("builtin:ambient_pad", max_length=200,
                       description="'builtin:<name>' or a file name inside the project's assets/music folder.")
    volume_db: float = Field(-20.0, ge=-45.0, le=0.0)
    ducking: bool = True
    fade_in_s: float = Field(1.0, ge=0, le=10)
    fade_out_s: float = Field(2.0, ge=0, le=10)


class Brief(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: int = 1
    title: str = Field("", max_length=160)
    input_mode: InputMode = "idea"
    idea: str = Field(..., min_length=3, max_length=20000,
                      description="Story idea, topic, or the full script (depending on input_mode).")
    story_type: str = Field("custom", max_length=60)
    language: str = Field("en", max_length=16)
    tone: str = Field("", max_length=200)
    target_duration_s: int = Field(45, ge=10, le=180)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    visual_style: str = Field("", max_length=400)
    aspect_ratio: AspectRatio = "9:16"
    motion_mode: MotionMode = "kenburns"
    captions: CaptionSettings = Field(default_factory=CaptionSettings)
    music: MusicSettings = Field(default_factory=MusicSettings)
    quality_profile: QualityProfileName = "safe"
    auto_approve: bool = False
    fit_to_duration: bool = False
    scene_gap_s: float = Field(0.25, ge=0.0, le=2.0)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    notes: str = Field("", max_length=2000)
    created_at: str | None = None
    updated_at: str | None = None

    @field_validator("idea")
    @classmethod
    def _strip_idea(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Please describe the story idea (at least a few words).")
        return v


BRIEF_DEFAULT_KEYS = (
    "story_type", "language", "tone", "target_duration_s", "voice", "visual_style", "aspect_ratio",
    "motion_mode", "captions", "music", "quality_profile", "auto_approve", "fit_to_duration", "scene_gap_s",
)


def brief_with_defaults(data: dict[str, Any], defaults: dict[str, Any]) -> Brief:
    """Merge project defaults under user-provided brief fields (deep for nested settings)."""
    merged: dict[str, Any] = {}
    for key in BRIEF_DEFAULT_KEYS:
        if key in defaults:
            merged[key] = defaults[key]
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **{k: v for k, v in value.items() if v is not None}}
        elif value is not None:
            merged[key] = value
    return Brief.model_validate(merged)
