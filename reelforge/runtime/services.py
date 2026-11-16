"""Local services ReelForge depends on: health checks, binary discovery and detached launching.

Every start is an argument list (never a shell string), the child is detached from ReelForge (it survives a
restart of the server and never blocks the UI), and stdout + stderr go to ``data/logs/service_<id>.log`` so the
exact error can be shown when something does not come up. Health is verified with the service's own endpoint,
polled with backoff for up to ~20 s.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from ..errors import ReelForgeError, ValidationFailed
from ..media.ffmpeg import locate
from ..schemas.settings import AppSettings
from ..security import check_engine_url

log = logging.getLogger(__name__)
IS_WINDOWS = sys.platform.startswith("win")
POLL_DELAYS = (0.4, 0.6, 0.8, 1.0, 1.0, 1.5, 1.5, 2.0, 2.0, 2.5, 3.0, 3.0)  # sums to ~19 s
SERVICE_IDS = ("lmstudio", "ollama", "comfyui", "worker", "ffmpeg", "tts", "whisper")
LABELS = {"lmstudio": "LM Studio server", "ollama": "Ollama", "comfyui": "ComfyUI", "worker": "Background worker",
          "ffmpeg": "FFmpeg", "tts": "Voice (TTS) engine", "whisper": "Caption alignment (Whisper)"}
EXE = {"lmstudio": ("lms", "lms.exe"), "ollama": ("ollama", "ollama.exe")}
COMFY_ARGS = ["--listen", "127.0.0.1", "--port", "8188", "--reserve-vram", "0.8", "--disable-smart-memory",
              "--preview-method", "none"]


# ------------------------------------------------------------------ binaries
def _home_candidates(service: str) -> list[Path]:
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    if service == "lmstudio":
        return [home / ".lmstudio" / "bin" / "lms", home / ".lmstudio" / "bin" / "lms.exe",
                home / ".cache" / "lm-studio" / "bin" / "lms", Path("/usr/local/bin/lms")]
    if service == "ollama":
        return [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama"), Path("/opt/homebrew/bin/ollama"),
                local / "Programs" / "Ollama" / "ollama.exe"]
    return []


def find_binary(service: str, app: AppSettings) -> str | None:
    """Configured path, then PATH, then well-known install locations."""
    custom = (app.service_paths or {}).get(service)
    if custom and Path(custom).is_file():
        return custom
    for name in EXE.get(service, ()):
        found = shutil.which(name)
        if found:
            return found
    for c in _home_candidates(service):
        if c.is_file():
            return str(c)
    return None


def resolve_user_path(service: str, raw: str) -> str:
    """Accept a file, or a folder that contains the executable (also its bin/ sub-folder)."""
    if service not in EXE:
        raise ValidationFailed(f"{LABELS.get(service, service)} has no executable to configure here.")
    p = Path(os.path.expandvars(raw.strip().strip('"'))).expanduser()
    if p.is_file():
        return str(p.resolve())
    if p.is_dir():
        for base in (p, p / "bin"):
            for name in EXE[service]:
                if (base / name).is_file():
                    return str((base / name).resolve())
    raise ValidationFailed(f"No '{EXE[service][0]}' executable found at {p}. Pick the file itself, or the folder "
                           "that contains it.")


def comfy_command(app: AppSettings) -> tuple[list[str], str] | None:
    """(argv, cwd) from Settings → Managed ComfyUI, else an auto-detected install (``~/AI/ComfyUI`` ...)."""
    c = app.comfyui
    if c.command.strip():
        try:
            argv = shlex.split(c.command, posix=not IS_WINDOWS)
        except ValueError:
            return None
        cwd = c.cwd.strip() or None
        return argv, str(Path(cwd).expanduser()) if cwd else str(Path.cwd())
    home = Path.home()
    for d in (home / "AI" / "ComfyUI", home / "ComfyUI", home / "Desktop" / "ComfyUI", home / "Documents" / "ComfyUI"):
        if (d / "main.py").is_file():
            for py in (d / "venv" / "bin" / "python", d / "venv" / "Scripts" / "python.exe", d / ".venv" / "bin" / "python"):
                if py.is_file():
                    return [str(py), "main.py", *COMFY_ARGS], str(d)
            return [sys.executable, "main.py", *COMFY_ARGS], str(d)
    return None


# ------------------------------------------------------------------ health
def _get(url: str, timeout: float = 2.0) -> tuple[bool, str]:
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as c:
            r = c.get(url)
        return r.status_code < 400, f"HTTP {r.status_code}"
    except httpx.HTTPError as exc:
        return False, type(exc).__name__


def _health_url(service: str, app: AppSettings, env: Settings) -> str | None:
    try:
        if service == "lmstudio":
            return check_engine_url(app.openai_compat_url, allow_remote=env.allow_remote_backends,
                                    what="OpenAI-compatible server") + "/models"
        if service == "ollama":
            return check_engine_url(app.ollama_url, allow_remote=env.allow_remote_backends, what="Ollama") + "/api/version"
        if service == "comfyui":
            return check_engine_url(app.comfyui.url, allow_remote=env.allow_remote_backends,
                                    what="ComfyUI") + "/system_stats"
    except ValidationFailed:
        return None
    return None


def log_path(env: Settings, service: str) -> Path:
    return env.logs_path / f"service_{service}.log"


def log_tail(env: Settings, service: str, n: int = 25) -> list[str]:
    p = log_path(env, service)
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in lines[-n:] if ln.strip()]


def used_by_config(service: str, app: AppSettings) -> bool:
    """Is this service needed by the current settings? (Fix-all only starts what you actually use.)"""
    if service == "lmstudio":
        return app.stage_models.llm.backend == "openai_compat"
    if service == "ollama":
        return app.stage_models.llm.backend == "ollama"
    if service == "comfyui":
        return app.stage_models.image.backend == "comfyui" or app.stage_models.video.backend == "comfyui"
    return True


def status(service: str, app: AppSettings, env: Settings, supervisor: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": service, "label": LABELS[service], "status": "offline", "detail": "", "can_start": False,
                           "needs_path": False, "binary": None, "used": used_by_config(service, app),
                           "log_tail": [], "advice": []}
    if service in ("lmstudio", "ollama", "comfyui"):
        url = _health_url(service, app, env)
        ok, why = _get(url) if url else (False, "invalid URL in Settings")
        out["url"] = url
        if ok:
            out.update(status="ok", detail="Running / healthy")
            return out
        out["detail"] = f"Not reachable ({why})"
        if service == "comfyui":
            cmd = comfy_command(app)
            out["can_start"] = cmd is not None
            out["binary"] = cmd[0][0] if cmd else None
            if cmd is None:
                out["needs_path"] = False
                out["advice"] = ["Set the launch command + folder under Settings → Engines → Managed ComfyUI, or "
                                 "install ComfyUI to ~/AI/ComfyUI so it is found automatically."]
        else:
            binary = find_binary(service, app)
            out["binary"] = binary
            out["can_start"] = binary is not None
            out["needs_path"] = binary is None
            if binary is None:
                out["status"] = "missing"
                out["detail"] = f"{LABELS[service]} command-line tool not found."
                out["advice"] = [("Open LM Studio once and run: ~/.lmstudio/bin/lms bootstrap — or point ReelForge at "
                                  "the 'lms' file below.") if service == "lmstudio" else
                                 "Install Ollama (https://ollama.com/download) or point ReelForge at the 'ollama' file."]
        out["log_tail"] = log_tail(env, service)
        return out
    if service == "worker":
        s = supervisor.status() if supervisor else {"running": False, "message": "no supervisor"}
        enabled = bool(getattr(supervisor, "enabled", False))
        out.update(status="ok" if s.get("running") else "offline", can_start=enabled and not s.get("running"),
                   detail=f"{s.get('state')} (pid {s.get('pid')})" if s.get("running") else
                   (s.get("message") or ("stopped" if enabled else "auto-start is disabled (RF_AUTOSTART_WORKER=false)")))
        return out
    if service == "ffmpeg":
        try:
            ff = locate(env.ffmpeg_path, env.ffprobe_path)
            out.update(status="ok" if ff.has_libx264 else "warn", detail=f"{ff.version} ({ff.ffmpeg})")
        except ReelForgeError as exc:
            out.update(status="missing", detail=exc.message, advice=exc.advice)
        return out
    pkgs = {"tts": ("kokoro_onnx", "piper"), "whisper": ("faster_whisper",)}[service]
    have = [p for p in pkgs if importlib.util.find_spec(p) is not None]
    out.update(status="ok" if have else "info",
               detail=("Python package ready: " + ", ".join(have) + " (runs inside the worker, nothing to start)")
               if have else "Python package not installed (runs inside the worker)")
    if not have:
        out["advice"] = ["pip install -r requirements-optional.txt"]
    return out


def status_all(app: AppSettings, env: Settings, supervisor: Any = None) -> list[dict[str, Any]]:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=len(SERVICE_IDS)) as pool:
        return list(pool.map(lambda s: status(s, app, env, supervisor), SERVICE_IDS))


# ------------------------------------------------------------------ starting
@dataclass
class StartResult:
    service: str
    started: bool
    healthy: bool
    detail: str
    pid: int | None = None
    exit_code: int | None = None
    needs_path: bool = False
    seconds: float = 0.0

    def to_dict(self, env: Settings) -> dict[str, Any]:
        return {"service": self.service, "started": self.started, "healthy": self.healthy, "detail": self.detail,
                "pid": self.pid, "exit_code": self.exit_code, "needs_path": self.needs_path,
                "seconds": round(self.seconds, 1), "log_tail": log_tail(env, self.service)}


def _spawn(argv: list[str], cwd: str | None, logfile: Path) -> subprocess.Popen:
    logfile.parent.mkdir(parents=True, exist_ok=True)
    out = open(logfile, "ab")  # noqa: SIM115 - handed to the child, which keeps it open
    out.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} $ {' '.join(shlex.quote(a) for a in argv)}\n".encode())
    out.flush()
    kw: dict[str, Any] = {}
    if IS_WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000     # DETACHED | NEW_PROCESS_GROUP | NO_WINDOW
    else:
        kw["start_new_session"] = True                                    # survives ReelForge, no controlling terminal
    try:
        return subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                close_fds=True, **kw)
    finally:
        out.close()


def _poll_health(url: str, proc: subprocess.Popen | None) -> tuple[bool, int | None, float]:
    t0 = time.monotonic()
    for delay in POLL_DELAYS:
        time.sleep(delay)
        if _get(url, 1.5)[0]:
            return True, None, time.monotonic() - t0
        if proc is not None and proc.poll() not in (None, 0):
            return False, proc.returncode, time.monotonic() - t0   # crashed: stop waiting
    return False, proc.poll() if proc is not None else None, time.monotonic() - t0


def start(service: str, app: AppSettings, env: Settings, supervisor: Any = None) -> StartResult:
    if service not in SERVICE_IDS:
        raise ValidationFailed(f"Unknown service '{service}'.")
    cur = status(service, app, env, supervisor)
    if cur["status"] == "ok":
        return StartResult(service, False, True, "Already running.")
    if service == "worker":
        if supervisor is None or not getattr(supervisor, "enabled", False):
            return StartResult(service, False, False, "The worker is disabled (RF_AUTOSTART_WORKER=false).")
        t0 = time.monotonic()
        supervisor.restart()
        for delay in POLL_DELAYS:
            time.sleep(delay)
            if supervisor.status().get("running"):
                return StartResult(service, True, True, "Worker restarted.", seconds=time.monotonic() - t0)
        return StartResult(service, True, False, supervisor.status().get("message") or "The worker did not come up.",
                           seconds=time.monotonic() - t0)
    if service in ("ffmpeg", "tts", "whisper"):
        return StartResult(service, False, cur["status"] == "ok", "; ".join(cur["advice"]) or cur["detail"])
    url = _health_url(service, app, env)
    if not url:
        return StartResult(service, False, False, "The URL in Settings is invalid or not local.")
    lp = log_path(env, service)
    proc: subprocess.Popen | None = None
    if service == "comfyui":
        cmd = comfy_command(app)
        if cmd is None:
            return StartResult(service, False, False, "No launch command configured and no ComfyUI install found.",
                               needs_path=True)
        argv, cwd = cmd
        if not Path(cwd).is_dir():
            return StartResult(service, False, False, f"ComfyUI folder not found: {cwd}", needs_path=True)
        exe = argv[0]
        if not (Path(exe).is_file() or shutil.which(exe)):
            return StartResult(service, False, False, f"Cannot run '{exe}' (not found).", needs_path=True)
    else:
        binary = find_binary(service, app)
        if binary is None:
            return StartResult(service, False, False, cur["detail"], needs_path=True)
        argv, cwd = ([binary, "server", "start"] if service == "lmstudio" else [binary, "serve"]), None
    try:
        proc = _spawn(argv, cwd, lp)
    except OSError as exc:
        return StartResult(service, False, False, f"Could not start {argv[0]}: {exc.strerror or exc}", needs_path=True)
    healthy, code, secs = _poll_health(url, proc)
    if healthy:
        return StartResult(service, True, True, "Running / healthy", pid=proc.pid, seconds=secs)
    tail = log_tail(env, service, 3)
    why = (f"exited with code {code}" if code not in (None, 0) else
           "started but did not answer within ~20 s (it may still be loading)")
    return StartResult(service, True, False, f"{LABELS[service]} {why}." + (f" Last output: {tail[-1]}" if tail else ""),
                       pid=proc.pid, exit_code=code, seconds=secs)
