"""Test-only fake backends: let the test-suite drive the whole pipeline without models.

The application never imports this module; tests patch ``BackendFactory`` with these.

* FakeLLM      - deterministic script writer (per story-type vocabulary)
* FakeTTS      - "speech-like" tone bursts with exact word timings
* FakeImage    - procedural placeholder keyframes (Pillow)
* FakeVideo    - short animated clips made by FFmpeg from the keyframe
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from reelforge.backends.base import (
    CancelFn,
    ImageBackend,
    LLMBackend,
    ProgressFn,
    TTSBackend,
    TTSResult,
    VideoBackend,
    Voice,
    _never,
    _noop_progress,
)
from reelforge.errors import JobCancelled
from reelforge.media.ffmpeg import FFmpegInfo, run_ffmpeg
from reelforge.schemas.brief import Brief

from .fake_media import MOCK_VOICES, mock_speech, render_mock_keyframe
from .fake_writer import mock_script_json
from .vocab import vocab_for


def fake_sleep(seconds: float, cancel: CancelFn = _never, on_tick=None) -> None:
    end = time.monotonic() + max(0.0, seconds)
    start = time.monotonic()
    while True:
        now = time.monotonic()
        if now >= end:
            return
        if cancel():
            raise JobCancelled()
        if on_tick and seconds > 0:
            on_tick(min(1.0, (now - start) / seconds))
        time.sleep(min(0.1, end - now))


class FakeLLM(LLMBackend):
    current_brief: Brief | None = None  # set by the ``fake_backends`` fixture before the script stage runs

    engine = "none"  # loads nothing, so the runtime manager skips GPU bookkeeping
    name = "fake"

    def __init__(self, delay_scale: float = 0.0) -> None:
        self.delay_scale = delay_scale
        self.brief: Brief | None = FakeLLM.current_brief

    def model_label(self) -> str:
        return "fake-writer"

    def set_context(self, brief: Brief) -> None:
        self.brief = brief

    def generate(self, system: str, user: str, *, json_schema: dict[str, Any] | None = None,
                 expected_tokens: int = 800, on_progress: ProgressFn = _noop_progress,
                 cancel: CancelFn = _never) -> str:
        if self.brief is None:
            raise RuntimeError("FakeLLM needs set_context(brief) before generate().")
        fake_sleep(2.5 * self.delay_scale, cancel, lambda f: on_progress(f * 0.95, "Writing (mock)…"))
        on_progress(1.0, None)
        return mock_script_json(self.brief)


class FakeTTS(TTSBackend):
    engine = "none"  # loads nothing, so the runtime manager skips GPU bookkeeping
    name = "fake"

    def __init__(self, delay_scale: float = 0.0) -> None:
        self.delay_scale = delay_scale

    def model_label(self) -> str:
        return "fake-voice"

    def voices(self) -> list[Voice]:
        return [Voice(id=v, name=v.replace("_", " ").title(), language="any") for v in MOCK_VOICES]

    def default_voice(self, language: str = "en") -> str:
        return "mock_narrator"

    def synthesize(self, text: str, *, voice: str, speed: float = 1.0, language: str = "en",
                   cancel: CancelFn = _never) -> TTSResult:
        if voice not in MOCK_VOICES:
            voice = "mock_narrator"
        fake_sleep(0.25 * self.delay_scale, cancel)
        samples, words = mock_speech(text, voice=voice, speed=speed, sr=24000)
        return TTSResult(samples=samples, sample_rate=24000, words=words)


class FakeImage(ImageBackend):
    engine = "none"  # loads nothing, so the runtime manager skips GPU bookkeeping
    name = "fake"

    def __init__(self, delay_scale: float = 0.0, story_type: str = "custom") -> None:
        self.delay_scale = delay_scale
        self.story_type = story_type
        self.scene_index = 1
        self.scene_count = 1
        self.style = ""

    def model_label(self) -> str:
        return "fake-placeholder"

    def generate(self, *, prompt: str, negative: str, width: int, height: int, seed: int, out_path: Path,
                 on_progress: ProgressFn = _noop_progress, cancel: CancelFn = _never) -> dict[str, Any]:
        steps = 4
        for i in range(steps):
            fake_sleep(0.3 * self.delay_scale, cancel)
            on_progress((i + 1) / (steps + 1), f"step {i + 1}/{steps}")
        palette = vocab_for(self.story_type).get("palette")
        render_mock_keyframe(out_path, width, height, scene_index=self.scene_index, scene_count=self.scene_count,
                             prompt=prompt, style=self.style, seed=seed, palette=palette)
        on_progress(1.0, None)
        return {"width": width, "height": height, "seed": seed, "steps": steps}


class FakeVideo(VideoBackend):
    engine = "none"  # loads nothing, so the runtime manager skips GPU bookkeeping
    name = "fake"

    def __init__(self, ffmpeg: FFmpegInfo, delay_scale: float = 0.0) -> None:
        self.ffmpeg = ffmpeg
        self.delay_scale = delay_scale

    def model_label(self) -> str:
        return "fake-motion"

    def animate(self, *, image_path: Path, prompt: str, negative: str, width: int, height: int, frames: int,
                fps: int, seed: int, out_path: Path, on_progress: ProgressFn = _noop_progress,
                cancel: CancelFn = _never) -> dict[str, Any]:
        fake_sleep(0.8 * self.delay_scale, cancel, lambda f: on_progress(0.5 * f, "denoising (mock)"))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        duration = frames / fps
        vf = (f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,crop={width * 2}:{height * 2},"
              f"zoompan=z='1+0.18*on/{max(1, frames - 1)}':x='iw/2-(iw/zoom/2)+20*sin(on/6)':"
              f"y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps},"
              f"hue=h='12*sin(2*PI*t/{max(0.5, duration):.2f})',noise=alls=6:allf=t,format=yuv420p")
        run_ffmpeg(self.ffmpeg.ffmpeg, ["-i", str(image_path), "-vf", vf, "-frames:v", str(frames),
                                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-an",
                                        str(out_path)],
                   duration=duration, on_progress=lambda f: on_progress(0.5 + 0.5 * f, "encoding (mock)"),
                   cancel_check=cancel)
        return {"frames": frames, "fps": fps, "width": width, "height": height, "seed": seed}
