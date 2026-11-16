"""Project (story-type folder) configuration: projects/<slug>/config.json."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BrandSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    logo_enabled: bool = False
    logo_file: str = Field("logo.png", max_length=120)
    position: Literal["top_right", "top_left", "bottom_right", "bottom_left"] = "top_right"
    opacity: float = Field(0.85, ge=0.05, le=1.0)
    scale: float = Field(0.16, ge=0.03, le=0.5, description="Logo width as a fraction of the video width.")


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: int = 1
    name: str = Field(..., min_length=1, max_length=80)
    slug: str
    preset: str = "custom"
    description: str = Field("", max_length=1000)
    defaults: dict[str, Any] = Field(default_factory=dict, description="Default brief fields for new stories.")
    stage_models: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Per-stage overrides of the global model selection (partial).")
    model_map: dict[str, str] = Field(
        default_factory=dict,
        description="Per-stage model bindings for this project (script_model, voice_model, keyframes_model, "
                    "motion_model, caption_model) -> model-registry id; overrides the global map.")
    brand: BrandSettings = Field(default_factory=BrandSettings)
    created_at: str | None = None
    updated_at: str | None = None
