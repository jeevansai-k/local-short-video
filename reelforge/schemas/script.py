"""Script and scene plan (script.json)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .common import CameraMove


class Scene(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(..., pattern=r"^s\d{2,3}$")
    narration: str = Field(..., min_length=1, max_length=1500)
    caption_text: str | None = Field(None, max_length=1500, description="Caption override; defaults to narration.")
    on_screen_text: str | None = Field(None, max_length=120)
    image_prompt: str = Field(..., min_length=1, max_length=2000)
    negative_prompt: str | None = Field(None, max_length=1000)
    motion_prompt: str = Field("", max_length=1000)
    camera_move: CameraMove = "zoom_in"
    use_ai_motion: bool = False
    duration_hint_s: float | None = Field(None, ge=0.5, le=60)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)

    @field_validator("narration", "image_prompt")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = re.sub(r"\s+", " ", v).strip()
        if not v:
            raise ValueError("must not be empty")
        return v

    @property
    def caption_source(self) -> str:
        return (self.caption_text or self.narration).strip()


class PublishMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = Field("", max_length=160)
    description: str = Field("", max_length=3000)
    hashtags: list[str] = Field(default_factory=list, max_length=40)
    thumbnail_text: str = Field("", max_length=80)
    thumbnail_scene: str | None = Field(None, pattern=r"^s\d{2,3}$", description="Scene whose keyframe is used for the thumbnail.")

    @field_validator("hashtags", mode="before")
    @classmethod
    def _norm_tags(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = re.split(r"[\s,]+", v)
        out: list[str] = []
        for tag in v or []:
            t = re.sub(r"[^\w]", "", str(tag).lstrip("#"), flags=re.UNICODE)
            if t and f"#{t}" not in out:
                out.append(f"#{t}")
        return out[:40]


class Script(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: int = 1
    title: str = Field("", max_length=160)
    hook: str = Field("", max_length=400)
    language: str = Field("en", max_length=16)
    visual_bible: str = Field("", max_length=1500,
                              description="Recurring character/setting description appended to image prompts for consistency.")
    scenes: list[Scene] = Field(..., min_length=1, max_length=40)
    publish: PublishMeta = Field(default_factory=PublishMeta)
    generated_by: dict[str, Any] = Field(default_factory=dict)
    edited_by_user: bool = False
    updated_at: str | None = None

    @model_validator(mode="after")
    def _unique_ids(self) -> Script:
        ids = [s.id for s in self.scenes]
        if len(ids) != len(set(ids)):
            raise ValueError("scene ids must be unique")
        return self

    def scene(self, scene_id: str) -> Scene | None:
        return next((s for s in self.scenes if s.id == scene_id), None)

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration for s in self.scenes)


def scene_id(index: int) -> str:
    """1-based index → 's01'."""
    return f"s{index:02d}"


def renumber_scenes(scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Assign fresh sequential ids (used when the user adds/removes/reorders scenes)."""
    out = []
    for i, s in enumerate(scenes, start=1):
        s = dict(s)
        s["id"] = scene_id(i)
        out.append(s)
    return out
