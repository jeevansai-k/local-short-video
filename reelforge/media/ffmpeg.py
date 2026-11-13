"""Locate FFmpeg, probe its capabilities and run it safely.

* Commands are argument lists (never a shell string).
* Progress comes from ``-progress pipe:1``; stderr goes to a log file so the
  pipe can never dead-lock.
* Cancellation kills the whole process tree.
* FFmpeg runs at below-normal priority so the laptop stays responsive.
"""

from __future__ import annotations

import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from ..errors import FFmpegError, JobCancelled, ReelForgeError

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform.startswith("win")
CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


@dataclass
class FFmpegInfo:
    ffmpeg: str
    ffprobe: str
    version: str = ""
    encoders: set[str] = field(default_factory=set)
    filters: set[str] = field(default_factory=set)

    @property
    def has_libass(self) -> bool:
        return "subtitles" in self.filters or "ass" in self.filters

    @property
    def has_nvenc(self) -> bool:
        return "h264_nvenc" in self.encoders

    @property
    def has_libx264(self) -> bool:
        return "libx264" in self.encoders

    def to_dict(self) -> dict:
        needed = ["zoompan", "subtitles", "loudnorm", "sidechaincompress", "amix", "ebur128", "silencedetect",
                  "blackdetect", "overlay", "reverse", "apad"]
        return {
            "ffmpeg": self.ffmpeg, "ffprobe": self.ffprobe, "version": self.version,
            "libx264": self.has_libx264, "nvenc": self.has_nvenc, "libass": self.has_libass,
            "missing_filters": [f for f in needed if f not in self.filters],
        }


def _windows_candidates(name: str) -> list[Path]:
    exe = f"{name}.exe"
    local = os.environ.get("LOCALAPPDATA", "")
    home = Path.home()
    return [
        Path(local) / "Microsoft" / "WinGet" / "Links" / exe,
        Path("C:/ffmpeg/bin") / exe,
        Path("C:/Program Files/ffmpeg/bin") / exe,
        Path("C:/ProgramData/chocolatey/bin") / exe,
        home / "scoop" / "shims" / exe,
    ]


def _find_tool(name: str, explicit: str | None, sibling_of: str | None = None) -> str | None:
    if explicit:
        p = Path(os.path.expandvars(explicit)).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(explicit)
        if found:
            return found
    if sibling_of:
        sib = Path(sibling_of).with_name(name + (".exe" if IS_WINDOWS else ""))
        if sib.is_file():
            return str(sib)
    found = shutil.which(name)
    if found:
        return found
    if IS_WINDOWS:
        for c in _windows_candidates(name):
            if c.is_file():
                return str(c)
    return None


_info_cache: dict[tuple[str | None, str | None], FFmpegInfo] = {}
_info_lock = threading.Lock()


def _popen_kwargs() -> dict:
    if IS_WINDOWS:
        return {"creationflags": CREATE_NO_WINDOW}
    return {}


def locate(ffmpeg_path: str | None = None, ffprobe_path: str | None = None, *, refresh: bool = False) -> FFmpegInfo:
    key = (ffmpeg_path, ffprobe_path)
    with _info_lock:
        if not refresh and key in _info_cache:
            return _info_cache[key]
        ff = _find_tool("ffmpeg", ffmpeg_path)
        if not ff:
            raise ReelForgeError("FFmpeg was not found.", code="ffmpeg_missing", status=503)
        fp = _find_tool("ffprobe", ffprobe_path, sibling_of=ff)
        if not fp:
            raise ReelForgeError("ffprobe was not found (it ships with FFmpeg).", code="ffmpeg_missing", status=503)
        info = FFmpegInfo(ffmpeg=ff, ffprobe=fp)
        try:
            out = subprocess.run([ff, "-hide_banner", "-version"], capture_output=True, text=True, timeout=20,
                                 **_popen_kwargs())
            m = re.search(r"ffmpeg version (\S+)", out.stdout)
            info.version = m.group(1) if m else out.stdout.splitlines()[0] if out.stdout else "?"
            enc = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20,
                                 **_popen_kwargs())
            for line in enc.stdout.splitlines():
                m = re.match(r"^\s*[VASFXBD.]{6}\s+(\S+)", line)
                if m:
                    info.encoders.add(m.group(1))
            flt = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20,
                                 **_popen_kwargs())
            for line in flt.stdout.splitlines():
                m = re.match(r"^\s*[TSCA.|]{2,3}\s+(\S+)\s+\S+->\S+", line)
                if m:
                    info.filters.add(m.group(1))
        except (OSError, subprocess.SubprocessError) as exc:
            raise ReelForgeError(f"FFmpeg could not be started: {exc}", code="ffmpeg_missing", status=503)
        _info_cache[key] = info
        return info


