"""Quality profiles tuned for a 6 GB laptop GPU, and resolution helpers."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..schemas.common import OUTPUT_SIZES


@dataclass(frozen=True)
class QualityProfile:
    name: str
    label: str
    description: str
    keyframe_9x16: tuple[int, int]
    video_9x16: tuple[int, int]
    video_frames: int
    max_ai_scenes: int
    llm_ctx: int
    x264_preset: str


PROFILES: dict[str, QualityProfile] = {
    "safe": QualityProfile(
        "safe", "Safe (6 GB)", "Lowest memory use. Keyframes 576x1024 upscaled to 1080x1920. Ken Burns motion "
        "by default; AI clips (if enabled) at 384x672, 33 frames.",
        (576, 1024), (384, 672), 33, 2, 4096, "medium"),
    "balanced": QualityProfile(
        "balanced", "Balanced", "Keyframes 720x1280. AI motion for up to 3 selected scenes at 480x832, 33 frames.",
        (720, 1280), (480, 832), 33, 3, 4096, "medium"),
    "quality": QualityProfile(
        "quality", "Quality (8-12 GB+)", "Keyframes 864x1536, AI clips 704x1280 / 49 frames. Expect offloading, "
        "long waits or out-of-memory errors on 6 GB.",
        (864, 1536), (704, 1280), 49, 40, 8192, "slow"),
}


def get_profile(name: str | None) -> QualityProfile:
    return PROFILES.get(name or "safe", PROFILES["safe"])


def output_size(aspect: str) -> tuple[int, int]:
    return OUTPUT_SIZES.get(aspect, OUTPUT_SIZES["9:16"])


def _round(v: float, m: int) -> int:
    return max(m, int(round(v / m)) * m)


def fit_size(base_9x16: tuple[int, int], aspect: str, multiple: int = 16) -> tuple[int, int]:
    """Same pixel budget as the 9:16 base size, reshaped to ``aspect``."""
    area = base_9x16[0] * base_9x16[1]
    ow, oh = output_size(aspect)
    r = ow / oh
    w = math.sqrt(area * r)
    h = math.sqrt(area / r)
    return _round(w, multiple), _round(h, multiple)


def keyframe_size(profile: QualityProfile, aspect: str, multiple: int = 16, family: str = "") -> tuple[int, int]:
    base = profile.keyframe_9x16
    if family == "sd15":
        base = (512, 912)  # SD 1.5 is trained at 512 px
    return fit_size(base, aspect, multiple)


def video_size(profile: QualityProfile, aspect: str) -> tuple[int, int]:
    return fit_size(profile.video_9x16, aspect, 32)


def valid_frames(frames: int) -> int:
    """Wan-style models need 4k+1 frames."""
    frames = max(5, int(frames))
    return ((frames - 1) // 4) * 4 + 1


def degrade_keyframe(w: int, h: int, multiple: int = 16, floor_long_side: int = 640) -> tuple[int, int] | None:
    """One rung down (~80% of each side). None when already at the floor."""
    if max(w, h) <= floor_long_side:
        return None
    return _round(w * 0.8, multiple), _round(h * 0.8, multiple)


def degrade_video(w: int, h: int, frames: int) -> tuple[int, int, int] | None:
    if frames > 17:
        return w, h, valid_frames(max(17, frames - 16))
    if max(w, h) > 512:
        return _round(w * 0.8, 32), _round(h * 0.8, 32), frames
    return None
