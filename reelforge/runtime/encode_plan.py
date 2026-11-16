"""Real-time encoder planning: reads live GPU memory and decides GPU (NVENC / VAAPI / VideoToolbox)
or CPU encoding for the next FFmpeg job. See :mod:`reelforge.media.encoders` for the decision rules."""

from __future__ import annotations

import logging
from typing import Any

from ..config import Settings
from ..media.encoders import EncoderChoice, plan_encoder
from ..media.ffmpeg import FFmpegInfo
from ..schemas.settings import AppSettings
from .engines import EngineControl
from .resources import GpuInfo, gpu_info

log = logging.getLogger(__name__)


def vram_occupant(app: AppSettings, env: Settings, gpu: GpuInfo, current: dict[str, Any] | None = None) -> str | None:
    """Best human-readable name for what is holding GPU memory right now."""
    if current and current.get("model"):
        return str(current["model"])
    try:
        loaded = EngineControl(app, env).ollama_loaded()
    except Exception:  # engine not reachable / invalid URL
        loaded = []
    if loaded:
        return ", ".join(str(m.get("name") or m.get("model")) for m in loaded[:2])
    procs = [p for p in gpu.processes if p.get("used_gb")]
    if procs:
        top = max(procs, key=lambda p: p["used_gb"])
        return f"{top['name']} ({top['used_gb']:.1f} GB)"
    return None


def plan_for_settings(app: AppSettings, env: Settings, info: FFmpegInfo, *, codec: str | None = None,
                      current_model: dict[str, Any] | None = None, gpu: GpuInfo | None = None) -> EncoderChoice:
    gpu = gpu if gpu is not None else gpu_info(with_processes=True)
    occupant = None
    if gpu.available and gpu.free_gb * 1024 < app.encode_min_free_vram_mb and app.encode_backend in ("auto", "nvenc"):
        occupant = vram_occupant(app, env, gpu, current_model)
    return plan_encoder(info, codec=codec or app.video_codec, backend=app.encode_backend,
                        min_free_vram_mb=app.encode_min_free_vram_mb, gpu=gpu, occupant=occupant)
