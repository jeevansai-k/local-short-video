"""Kokoro TTS via the ``kokoro-onnx`` package (ONNX Runtime, CPU by default = 0 VRAM).

Model files (not downloaded automatically):
  kokoro-v1.0.onnx  + voices-v1.0.bin   (from the kokoro-onnx GitHub release)
"""

from __future__ import annotations

import gc
import logging
from pathlib import Path

import numpy as np

from ..errors import ModelNotConfigured, ReelForgeError
from ..util.text import split_sentences
from .base import CancelFn, TTSBackend, TTSResult, Voice, _never

log = logging.getLogger(__name__)

# Kokoro voice-name prefix → (espeak language code, ReelForge language)
VOICE_LANG = {
    "a": ("en-us", "en"), "b": ("en-gb", "en-gb"), "e": ("es", "es"), "f": ("fr-fr", "fr"), "h": ("hi", "hi"),
    "i": ("it", "it"), "j": ("ja", "ja"), "p": ("pt-br", "pt-br"), "z": ("cmn", "zh"),
}
LANG_TO_KOKORO = {"en": "en-us", "en-gb": "en-gb", "es": "es", "fr": "fr-fr", "hi": "hi", "it": "it", "ja": "ja",
                  "pt-br": "pt-br", "zh": "cmn"}


class KokoroOnnxTTS(TTSBackend):
    engine = "inproc"
    name = "kokoro_onnx"
    heavy = True

    def __init__(self, model_path: str, voices_path: str, *, use_gpu: bool = False) -> None:
        self.model_path = Path(model_path).expanduser() if model_path else None
        self.voices_path = Path(voices_path).expanduser() if voices_path else None
        self.use_gpu = use_gpu
        self._kokoro = None
        self._voices: list[Voice] | None = None

    def model_label(self) -> str:
        return self.model_path.name if self.model_path else "(kokoro model not set)"

    def check(self) -> None:
        if not self.model_path or not self.model_path.is_file():
            raise ModelNotConfigured("Kokoro model file (kokoro-v1.0.onnx) is not set or does not exist.",
                                     advice=["Set the Kokoro .onnx file in Models → Stage assignment → Voiceover."])
        if not self.voices_path or not self.voices_path.is_file():
            raise ModelNotConfigured("Kokoro voices file (voices-v1.0.bin) is not set or does not exist.",
                                     advice=["Set the voices .bin file next to the model in Models → Stage assignment."])
        try:
            import kokoro_onnx  # noqa: F401
        except ImportError:
            raise ModelNotConfigured("The kokoro-onnx package is not installed.",
                                     advice=["Run: pip install -r requirements-optional.txt  (or pip install kokoro-onnx)"])

    def voices(self) -> list[Voice]:
        if self._voices is None:
            names: list[str] = []
            if self.voices_path and self.voices_path.is_file():
                try:
                    with np.load(self.voices_path, allow_pickle=False) as z:
                        names = sorted(z.files)
                except Exception as exc:  # pragma: no cover - unexpected voices format
                    log.warning("Could not read Kokoro voices file: %s", exc)
            self._voices = [
                Voice(id=n, name=n, language=VOICE_LANG.get(n[:1], ("", ""))[1],
                      gender={"f": "female", "m": "male"}.get(n[1:2], ""))
                for n in names
            ]
        return self._voices

    def load(self) -> None:
        if self._kokoro is not None:
            return
        self.check()
        from kokoro_onnx import Kokoro

        try:
            if self.use_gpu and hasattr(Kokoro, "from_session"):
                import onnxruntime as ort

                sess = ort.InferenceSession(str(self.model_path),
                                            providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
                self._kokoro = Kokoro.from_session(sess, str(self.voices_path))
            else:
                if self.use_gpu:
                    log.warning("This kokoro-onnx version cannot select the GPU; using the CPU.")
                self._kokoro = Kokoro(str(self.model_path), str(self.voices_path))
        except Exception as exc:
            raise ReelForgeError(f"Could not load Kokoro: {exc}", code="tts_failed")

    def unload(self) -> None:
        self._kokoro = None
        gc.collect()

    def ram_estimate_gb(self) -> float | None:
        return 0.8

    def vram_estimate_gb(self) -> float | None:
        return 0.6 if self.use_gpu else 0.0

    def synthesize(self, text: str, *, voice: str, speed: float = 1.0, language: str = "en",
                   cancel: CancelFn = _never) -> TTSResult:
        if self._kokoro is None:
            self.load()
        assert self._kokoro is not None
        if not voice:
            voice = self.default_voice(language)
        lang = VOICE_LANG.get(voice[:1], (None, None))[0] or LANG_TO_KOKORO.get(language, "en-us")
        chunks: list[np.ndarray] = []
        sr = 24000
        for sentence in split_sentences(text) or [text]:
            if cancel():
                from ..errors import JobCancelled

                raise JobCancelled()
            try:
                samples, sr = self._kokoro.create(sentence, voice=voice, speed=float(speed), lang=lang)
            except Exception as exc:
                raise ReelForgeError(f"Kokoro failed on '{sentence[:60]}': {exc}", code="tts_failed")
            chunks.append(np.asarray(samples, dtype=np.float32).reshape(-1))
            chunks.append(np.zeros(int(0.12 * sr), dtype=np.float32))
        audio = np.concatenate(chunks[:-1]) if len(chunks) > 1 else (chunks[0] if chunks else np.zeros(1))
        return TTSResult(samples=audio, sample_rate=int(sr))
