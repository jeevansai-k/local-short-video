"""Stage 10: automated quality checks on the final MP4."""

from __future__ import annotations

from typing import Any

from ..errors import ReelForgeError
from ..media.probe import detect_black, detect_silence, ffprobe, is_faststart, measure_loudness, parse_rate
from ..util.atomic import atomic_write_json
from ..util.timefmt import now_iso
from .common import StageResult
from .context import RunContext


def _check(cid: str, label: str, status: str, detail: str) -> dict[str, str]:
    return {"id": cid, "label": label, "status": status, "detail": detail}


def run_quality_check(ctx: RunContext) -> StageResult:
    info = ctx.ffmpeg()
    out = ctx.paths.final / "reel.mp4"
    if not out.is_file():
        raise ReelForgeError("final/reel.mp4 is missing; run the assembly stage first.", code="qc_failed")
    w, h = ctx.out_size
    tl = ctx.store.read_timeline(ctx.story_id)
    checks: list[dict[str, Any]] = []
    ctx.progress(0.05, "Reading the video")
    probe = ffprobe(info.ffprobe, out)
    v = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v is None or a is None:
        raise ReelForgeError("The final video is missing its video or audio stream.", code="qc_failed",
                             details={"streams": [s.get("codec_type") for s in probe.get("streams", [])]})
    res_ok = (v.get("width"), v.get("height")) == (w, h)
    checks.append(_check("resolution", "Resolution", "pass" if res_ok else "fail",
                         f"{v.get('width')}x{v.get('height')} (expected {w}x{h})"))
    checks.append(_check("video_codec", "Video codec", "pass" if v.get("codec_name") == "h264" else "fail",
                         f"{v.get('codec_name')} / {v.get('pix_fmt')}"))
    checks.append(_check("pixel_format", "Pixel format", "pass" if v.get("pix_fmt") == "yuv420p" else "warn",
                         f"{v.get('pix_fmt')} (yuv420p plays everywhere)"))
    fps = parse_rate(v.get("avg_frame_rate") or v.get("r_frame_rate"))
    checks.append(_check("fps", "Frame rate", "pass" if abs(fps - ctx.fps) < 0.5 else "warn", f"{fps:.2f} fps"))
    checks.append(_check("audio", "Audio", "pass" if a.get("codec_name") == "aac" else "warn",
                         f"{a.get('codec_name')} {a.get('sample_rate')} Hz, {a.get('channels')} ch"))
    dur = float(probe.get("format", {}).get("duration") or 0)
    if tl:
        diff = abs(dur - tl.total_duration)
        checks.append(_check("duration", "Duration", "pass" if diff < 0.5 else "warn",
                             f"{dur:.2f}s (timeline {tl.total_duration:.2f}s)"))
    plat = "pass" if dur <= 90 else "warn"
    checks.append(_check("platform_length", "Platform length", plat,
                         f"{dur:.0f}s - " + ("fits Reels/Shorts/TikTok" if plat == "pass" else "over 90 s; check platform limits")))
    size_mb = out.stat().st_size / 1024 / 1024
    checks.append(_check("file_size", "File size", "pass" if size_mb < 250 else "warn", f"{size_mb:.1f} MB"))
    fast = is_faststart(out)
    checks.append(_check("faststart", "Web streaming (faststart)", "pass" if fast else "warn",
                         "moov atom before media data" if fast else "moov atom at the end"))
    ctx.checkpoint()
    ctx.progress(0.35, "Measuring loudness")
    loud = measure_loudness(info.ffmpeg, out)
    lufs = loud.get("integrated_lufs")
    peak = loud.get("true_peak_dbfs")
    if lufs is not None:
        checks.append(_check("loudness", "Loudness", "pass" if -16.5 <= lufs <= -11.5 else "warn",
                             f"{lufs:.1f} LUFS (target -14), true peak {peak if peak is not None else '?'} dBFS"))
    ctx.checkpoint()
    ctx.progress(0.6, "Looking for silence")
    silences = [s for s in detect_silence(info.ffmpeg, out, noise_db=-50, min_d=2.5) if s[1] - s[0] >= 2.5]
    checks.append(_check("silence", "Long silences", "pass" if not silences else "warn",
                         "none" if not silences else ", ".join(f"{s:.1f}-{e:.1f}s" for s, e in silences[:4])))
    ctx.checkpoint()
    ctx.progress(0.8, "Looking for black frames")
    blacks = detect_black(info.ffmpeg, out, min_d=1.0)
    checks.append(_check("black_frames", "Black frames", "pass" if not blacks else "warn",
                         "none" if not blacks else ", ".join(f"{s:.1f}-{e:.1f}s" for s, e in blacks[:4])))
    counts = {k: sum(1 for c in checks if c["status"] == k) for k in ("pass", "warn", "fail")}
    overall = "fail" if counts["fail"] else ("warn" if counts["warn"] else "pass")
    report = {"checked_at": now_iso(), "overall": overall, "counts": counts, "checks": checks,
              "loudness": loud, "duration": dur, "file": "final/reel.mp4"}
    atomic_write_json(ctx.paths.final / "qc_report.json", report)
    for c in checks:
        if c["status"] != "pass":
            ctx.warn(f"QC {c['label']}: {c['detail']}")
    ctx.progress(1.0, f"QC {overall}")
    return StageResult(message=f"{counts['pass']} passed, {counts['warn']} warnings, {counts['fail']} failed")
