"""The 12 pipeline stages (order, titles, kinds)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StageDef:
    id: str
    title: str
    description: str
    kind: str = "auto"      # "auto" | "gate"
    engine: str = "none"    # llm | tts | image | video | align | ffmpeg | none
    heavy: bool = False


STAGES: list[StageDef] = [
    StageDef("brief", "Story brief", "Validate the story brief."),
    StageDef("script", "Script & scene plan", "Write the narration and scene plan with the local LLM.", engine="llm", heavy=True),
    StageDef("script_review", "Script approval", "Review and approve the script before production.", kind="gate"),
    StageDef("voiceover", "Voiceover", "Generate narration per scene with local TTS.", engine="tts", heavy=True),
    StageDef("timing", "Scene timing", "Compute scene timing from the narration audio."),
    StageDef("keyframes", "Keyframe images", "Generate one keyframe image per scene.", engine="image", heavy=True),
    StageDef("motion", "Motion clips", "Optional image-to-video for selected scenes (others use Ken Burns).", engine="video", heavy=True),
    StageDef("captions", "Captions", "Create timed captions (SRT/VTT/ASS).", engine="align"),
    StageDef("assembly", "Video assembly", "Render segments and the final 1080x1920 MP4 with FFmpeg.", engine="ffmpeg"),
    StageDef("quality_check", "Quality check", "Verify resolution, codecs, duration, loudness and silence."),
    StageDef("final_review", "Final review", "Watch the reel and approve it for export.", kind="gate"),
    StageDef("export", "Export", "Write the final MP4, captions, thumbnail and post text to the output folder."),
]

STAGE_IDS: list[str] = [s.id for s in STAGES]
STAGE_MAP: dict[str, StageDef] = {s.id: s for s in STAGES}

# What a user edit invalidates (used by the API when scenes change).
REGEN_START = {"narration": "voiceover", "image": "keyframes", "motion": "motion", "captions": "captions"}


def stage_index(stage_id: str) -> int:
    return STAGE_IDS.index(stage_id) if stage_id in STAGE_IDS else 0


def stage_range(from_stage: str | None, until_stage: str | None) -> list[str]:
    a = stage_index(from_stage) if from_stage else 0
    b = stage_index(until_stage) if until_stage else len(STAGE_IDS) - 1
    if b < a:
        b = a
    return STAGE_IDS[a:b + 1]


def public_stages() -> list[dict[str, str]]:
    return [{"id": s.id, "title": s.title, "description": s.description, "kind": s.kind, "engine": s.engine,
             "heavy": s.heavy} for s in STAGES]
