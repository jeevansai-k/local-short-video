from __future__ import annotations

from typing import Literal

AspectRatio = Literal["9:16", "4:5", "1:1", "16:9"]
CameraMove = Literal["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "static"]
MotionMode = Literal["kenburns", "ai_selected", "ai_all", "static"]
QualityProfileName = Literal["safe", "balanced", "quality"]
InputMode = Literal["idea", "topic", "full_script"]
CaptionStyleName = Literal["bold_pop", "clean", "minimal", "horror"]
CaptionPosition = Literal["lower_third", "center", "upper_third"]

CAMERA_MOVES: tuple[str, ...] = ("zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "static")

OUTPUT_SIZES: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}

LANGUAGES: dict[str, str] = {
    "en": "English",
    "en-gb": "English (UK)",
    "es": "Spanish",
    "fr": "French",
    "it": "Italian",
    "pt-br": "Portuguese (Brazil)",
    "hi": "Hindi",
    "ja": "Japanese",
    "zh": "Chinese (Mandarin)",
    "de": "German",
    "other": "Other (TTS must support it)",
}
