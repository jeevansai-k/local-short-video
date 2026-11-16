"""Environment check without starting the server:  python scripts/doctor.py"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def line(status: str, label: str, detail: str) -> None:
    icon = {"ok": "[ OK ]", "warn": "[WARN]", "error": "[FAIL]", "info": "[INFO]"}[status]
    print(f"{icon} {label:<26} {detail}")


def main() -> int:
    from reelforge.config import get_settings
    from reelforge.errors import ReelForgeError
    from reelforge.media.ffmpeg import locate
    from reelforge.runtime.resources import gpu_info, system_snapshot

    env = get_settings()
    bad = 0
    py = sys.version_info
    line("ok" if py >= (3, 11) else "error", "Python", sys.version.split()[0])
    bad += py < (3, 11)
    try:
        ff = locate(env.ffmpeg_path, env.ffprobe_path)
        ok = ff.has_libx264 and ff.has_libass
        line("ok" if ok else "warn", "FFmpeg", f"{ff.version} at {ff.ffmpeg} (libx264={ff.has_libx264}, libass={ff.has_libass})")
    except ReelForgeError as exc:
        line("error", "FFmpeg", exc.message)
        for a in exc.advice:
            print("        ->", a)
        bad += 1
    g = gpu_info()
    if g.available:
        line("ok", "GPU", f"{g.name}, {g.total_gb:.1f} GB VRAM ({g.free_gb:.1f} GB free), driver {g.driver}")
    else:
        line("warn", "GPU", "No NVIDIA GPU detected (AI models will be very slow; video encoding uses the CPU)")
    snap = system_snapshot({"projects": env.projects_path})
    line("ok" if snap["ram"]["total_gb"] >= 15 else "warn", "RAM", f"{snap['ram']['total_gb']:.1f} GB total")
    free = shutil.disk_usage(env.home).free / 1024**3
    line("ok" if free > 20 else "warn", "Disk", f"{free:.0f} GB free on the ReelForge drive")
    for mod, label in (("kokoro_onnx", "kokoro-onnx (optional)"), ("piper", "piper-tts (optional)"),
                       ("faster_whisper", "faster-whisper (optional)")):
        line("ok" if importlib.util.find_spec(mod) else "info", label,
             "installed" if importlib.util.find_spec(mod) else "not installed")
    dist = env.frontend_path / "index.html"
    line("ok" if dist.is_file() else "error", "Web UI build", str(dist) if dist.is_file() else "missing: cd frontend && npm install && npm run build")
    bad += not dist.is_file()
    print("\nAll required checks passed." if not bad else f"\n{bad} required check(s) failed.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
