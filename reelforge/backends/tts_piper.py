"""Piper TTS via its command-line interface (CPU, lightweight).

Voice files: ``<voice>.onnx`` + ``<voice>.onnx.json`` (e.g. en_US-lessac-medium).
The CLI is called as ``piper --model X.onnx --output_file out.wav --length_scale S``
with the text on stdin, which works with both the classic and the newer Piper.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..errors import ModelNotConfigured, ReelForgeError
from ..media.audio import read_wav
from ..media.ffmpeg import _popen_kwargs
from .base import CancelFn, TTSBackend, TTSResult, Voice, _never


class PiperTTS(TTSBackend):
    engine = "inproc"
    name = "piper"
    heavy = False

    def __init__(self, model_path: str, *, binary: str = "piper", use_gpu: bool = False) -> None:
        self.model_path = Path(model_path).expanduser() if model_path else None
        self.binary = binary or "piper"
        self.use_gpu = use_gpu

    def model_label(self) -> str:
        return self.model_path.stem if self.model_path else "(piper voice not set)"

    def _command(self) -> list[str]:
        found = shutil.which(self.binary) or (self.binary if Path(self.binary).is_file() else None)
        if found:
            return [found]
        try:
            import piper  # noqa: F401

            return [sys.executable, "-m", "piper"]
        except ImportError:
            raise ModelNotConfigured("Piper is not installed.",
                                     advice=["Run: pip install piper-tts  (or set the Piper binary path in Models → Stage assignment)."])

    def _config(self) -> dict:
        if not self.model_path:
            return {}
        cfg = self.model_path.with_suffix(self.model_path.suffix + ".json")
        if cfg.is_file():
            try:
                return json.loads(cfg.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return {}
        return {}

    def check(self) -> None:
        if not self.model_path or not self.model_path.is_file():
            raise ModelNotConfigured("Piper voice (.onnx) is not set or does not exist.")
        if not self.model_path.with_suffix(self.model_path.suffix + ".json").is_file():
            raise ModelNotConfigured(f"Missing {self.model_path.name}.json next to the Piper voice.",
                                     code="model_missing")
        self._command()

    def voices(self) -> list[Voice]:
        if not self.model_path:
            return []
        cfg = self._config()
        lang = (cfg.get("language") or {}).get("code") or (cfg.get("espeak") or {}).get("voice", "")
        return [Voice(id=self.model_path.stem, name=self.model_path.stem, language=str(lang).replace("_", "-").lower())]

    def default_voice(self, language: str = "en") -> str:
        return self.model_path.stem if self.model_path else ""

    def synthesize(self, text: str, *, voice: str, speed: float = 1.0, language: str = "en",
                   cancel: CancelFn = _never) -> TTSResult:
        self.check()
        with tempfile.TemporaryDirectory(prefix="rf_piper_") as td:
            out = Path(td) / "out.wav"
            cmd = [*self._command(), "--model", str(self.model_path), "--output_file", str(out),
                   "--length_scale", f"{1.0 / max(0.5, speed):.3f}"]
            if self.use_gpu:
                cmd.append("--cuda")
            try:
                proc = subprocess.run(cmd, input=text, capture_output=True, text=True, encoding="utf-8",
                                      timeout=600, **_popen_kwargs())
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ReelForgeError(f"Piper could not run: {exc}", code="tts_failed")
            if proc.returncode != 0 or not out.is_file():
                raise ReelForgeError(f"Piper failed: {(proc.stderr or proc.stdout).strip()[-400:]}", code="tts_failed")
            samples, sr = read_wav(out)
        return TTSResult(samples=samples, sample_rate=sr)
