"""System info, resources, doctor (environment check), global SSE stream."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import platform
import sys
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from ... import __version__
from ...errors import ReelForgeError
from ...media.audio import BUILTIN_TRACKS
from ...media.captions import CAPTION_STYLES
from ...media.encoders import detect_hardware
from ...media.ffmpeg import locate
from ...pipeline.stages import public_stages
from ...projects.presets import preset_summaries
from ...runtime import encode_plan
from ...runtime.encode_plan import plan_for_settings
from ...runtime.profiles import PROFILES
from ...runtime.resources import gpu_info, system_snapshot
from ...schemas.common import CAMERA_MOVES, LANGUAGES, OUTPUT_SIZES
from ...security import is_loopback_host
from ..hub import sse_format, sse_stream
from ..state import AppState, get_state

router = APIRouter(tags=["system"])


@router.get("/health")
def health(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return {"ok": True, "version": __version__}


@router.get("/system/info")
def info(state: AppState = Depends(get_state)) -> dict[str, Any]:
    env = state.env
    try:
        ff = locate(env.ffmpeg_path, env.ffprobe_path).to_dict()
        ff_error = None
    except ReelForgeError as exc:
        ff, ff_error = None, exc.to_dict()
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()}",
        "paths": {"home": str(env.home), "projects": str(env.projects_path), "data": str(env.data_path),
                  "models": str(env.models_path)},
        "bind": {"host": env.host, "port": env.port, "loopback": is_loopback_host(env.host)},
        "offline": env.offline,
        "ffmpeg": ff,
        "ffmpeg_error": ff_error,
        "gpu": gpu_info().to_dict(),
        "presets": preset_summaries(),
        "languages": LANGUAGES,
        "aspect_ratios": OUTPUT_SIZES,
        "camera_moves": list(CAMERA_MOVES),
        "caption_styles": list(CAPTION_STYLES),
        "builtin_tracks": {k: v["label"] for k, v in BUILTIN_TRACKS.items()},
        "profiles": [{"id": p.name, "label": p.label, "description": p.description,
                      "keyframe": p.keyframe_9x16, "video": p.video_9x16, "frames": p.video_frames}
                     for p in PROFILES.values()],
        "stages": public_stages(),
    }


@router.get("/system/encoders")
def encoders(state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Which hardware encoders really work here, and what the next encode would use given live VRAM."""
    env = state.env
    try:
        info = locate(env.ffmpeg_path, env.ffprobe_path)
    except ReelForgeError as exc:
        return {"ffmpeg_error": exc.to_dict(), "detected": [], "plan": None}
    gpu = encode_plan.gpu_info(with_processes=True)
    try:
        plan = plan_for_settings(state.settings(), env, info, gpu=gpu).to_dict()
    except ReelForgeError as exc:
        plan = {"error": exc.message}
    return {"detected": detect_hardware(info), "plan": plan,
            "cpu_encoders": {"libx264": info.has_libx264, "libx265": "libx265" in info.encoders},
            "gpu": {"available": gpu.available, "name": gpu.name, "free_mb": round(gpu.free_gb * 1024),
                    "total_mb": round(gpu.total_gb * 1024)}}


