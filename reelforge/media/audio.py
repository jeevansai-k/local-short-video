"""WAV utilities, mock "speech" synthesis and built-in demo music.

Only the standard-library ``wave`` module and numpy are used, so this works
without any audio libraries installed.
"""

from __future__ import annotations

import math
import wave
import zlib
from pathlib import Path

import numpy as np

from ..util.text import count_syllables, trailing_pause_weight, words


def write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    """Write float samples in [-1, 1] (shape (n,) mono or (n, ch)) as 16-bit PCM."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.asarray(samples, dtype=np.float32)
    if data.ndim == 1:
        channels = 1
    else:
        channels = data.shape[1]
    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
    tmp = path.with_suffix(path.suffix + ".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(int(sample_rate))
        w.writeframes(pcm.tobytes())
    tmp.replace(path)


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """Read an integer PCM WAV as float32 mono samples."""
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        width = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        ints = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        ints = np.where(ints & 0x800000, ints - 0x1000000, ints)
        data = ints.astype(np.float32) / 8388608.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:  # pragma: no cover
        raise ValueError(f"Unsupported WAV sample width {width}")
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data.astype(np.float32), sr


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def resample(samples: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or len(samples) == 0:
        return samples.astype(np.float32)
    n_out = int(round(len(samples) * sr_to / sr_from))
    x_old = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def trim_silence(samples: np.ndarray, sr: int, threshold_db: float = -50.0, keep_s: float = 0.04) -> np.ndarray:
    """Trim leading/trailing silence (keeps a few ms so words are not clipped)."""
    if len(samples) == 0:
        return samples
    thr = 10 ** (threshold_db / 20.0)
    idx = np.where(np.abs(samples) > thr)[0]
    if len(idx) == 0:
        return samples
    keep = int(keep_s * sr)
    a = max(0, idx[0] - keep)
    b = min(len(samples), idx[-1] + keep)
    return samples[a:b]


def silence(seconds: float, sr: int) -> np.ndarray:
    return np.zeros(max(0, int(round(seconds * sr))), dtype=np.float32)


def concat_with_gaps(parts: list[np.ndarray], gaps: list[float], sr: int) -> np.ndarray:
    out: list[np.ndarray] = []
    for i, p in enumerate(parts):
        out.append(p.astype(np.float32))
        if i < len(gaps) and gaps[i] > 0:
            out.append(silence(gaps[i], sr))
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def normalize_peak(samples: np.ndarray, peak_db: float = -1.0) -> np.ndarray:
    m = float(np.max(np.abs(samples))) if len(samples) else 0.0
    if m <= 1e-6:
        return samples
    target = 10 ** (peak_db / 20.0)
    return (samples * (target / m)).astype(np.float32)


# --------------------------------------------------------------- mock speech
MOCK_VOICES: dict[str, dict[str, float]] = {
    "mock_narrator": {"pitch": 150.0, "rate": 2.6},
    "mock_deep": {"pitch": 105.0, "rate": 2.4},
    "mock_bright": {"pitch": 215.0, "rate": 2.8},
}


def mock_speech(text: str, voice: str = "mock_narrator", speed: float = 1.0,
                sr: int = 24000) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """Generate soft "speech-like" tone bursts, one per word, with exact word timings.

    Each word lasts ~0.17 s per syllable (adjusted by speed); punctuation adds pauses.
    The pitch contour rises and falls a little so it sounds like a voice cadence.
    """
    cfg = MOCK_VOICES.get(voice, MOCK_VOICES["mock_narrator"])
    base_pitch = cfg["pitch"]
    syll_s = 0.16 * (2.6 / cfg["rate"]) / max(0.5, speed)
    gap_s = 0.055 / max(0.5, speed)
    pause_unit = 0.16 / max(0.5, speed)
    chunks: list[np.ndarray] = []
    timings: list[tuple[str, float, float]] = []
    t = 0.0
    rng = np.random.default_rng(zlib.crc32(text.encode("utf-8")))
    ws = words(text)
    for i, w in enumerate(ws):
        dur = max(0.12, count_syllables(w) * syll_s)
        n = int(dur * sr)
        tt = np.arange(n) / sr
        phase_pos = i / max(1, len(ws) - 1)
        pitch = base_pitch * (1.0 + 0.12 * math.sin(phase_pos * math.pi * 3) + rng.uniform(-0.04, 0.04))
        vibrato = 1.0 + 0.015 * np.sin(2 * np.pi * 5.5 * tt)
        tone = (0.55 * np.sin(2 * np.pi * pitch * vibrato * tt)
                + 0.25 * np.sin(2 * np.pi * 2 * pitch * tt)
                + 0.12 * np.sin(2 * np.pi * 3 * pitch * tt))
        # syllable amplitude modulation + smooth attack/decay envelope
        syl = max(1, count_syllables(w))
        am = 0.65 + 0.35 * np.abs(np.sin(np.pi * syl * tt / dur))
        env = np.minimum(1.0, np.minimum(tt / 0.02, (dur - tt) / 0.04))
        burst = (0.22 * tone * am * np.clip(env, 0, 1)).astype(np.float32)
        timings.append((w, round(t, 3), round(t + dur, 3)))
        chunks.append(burst)
        t += dur
        pause = gap_s + pause_unit * trailing_pause_weight(w)
        if i < len(ws) - 1:
            chunks.append(silence(pause, sr))
            t += len(chunks[-1]) / sr
    samples = np.concatenate(chunks) if chunks else silence(0.5, sr)
    return samples.astype(np.float32), timings


# ----------------------------------------------------------- built-in music
BUILTIN_TRACKS: dict[str, dict] = {
    "ambient_pad": {"label": "Ambient pad (calm)", "chords": [[220.0, 277.2, 329.6], [196.0, 246.9, 293.7],
                                                             [174.6, 220.0, 261.6], [196.0, 246.9, 329.6]],
                    "pulse": 0.0, "bright": 0.4},
    "dark_drone": {"label": "Dark drone (horror)", "chords": [[55.0, 82.4, 103.8], [51.9, 77.8, 98.0],
                                                             [55.0, 82.4, 110.0], [49.0, 73.4, 92.5]],
                   "pulse": 0.0, "bright": 0.15},
    "uplift": {"label": "Uplift (motivation)", "chords": [[261.6, 329.6, 392.0], [293.7, 349.2, 440.0],
                                                         [220.0, 261.6, 329.6], [349.2, 440.0, 523.3]],
               "pulse": 2.0, "bright": 0.6},
}


def generate_builtin_track(name: str, path: Path, duration: float = 48.0, sr: int = 44100) -> Path:
    """Synthesize a royalty-free ambient loop (no samples, no downloads)."""
    spec = BUILTIN_TRACKS.get(name, BUILTIN_TRACKS["ambient_pad"])
    n = int(duration * sr)
    t = np.arange(n) / sr
    chords = spec["chords"]
    seg = duration / len(chords)
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    for ci, chord in enumerate(chords):
        a = int(ci * seg * sr)
        b = int(min(n, (ci + 1) * seg * sr + 1.5 * sr))  # overlap for crossfade
        tt = t[a:b] - t[a]
        length = tt[-1] if len(tt) else 1.0
        env = np.minimum(1.0, np.minimum(tt / 1.5, (length - tt) / 1.5)).clip(0, 1)
        for k, f in enumerate(chord):
            detune = 1.0 + 0.002 * (k - 1)
            voice = np.sin(2 * np.pi * f * detune * tt) + spec["bright"] * 0.3 * np.sin(2 * np.pi * 2 * f * tt)
            pan = 0.35 + 0.3 * k / max(1, len(chord) - 1)
            left[a:b] += voice * env * (1 - pan)
            right[a:b] += voice * env * pan
    lfo = 0.8 + 0.2 * np.sin(2 * np.pi * 0.07 * t)
    left *= lfo
    right *= lfo
    if spec["pulse"]:
        beat = 0.5 + 0.5 * np.sin(2 * np.pi * spec["pulse"] * t) ** 8
        sub = np.sin(2 * np.pi * chords[0][0] / 2 * t) * beat * 0.4
        left += sub
        right += sub
    # gentle fade at the loop boundaries
    edge = int(1.0 * sr)
    fade = np.ones(n)
    fade[:edge] = np.linspace(0, 1, edge)
    fade[-edge:] = np.linspace(1, 0, edge)
    stereo = np.stack([left * fade, right * fade], axis=1)
    stereo = stereo / (np.max(np.abs(stereo)) + 1e-9) * 0.5
    write_wav(path, stereo.astype(np.float32), sr)
    return path
