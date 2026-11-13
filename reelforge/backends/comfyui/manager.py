"""Optional "managed ComfyUI": ReelForge starts ComfyUI with the user's command
when a stage needs it and stops it afterwards, guaranteeing that all of its
VRAM is returned before the next heavy model loads."""

from __future__ import annotations

import logging
import shlex
import subprocess
import sys
import time
from pathlib import Path

from ...errors import BackendUnavailable
from ...media.ffmpeg import kill_tree
from .client import ComfyUIClient

log = logging.getLogger(__name__)


class ComfyUIProcess:
    def __init__(self, client: ComfyUIClient, command: str, cwd: str = "", start_timeout_s: int = 240,
                 log_path: Path | None = None) -> None:
        self.client = client
        self.command = command.strip()
        self.cwd = cwd.strip() or None
        self.start_timeout_s = start_timeout_s
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None

    @property
    def started_by_us(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ensure_running(self, on_status=None) -> None:
        if self.client.reachable():
            return
        if not self.command:
            raise BackendUnavailable("ComfyUI is not running and no launch command is configured.",
                                     code="comfyui_unreachable")
        if self.cwd and not Path(self.cwd).is_dir():
            raise BackendUnavailable(f"ComfyUI folder '{self.cwd}' does not exist.", code="comfyui_unreachable")
        args: str | list[str] = self.command if sys.platform.startswith("win") else shlex.split(self.command)
        logf = open(self.log_path, "a", encoding="utf-8") if self.log_path else subprocess.DEVNULL  # noqa: SIM115
        kwargs = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {"start_new_session": True}
        log.info("Starting ComfyUI: %s", self.command)
        try:
            self.proc = subprocess.Popen(args, cwd=self.cwd, stdout=logf, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, **kwargs)
        except OSError as exc:
            raise BackendUnavailable(f"Could not start ComfyUI: {exc}", code="comfyui_unreachable")
        deadline = time.monotonic() + self.start_timeout_s
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise BackendUnavailable(f"ComfyUI exited during start-up (code {self.proc.returncode}). "
                                         "Check data/logs/comfyui.log.", code="comfyui_unreachable")
            if self.client.reachable():
                return
            if on_status:
                on_status(f"Starting ComfyUI… {int(time.monotonic() - (deadline - self.start_timeout_s))}s")
            time.sleep(1.0)
        self.stop()
        raise BackendUnavailable("ComfyUI did not become ready in time.", code="comfyui_unreachable")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            log.info("Stopping managed ComfyUI (pid %s)", self.proc.pid)
            kill_tree(self.proc.pid)
        self.proc = None