@router.get("/system/resources")
def resources(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return system_snapshot(state.resource_paths(), with_processes=True)


def _check(cid: str, label: str, status: str, detail: str, advice: list[str] | None = None) -> dict[str, Any]:
    return {"id": cid, "label": label, "status": status, "detail": detail, "advice": advice or []}


def _probe_http(url: str, path: str) -> tuple[bool, Any]:
    try:
        with httpx.Client(timeout=1.5, trust_env=False) as c:
            r = c.get(url.rstrip("/") + path)
            if r.status_code < 400:
                return True, r.json()
            return False, f"HTTP {r.status_code}"
    except Exception as exc:
        return False, type(exc).__name__


@router.get("/system/doctor")
async def doctor(state: AppState = Depends(get_state)) -> dict[str, Any]:
    env = state.env
    app = state.settings()
    checks: list[dict[str, Any]] = []
    py_ok = sys.version_info >= (3, 11)
    checks.append(_check("python", "Python", "ok" if py_ok else "error", sys.version.split()[0],
                         [] if py_ok else ["Install Python 3.11 or 3.12."]))
    try:
        ff = locate(env.ffmpeg_path, env.ffprobe_path)
        detail = f"{ff.version} ({ff.ffmpeg})"
        st = "ok" if ff.has_libx264 and ff.has_libass else "warn"
        adv = []
        if not ff.has_libass:
            adv.append("This FFmpeg build cannot burn in captions (no libass). Use a 'full' build, e.g. winget install Gyan.FFmpeg.")
        if not ff.has_libx264:
            adv.append("This FFmpeg build has no libx264 encoder.")
        checks.append(_check("ffmpeg", "FFmpeg", st, detail, adv))
    except ReelForgeError as exc:
        checks.append(_check("ffmpeg", "FFmpeg", "error", exc.message, exc.advice))
    gpu = gpu_info()
    if gpu.available:
        checks.append(_check("gpu", "GPU", "ok", f"{gpu.name}, {gpu.total_gb:.1f} GB VRAM ({gpu.free_gb:.1f} GB free), driver {gpu.driver}"))
    else:
        checks.append(_check("gpu", "GPU", "warn", "No NVIDIA GPU detected: AI image/video models will be very slow and video encoding uses the CPU.",
                             ["Install the NVIDIA driver; check that the laptop uses the dedicated GPU."]))
    snap = system_snapshot(state.resource_paths())
    checks.append(_check("ram", "Memory", "ok" if snap["ram"]["total_gb"] >= 15 else "warn",
                         f"{snap['ram']['total_gb']:.1f} GB total, {snap['ram']['available_gb']:.1f} GB free"))
    disk = snap["disk"].get("projects", {})
    free = disk.get("free_gb", 0)
    checks.append(_check("disk", "Disk (projects)", "ok" if free >= 20 else ("warn" if free >= 5 else "error"),
                         f"{free:.0f} GB free at {disk.get('path', '')}"))
    w = state.supervisor.status()
    checks.append(_check("worker", "Background worker", "ok" if w["running"] else "error",
                         f"{w['state']} (pid {w['pid']})" if w["running"] else (w["message"] or "not running"),
                         [] if w["running"] else ["Restart it from Settings → Worker."]))
    checks.append(_check("network", "Network exposure", "ok" if is_loopback_host(env.host) else "warn",
                         f"Listening on {env.host}:{env.port}" + ("" if is_loopback_host(env.host) else " (reachable from your network!)")))
    ok, data = await asyncio.to_thread(_probe_http, app.ollama_url, "/api/version")
    checks.append(_check("ollama", "Ollama", "ok" if ok else ("warn" if app.stage_models.llm.backend == "ollama" else "info"),
                         f"running, version {data.get('version')}" if ok and isinstance(data, dict) else f"not reachable at {app.ollama_url} ({data})",
                         [] if ok else ["Only needed for real script generation with Ollama."]))
    ok, data = await asyncio.to_thread(_probe_http, app.comfyui.url, "/system_stats")
    detail = "not reachable"
    if ok and isinstance(data, dict):
        dev = (data.get("devices") or [{}])[0]
        detail = f"running, {(data.get('system') or {}).get('comfyui_version', '')} on {dev.get('name', '?')}"
    checks.append(_check("comfyui", "ComfyUI", "ok" if ok else "info", detail if ok else f"not reachable at {app.comfyui.url}",
                         [] if ok else ["Only needed for real keyframes/clips."]))
    for mod, label in (("kokoro_onnx", "kokoro-onnx (Kokoro TTS)"), ("piper", "piper-tts"),
                       ("faster_whisper", "faster-whisper")):
        present = importlib.util.find_spec(mod) is not None
        checks.append(_check(f"pkg_{mod}", label, "ok" if present else "info", "installed" if present else "not installed",
                             [] if present else ["Optional: pip install -r requirements-optional.txt"]))
    for label, p in (("projects", env.projects_path), ("data", env.data_path)):
        writable = os.access(p, os.W_OK)
        checks.append(_check(f"write_{label}", f"Write access ({label})", "ok" if writable else "error", str(p)))
    worst = "ok"
    for c in checks:
        if c["status"] == "error":
            worst = "error"
        elif c["status"] == "warn" and worst != "error":
            worst = "warn"
    return {"overall": worst, "checks": checks}


@router.get("/events")
async def events(request: Request, state: AppState = Depends(get_state)) -> StreamingResponse:
    initial = []
    for key in ("resources", "worker"):
        if key in state.hub.latest:
            initial.append(sse_format(state.hub.latest[key], event=key))
    return StreamingResponse(sse_stream(request, state.hub, initial=initial), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
