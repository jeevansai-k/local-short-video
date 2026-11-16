"""GPU-first video encoder selection with a VRAM-aware CPU fallback.

Order of preference
-------------------
1. A hardware encoder that works on this machine:
   * NVIDIA NVENC  (``h264_nvenc`` / ``hevc_nvenc``)  - Windows and Linux
   * VAAPI         (``h264_vaapi`` / ``hevc_vaapi``)  - Linux (Intel / AMD)
   * VideoToolbox  (``h264_videotoolbox`` / ``hevc_videotoolbox``) - macOS
2. The CPU encoder (``libx264`` / ``libx265``).

An encoder that exists in the FFmpeg build is not necessarily usable (no GPU, old driver, no render
node), so every hardware candidate is *probed* with a tiny real encode before it is chosen.

NVENC allocates dedicated GPU memory for each session. When a model is resident in VRAM and less than
``min_free_vram_mb`` is free, starting a session risks an out-of-memory failure that would also disturb
the resident model, so the plan falls back to the CPU encoder instead and says why.
"""

from __future__ import annotations

import glob
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from ..errors import ReelForgeError
from ..runtime.resources import GpuInfo
from .ffmpeg import FFmpegInfo, run_capture

ENCODER_NAMES: dict[tuple[str, str], str] = {
    ("nvenc", "h264"): "h264_nvenc", ("nvenc", "hevc"): "hevc_nvenc",
    ("vaapi", "h264"): "h264_vaapi", ("vaapi", "hevc"): "hevc_vaapi",
    ("videotoolbox", "h264"): "h264_videotoolbox", ("videotoolbox", "hevc"): "hevc_videotoolbox",
    ("cpu", "h264"): "libx264", ("cpu", "hevc"): "libx265",
}
API_LABEL = {"nvenc": "NVENC", "vaapi": "VAAPI", "videotoolbox": "VideoToolbox"}
PROBE_RETRY_AFTER_S = 60.0


@dataclass(frozen=True)
class EncoderChoice:
    encoder: str          # FFmpeg encoder name, e.g. h264_nvenc
    codec: str            # h264 | hevc
    api: str              # nvenc | vaapi | videotoolbox | cpu
    hardware: bool
    label: str            # "GPU [NVENC]" | "CPU [libx264]" | "CPU Fallback [VRAM Occupied by qwen3:4b]"
    reason: str
    fallback: bool = False
    vaapi_device: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def tag(self) -> str:
        """Short token for cache file names (segments encoded by different encoders are never mixed)."""
        return self.encoder


# ------------------------------------------------------------------ probing
_probe_lock = threading.Lock()
_probe_cache: dict[tuple[str, str, str | None], tuple[bool, str, float]] = {}


def find_vaapi_device() -> str | None:
    nodes = sorted(glob.glob("/dev/dri/renderD*"))
    return nodes[0] if nodes else None


