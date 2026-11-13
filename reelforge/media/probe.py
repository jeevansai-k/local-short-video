"""ffprobe / analysis helpers used by timing and quality checks."""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any

from ..errors import FFmpegError
from .ffmpeg import run_capture


def ffprobe(ffprobe_bin: str, path: Path) -> dict[str, Any]:
    proc = run_capture([ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                        str(path)], timeout=120)
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe could not read {Path(path).name}: {proc.stderr.strip()[:300]}")
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        raise FFmpegError(f"ffprobe returned invalid output for {Path(path).name}")


def media_duration(ffprobe_bin: str, path: Path) -> float:
    info = ffprobe(ffprobe_bin, path)
    dur = info.get("format", {}).get("duration")
    if dur is None:
        for s in info.get("streams", []):
            if s.get("duration"):
                dur = s["duration"]
                break
    try:
        return float(dur)
    except (TypeError, ValueError):
        raise FFmpegError(f"Could not determine the duration of {Path(path).name}")


def parse_rate(rate: str | None) -> float:
    if not rate:
        return 0.0
    if "/" in rate:
        n, d = rate.split("/", 1)
        try:
            return float(n) / float(d) if float(d) else 0.0
        except ValueError:
            return 0.0
    try:
        return float(rate)
    except ValueError:
        return 0.0


def measure_loudness(ffmpeg_bin: str, path: Path) -> dict[str, float | None]:
    proc = run_capture([ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(path), "-filter_complex",
                        "ebur128=peak=true", "-f", "null", "-"], timeout=900)
    text = proc.stderr
    summary = text[text.rfind("Summary:"):] if "Summary:" in text else text
    def grab(pattern: str) -> float | None:
        m = re.search(pattern, summary)
        return float(m.group(1)) if m else None
    return {
        "integrated_lufs": grab(r"I:\s+(-?[\d.]+)\s+LUFS"),
        "true_peak_dbfs": grab(r"Peak:\s+(-?[\d.]+)\s+dBFS"),
        "lra": grab(r"LRA:\s+(-?[\d.]+)\s+LU"),
    }


def detect_silence(ffmpeg_bin: str, path: Path, noise_db: float = -45.0, min_d: float = 2.0) -> list[tuple[float, float]]:
    proc = run_capture([ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(path), "-af",
                        f"silencedetect=noise={noise_db}dB:d={min_d}", "-f", "null", "-"], timeout=900)
    out: list[tuple[float, float]] = []
    start = None
    for line in proc.stderr.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            start = float(m.group(1))
        m = re.search(r"silence_end:\s*(-?[\d.]+)", line)
        if m and start is not None:
            out.append((max(0.0, start), float(m.group(1))))
            start = None
    return out


def detect_black(ffmpeg_bin: str, path: Path, min_d: float = 0.8) -> list[tuple[float, float]]:
    proc = run_capture([ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(path), "-vf",
                        f"blackdetect=d={min_d}:pix_th=0.08", "-an", "-f", "null", "-"], timeout=900)
    out = []
    for m in re.finditer(r"black_start:(-?[\d.]+)\s+black_end:(-?[\d.]+)", proc.stderr):
        out.append((float(m.group(1)), float(m.group(2))))
    return out


def mp4_atom_order(path: Path, limit: int = 64) -> list[str]:
    """Top-level MP4 atoms in file order (to verify +faststart: moov before mdat)."""
    order: list[str] = []
    size = Path(path).stat().st_size
    with open(path, "rb") as f:
        pos = 0
        while pos < size and len(order) < limit:
            f.seek(pos)
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            length, kind = struct.unpack(">I4s", hdr)
            if length == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    break
                length = struct.unpack(">Q", ext)[0]
            elif length == 0:
                length = size - pos
            try:
                order.append(kind.decode("latin-1"))
            except UnicodeDecodeError:
                break
            if length < 8:
                break
            pos += length
    return order


def is_faststart(path: Path) -> bool:
    order = mp4_atom_order(path)
    if "moov" not in order or "mdat" not in order:
        return False
    return order.index("moov") < order.index("mdat")
