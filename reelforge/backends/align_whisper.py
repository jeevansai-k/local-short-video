"""Optional caption alignment with faster-whisper (local model folder only).

Whisper's word timestamps are mapped back onto the script words, so captions
always use the script's spelling while following the real speech timing.
"""

from __future__ import annotations

import difflib
import gc
import re
from pathlib import Path

from ..errors import JobCancelled, ModelNotConfigured, ReelForgeError
from ..schemas.state import WordTiming
from .base import AlignBackend, CancelFn, _never


class FasterWhisperAligner(AlignBackend):
    engine = "inproc"
    name = "faster_whisper"
    heavy = True

    def __init__(self, model_path: str, *, device: str = "cpu", compute_type: str = "int8", beam_size: int = 5,
                 vad_filter: bool = False) -> None:
        self.beam_size = beam_size
        self.vad_filter = vad_filter
        self.model_path = Path(model_path).expanduser() if model_path else None
        self.device = device
        self.compute_type = compute_type
        self._model = None

    def model_label(self) -> str:
        return self.model_path.name if self.model_path else "(whisper model not set)"

    def check(self) -> None:
        if not self.model_path or not (self.model_path / "model.bin").is_file():
            raise ModelNotConfigured("faster-whisper model folder is not set (it must contain model.bin).",
                                     advice=["Point Models → Stage assignment → Captions at a faster-whisper folder, "
                                             "or switch captions to 'Script timing'."])
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            raise ModelNotConfigured("faster-whisper is not installed.",
                                     advice=["Run: pip install faster-whisper"])

    def load(self) -> None:
        if self._model is not None:
            return
        self.check()
        from faster_whisper import WhisperModel

        try:
            self._model = WhisperModel(str(self.model_path), device=self.device, compute_type=self.compute_type,
                                       local_files_only=True)
        except Exception as exc:
            raise ReelForgeError(f"Could not load faster-whisper: {exc}", code="align_failed")

    def unload(self) -> None:
        self._model = None
        gc.collect()

    def vram_estimate_gb(self) -> float | None:
        return 1.0 if self.device == "cuda" else 0.0

    def transcribe_words(self, audio_path: Path, language: str = "en",
                         cancel: CancelFn = _never) -> list[tuple[str, float, float]]:
        if self._model is None:
            self.load()
        lang = (language or "en").split("-")[0]
        if lang == "other":
            lang = None
        segments, _info = self._model.transcribe(str(audio_path), language=lang, word_timestamps=True,
                                                 beam_size=self.beam_size, vad_filter=self.vad_filter)
        out: list[tuple[str, float, float]] = []
        for seg in segments:
            if cancel():
                raise JobCancelled()
            for w in seg.words or []:
                out.append((w.word.strip(), float(w.start), float(w.end)))
        return out


def _norm(token: str) -> str:
    return re.sub(r"[^\w]", "", token.lower())


def map_timings(script_words: list[str], recognized: list[tuple[str, float, float]], start: float,
                end: float) -> list[WordTiming]:
    """Give every script word a timing using matched recognized words; unmatched
    words are interpolated between their matched neighbours."""
    n = len(script_words)
    if n == 0:
        return []
    times: list[tuple[float, float] | None] = [None] * n
    a = [_norm(w) for w in script_words]
    b = [_norm(w[0]) for w in recognized]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for block in sm.get_matching_blocks():
        for k in range(block.size):
            _, s, e = recognized[block.b + k]
            times[block.a + k] = (start + s, start + e)
    # interpolate gaps
    i = 0
    while i < n:
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < n and times[j] is None:
            j += 1
        left = times[i - 1][1] if i > 0 and times[i - 1] else start
        right = times[j][0] if j < n and times[j] else end
        span = max(0.05, right - left)
        step = span / (j - i)
        for k in range(i, j):
            times[k] = (left + (k - i) * step, left + (k - i + 1) * step)
        i = j
    out = []
    for w, t in zip(script_words, times, strict=True):
        s, e = t  # type: ignore[misc]
        out.append(WordTiming(w=w, start=round(max(start, s), 3), end=round(max(s + 0.03, e), 3)))
    return out