def _probe_cmd(info: FFmpegInfo, encoder: str, device: str | None) -> list[str]:
    cmd = [info.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
    if encoder.endswith("_vaapi"):
        cmd += ["-vaapi_device", device or ""]
    cmd += ["-f", "lavfi", "-i", "color=c=black:s=256x256:r=30:d=0.5"]
    if encoder.endswith("_vaapi"):
        cmd += ["-vf", "format=nv12,hwupload"]
    cmd += ["-frames:v", "3", "-an", "-c:v", encoder]
    if not encoder.endswith("_vaapi"):
        cmd += ["-pix_fmt", "yuv420p"]
    return cmd + ["-f", "null", "-"]


_FALLOUT = ("Nothing was written", "Error while opening encoder", "Error while filtering", "Conversion failed",
            "Error initializing", "Operation not permitted", "Error parsing global options", "Device creation failed")


def probe_reason(output: str, returncode: int = 1) -> str:
    """The root cause from FFmpeg's stderr (e.g. "Cannot load libcuda.so.1"), without the follow-on noise."""
    lines = [re.sub(r"^\[[^\]]*\]\s*", "", ln.strip()) for ln in output.splitlines() if ln.strip()]
    useful = [ln for ln in lines if not any(f in ln for f in _FALLOUT)]
    pick = (useful or lines or [f"encoder failed to initialise (exit code {returncode})"])[0]
    return pick[:160]


def probe_hardware_encoder(info: FFmpegInfo, encoder: str, device: str | None = None) -> tuple[bool, str]:
    """Run a 3-frame test encode. Successes are cached for the process; failures are re-tried after 60 s."""
    key = (info.ffmpeg, encoder, device)
    now = time.monotonic()
    with _probe_lock:
        hit = _probe_cache.get(key)
        if hit and (hit[0] or now - hit[2] < PROBE_RETRY_AFTER_S):
            return hit[0], hit[1]
    if encoder.endswith("_vaapi") and not device:
        ok, why = False, "no /dev/dri/renderD* render node found"
    else:
        try:
            r = run_capture(_probe_cmd(info, encoder, device), timeout=20)
            ok = r.returncode == 0
            why = "" if ok else probe_reason((r.stderr or "") + "\n" + (r.stdout or ""), r.returncode)
        except Exception as exc:  # timeout, OSError
            ok, why = False, f"{type(exc).__name__}: {exc}"
    with _probe_lock:
        _probe_cache[key] = (ok, why, now)
    return ok, why


def clear_probe_cache() -> None:
    with _probe_lock:
        _probe_cache.clear()


def detect_hardware(info: FFmpegInfo) -> list[dict[str, Any]]:
    """Which hardware encoders actually work (for Settings / doctor)."""
    out = []
    for api in ("nvenc", "vaapi", "videotoolbox"):
        for codec in ("h264", "hevc"):
            enc = ENCODER_NAMES[(api, codec)]
            if enc not in info.encoders:
                continue
            device = find_vaapi_device() if api == "vaapi" else None
            ok, why = probe_hardware_encoder(info, enc, device)
            out.append({"encoder": enc, "api": api, "codec": codec, "working": ok, "detail": why})
    return out


# ------------------------------------------------------------------ planning
def platform_order(system: str | None = None) -> list[str]:
    system = system or sys.platform
    if system.startswith("win"):
        return ["nvenc"]
    if system == "darwin":
        return ["videotoolbox"]
    return ["nvenc", "vaapi"]


def _cpu_choice(info: FFmpegInfo, codec: str, label: str, reason: str, fallback: bool) -> EncoderChoice:
    enc = ENCODER_NAMES[("cpu", codec)]
    if enc not in info.encoders:
        raise ReelForgeError(
            f"This FFmpeg build has no {enc} encoder, and no hardware encoder is usable. "
            "Install a full FFmpeg build (Windows: winget install Gyan.FFmpeg).", code="ffmpeg_missing")
    return EncoderChoice(enc, codec, "cpu", False, label.replace("{enc}", enc), reason.replace("{enc}", enc),
                         fallback)


def plan_encoder(
    info: FFmpegInfo, *, codec: str = "h264", backend: str = "auto", min_free_vram_mb: int = 1024,
    gpu: GpuInfo | None = None, occupant: str | None = None, system: str | None = None,
    probe: Callable[[FFmpegInfo, str, str | None], tuple[bool, str]] = probe_hardware_encoder,
    vaapi_device: str | None = None,
) -> EncoderChoice:
    """Pick the encoder for one encode job. Pure apart from the (injectable) probe."""
    codec = codec if codec in ("h264", "hevc") else "h264"
    if backend == "cpu":
        return _cpu_choice(info, codec, "CPU [{enc}]", "CPU encoding was selected in Settings.", False)
    order = [backend] if backend != "auto" else platform_order(system)
    failures: list[str] = []
    for api in order:
        enc = ENCODER_NAMES.get((api, codec))
        if enc is None:
            continue
        if enc not in info.encoders:
            failures.append(f"{enc}: not in this FFmpeg build")
            continue
        if api == "nvenc" and gpu is not None and gpu.available:
            free_mb = gpu.free_gb * 1024
            if free_mb < min_free_vram_mb:
                who = occupant or "another GPU process"
                return _cpu_choice(
                    info, codec, f"CPU Fallback [VRAM Occupied by {who}]",
                    f"Only {free_mb:.0f} MB of GPU memory is free (< {min_free_vram_mb} MB needed to start an "
                    f"NVENC session); using {{enc}} on the CPU instead of risking an out-of-memory error.", True)
        device = (vaapi_device or find_vaapi_device()) if api == "vaapi" else None
        ok, why = probe(info, enc, device)
        if ok:
            return EncoderChoice(enc, codec, api, True, f"GPU [{API_LABEL[api]}]",
                                 f"{enc} test encode succeeded.", False, device)
        failures.append(f"{enc}: {why or 'test encode failed'}")
    detail = "; ".join(failures) if failures else "no hardware encoder exists for this platform"
    choice = _cpu_choice(info, codec, "CPU [{enc}]", f"No usable hardware encoder ({detail}).", True)
    return choice


# ------------------------------------------------------------------ FFmpeg arguments
def pre_input_args(c: EncoderChoice) -> list[str]:
    return ["-vaapi_device", c.vaapi_device] if c.api == "vaapi" and c.vaapi_device else []


def filter_tail(c: EncoderChoice) -> str:
    """Pixel-format conversion that ends the video filter graph (VAAPI needs a hardware upload)."""
    return "format=nv12,hwupload" if c.api == "vaapi" else "format=yuv420p"


def video_args(c: EncoderChoice, *, crf: int, preset: str, intermediate: bool = False) -> list[str]:
    """Encoder-specific options. ``crf`` is the single quality knob:

    =========== =================================================
    libx264     -crf crf
    libx265     -crf crf+4   (x265 CRF is ~4 higher for similar quality)
    *_nvenc     -rc vbr -cq crf+1 (h264) / crf+5 (hevc), -b:v 0
    *_vaapi     -qp crf+2
    videotoolbox fixed average bitrate (no CRF mode): 14 Mbit/s (30 Mbit/s for intermediates)
    =========== =================================================

    ``intermediate`` selects near-lossless, fast settings for per-scene segments that are re-encoded later.
    """
    hevc = c.codec == "hevc"
    tag = ["-tag:v", "hvc1"] if hevc else []
    if c.api == "cpu":
        if hevc:
            q = 18 if intermediate else crf + 4
            return ["-c:v", "libx265", "-preset", "veryfast" if intermediate else preset, "-crf", str(q),
                    "-pix_fmt", "yuv420p", *tag, "-x265-params", "log-level=error"]
        return ["-c:v", "libx264", "-preset", "veryfast" if intermediate else preset,
                "-crf", "16" if intermediate else str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p"]
    if c.api == "nvenc":
        q = 16 if intermediate else crf
        args = ["-c:v", c.encoder, "-preset", "p3" if intermediate else "p5", "-tune", "hq", "-rc", "vbr",
                "-cq", str(q + (5 if hevc else 1)), "-b:v", "0", "-pix_fmt", "yuv420p"]
        return args + (tag if hevc else ["-profile:v", "high"])
    if c.api == "vaapi":
        q = 16 if intermediate else crf
        return ["-c:v", c.encoder, "-qp", str(q + 2), *(tag if hevc else ["-profile:v", "high"])]
    if c.api == "videotoolbox":
        return ["-c:v", c.encoder, "-b:v", "30M" if intermediate else "14M", "-pix_fmt", "yuv420p",
                *(tag if hevc else ["-profile:v", "high"])]
    raise ReelForgeError(f"Unknown encoder API '{c.api}'.")
