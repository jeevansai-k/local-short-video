"""Backend interfaces. A backend wraps one model engine for one pipeline stage.

``engine`` identifies who owns the GPU memory:
  mock          - nothing loaded
  ollama        - the Ollama server process (unload with keep_alive=0)
  openai_compat - an external server we cannot unload
  comfyui       - the ComfyUI process (unload with POST /free)
  inproc        - loaded inside the worker process (unload = drop references)
  none          - no model (FFmpeg only)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

ProgressFn = Callable[[float, str | None], None]
CancelFn = Callable[[], bool]


def _noop_progress(frac: float, msg: str | None = None) -> None:
    return None


def _never() -> bool:
    return False


class Backend:
    stage: str = ""
    engine: str = "none"
    name: str = "base"
    heavy: bool = False
    supports_offload: bool = False

    def describe(self) -> dict[str, Any]:
        return {"backend": self.name, "engine": self.engine, "model": self.model_label()}

    def model_label(self) -> str:
        return self.name

    def check(self) -> None:
        """Raise ModelNotConfigured / BackendUnavailable if the backend cannot run."""

    def load(self) -> None:
        """Load model weights (in-process backends) or make sure the engine is up."""

    def unload(self) -> None:
        """Release model memory."""

    def vram_estimate_gb(self) -> float | None:
        return None

    def ram_estimate_gb(self) -> float | None:
        return None

    def perf_key(self) -> str:
        return f"{self.stage}:{self.name}:{self.model_label()}"


class LLMBackend(Backend):
    stage = "script"

    def generate(self, system: str, user: str, *, json_schema: dict[str, Any] | None = None,
                 expected_tokens: int = 800, on_progress: ProgressFn = _noop_progress,
                 cancel: CancelFn = _never) -> str:
        raise NotImplementedError


@dataclass
class TTSResult:
    samples: np.ndarray
    sample_rate: int
    words: list[tuple[str, float, float]] | None = None  # optional exact word timings


@dataclass
class Voice:
    id: str
    name: str
    language: str = ""
    gender: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "language": self.language, "gender": self.gender}


class TTSBackend(Backend):
    stage = "voiceover"

    def voices(self) -> list[Voice]:
        return []

    def default_voice(self, language: str = "en") -> str:
        vs = self.voices()
        for v in vs:
            if v.language.startswith(language.split("-")[0]):
                return v.id
        return vs[0].id if vs else ""

    def synthesize(self, text: str, *, voice: str, speed: float = 1.0, language: str = "en",
                   cancel: CancelFn = _never) -> TTSResult:
        raise NotImplementedError


class ImageBackend(Backend):
    stage = "keyframes"

    def generate(self, *, prompt: str, negative: str, width: int, height: int, seed: int, out_path: Path,
                 on_progress: ProgressFn = _noop_progress, cancel: CancelFn = _never) -> dict[str, Any]:
        raise NotImplementedError

    def size_multiple(self) -> int:
        return 16


class VideoBackend(Backend):
    stage = "motion"

    def animate(self, *, image_path: Path, prompt: str, negative: str, width: int, height: int, frames: int,
                fps: int, seed: int, out_path: Path, on_progress: ProgressFn = _noop_progress,
                cancel: CancelFn = _never) -> dict[str, Any]:
        raise NotImplementedError


class AlignBackend(Backend):
    stage = "captions"

    def transcribe_words(self, audio_path: Path, language: str = "en",
                         cancel: CancelFn = _never) -> list[tuple[str, float, float]]:
        raise NotImplementedError