def default_threads(configured: int = 0) -> int:
    if configured and configured > 0:
        return configured
    return max(1, (os.cpu_count() or 4) - 2)


def kill_tree(pid: int) -> None:
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    procs = parent.children(recursive=True) + [parent]
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=5)


def lower_priority(pid: int) -> None:
    try:
        p = psutil.Process(pid)
        if IS_WINDOWS:
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(10)
    except (psutil.Error, OSError):
        pass


Cancelled = JobCancelled  # cancellation surfaces as the pipeline's JobCancelled


def run_ffmpeg(
    ffmpeg: str,
    args: list[str],
    *,
    cwd: Path | None = None,
    duration: float | None = None,
    on_progress: Callable[[float], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    log_path: Path | None = None,
    loglevel: str = "warning",
    timeout: float | None = None,
) -> str:
    """Run ffmpeg with ``args`` (inputs/filters/outputs). Returns the stderr text.

    ``duration`` (seconds of output) enables progress callbacks in [0, 1].
    Raises :class:`Cancelled` if ``cancel_check`` returns True, or
    :class:`FFmpegError` on failure.
    """
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", loglevel,
           "-progress", "pipe:1", "-nostats", *args]
    if log_path is None:
        import tempfile

        fd, tmp = tempfile.mkstemp(prefix="rf_ffmpeg_", suffix=".log")
        os.close(fd)
        log_path = Path(tmp)
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    start_offset = log_path.stat().st_size if log_path.exists() else 0
    with open(log_path, "a", encoding="utf-8", errors="replace") as lf:
        lf.write(f"\n$ {' '.join(_quote(a) for a in cmd)}\n")
        lf.flush()
        kwargs = _popen_kwargs()
        if not IS_WINDOWS:
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE, stderr=lf,
                                    stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                    bufsize=1, **kwargs)
        except OSError as exc:
            raise ReelForgeError(f"Could not start FFmpeg: {exc}", code="ffmpeg_missing", status=503)
        lower_priority(proc.pid)

        lines: queue.Queue[str | None] = queue.Queue()

        def reader() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        started = time.monotonic()
        last_report = -1.0
        try:
            while True:
                if cancel_check and cancel_check():
                    kill_tree(proc.pid)
                    raise Cancelled()
                if timeout and time.monotonic() - started > timeout:
                    kill_tree(proc.pid)
                    raise FFmpegError(f"FFmpeg timed out after {int(timeout)} s.")
                try:
                    line = lines.get(timeout=0.25)
                except queue.Empty:
                    if proc.poll() is not None and not t.is_alive():
                        break
                    continue
                if line is None:
                    break
                if on_progress and duration and line.startswith(("out_time_us=", "out_time_ms=")):
                    try:
                        us = int(line.split("=", 1)[1].strip())
                    except ValueError:
                        continue
                    frac = max(0.0, min(1.0, us / 1_000_000 / duration))
                    if frac - last_report >= 0.01:
                        last_report = frac
                        on_progress(frac)
            rc = proc.wait()
        except BaseException:
            if proc.poll() is None:
                kill_tree(proc.pid)
            raise
    stderr = _read_from(log_path, start_offset)
    if rc != 0:
        tail = "\n".join([ln for ln in stderr.splitlines() if ln.strip() and not ln.startswith("$ ")][-25:])
        last = tail.splitlines()[-1] if tail else f"exit code {rc}"
        code = "disk_full" if "No space left" in stderr else "ffmpeg_failed"
        raise FFmpegError(f"FFmpeg failed: {last}", code=code,
                          details={"returncode": rc, "stderr_tail": tail, "log": str(log_path)})
    if on_progress and duration:
        on_progress(1.0)
    return stderr


def _read_from(path: Path, offset: int) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            f.seek(offset)
            return f.read()
    except OSError:
        return ""


def _quote(a: str) -> str:
    return f'"{a}"' if (" " in a or ";" in a) else a


def run_capture(cmd: list[str], *, cwd: Path | None = None, timeout: float = 600) -> subprocess.CompletedProcess:
    """Run a short helper command (ffprobe / analysis filters) and capture output."""
    try:
        return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, **_popen_kwargs())
    except subprocess.TimeoutExpired:
        raise FFmpegError(f"{Path(cmd[0]).name} timed out.")
    except OSError as exc:
        raise ReelForgeError(f"Could not start {cmd[0]}: {exc}", code="ffmpeg_missing", status=503)
