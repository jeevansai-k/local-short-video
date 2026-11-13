"""Stages 4-5: voiceover (per scene) and scene timing."""

from __future__ import annotations

import json
import time

from ..media.audio import concat_with_gaps, read_wav, resample, trim_silence, wav_duration, write_wav
from ..media.captions import estimate_word_timings
from ..runtime.oom import is_oom, oom_advice
from ..schemas.state import Timeline, TimelineScene, WordTiming
from ..util.atomic import atomic_write_json, read_json
from ..util.ids import fingerprint
from .common import StageResult, scene_file
from .context import RunContext

NARRATION_SR = 24000
TAIL_SECONDS = 0.6


def _voice_settings(ctx: RunContext, backend) -> tuple[str, float, str]:
    b = ctx.brief
    lang = b.language
    voice = b.voice.voice_id or ctx.sm.tts.default_voice
    known = {v.id for v in backend.voices()}
    if known and voice not in known:
        if voice and backend.engine != "mock":
            ctx.warn(f"Voice '{voice}' is not available in {backend.name}; using the default voice.")
        voice = backend.default_voice(lang)
    return voice, float(b.voice.speed), lang


def run_voiceover(ctx: RunContext) -> StageResult:
    script = ctx.script()
    backend = ctx.factory.tts()
    paths = ctx.paths
    paths.audio.mkdir(parents=True, exist_ok=True)
    gap = ctx.brief.scene_gap_s
    n = len(script.scenes)
    generated = 0
    with ctx.runtime.exclusive("voiceover", backend):
        voice, speed, lang = _voice_settings(ctx, backend)
        for attempt in range(2):
            generated_this_round = 0
            for i, scene in enumerate(script.scenes, start=1):
                ctx.checkpoint()
                wav = paths.audio / scene_file(i, "wav")
                side = paths.audio / scene_file(i, "json")
                fp = fingerprint({"text": scene.narration, "voice": voice, "speed": round(speed, 3), "lang": lang,
                                  "backend": backend.perf_key()})
                item = ctx.item("voiceover", scene.id)
                if (wav.is_file() and item and item.fingerprint == fp and item.status == "done"
                        and not ctx.is_forced("voiceover", scene.id)):
                    ctx.progress(i / n, f"Scene {i}/{n}: voice up to date")
                    continue
                ctx.progress((i - 1) / n, f"Scene {i}/{n}: speaking…")
                t0 = time.monotonic()
                try:
                    res = backend.synthesize(scene.narration, voice=voice, speed=speed, language=lang,
                                             cancel=ctx.cancel_requested)
                except Exception as exc:
                    if is_oom(exc):
                        from ..errors import OutOfMemory

                        raise OutOfMemory(f"Voiceover ran out of memory: {exc}", advice=oom_advice("voiceover"))
                    raise
                samples = res.samples
                if backend.engine != "mock":
                    samples = trim_silence(samples, res.sample_rate)
                write_wav(wav, samples, res.sample_rate)
                words = None
                if res.words:
                    words = [{"w": w, "start": s, "end": e} for (w, s, e) in res.words]
                atomic_write_json(side, {"words": words, "source": "tts" if words else "estimate",
                                         "sample_rate": res.sample_rate, "voice": voice})
                dur = len(samples) / float(res.sample_rate)
                ctx.set_item("voiceover", scene.id, status="done", fingerprint=fp, output=f"audio/{wav.name}",
                             duration_s=round(dur, 3), attempts=1, error=None)
                ctx.clear_forced("voiceover", scene.id)
                ctx.estimator.record("voiceover", time.monotonic() - t0)
                generated += 1
                generated_this_round += 1
                ctx.progress(i / n, f"Scene {i}/{n}: {dur:.1f}s of narration")
            # optional: fit the narration to the target duration by adjusting the speed once
            total = sum(wav_duration(paths.audio / scene_file(i, "wav")) for i in range(1, n + 1)) + gap * (n - 1)
            target = float(ctx.brief.target_duration_s)
            off = (total - target) / target if target else 0.0
            if attempt == 0 and ctx.brief.fit_to_duration and abs(off) > 0.15:
                new_speed = max(0.85, min(1.2, speed * total / target))
                if abs(new_speed - speed) > 0.02:
                    ctx.warn(f"Narration is {total:.1f}s for a {target:.0f}s target; re-speaking at speed "
                             f"{new_speed:.2f}.")
                    speed = new_speed
                    continue
            break

    # narration.wav = all scenes with gaps (always rebuilt; cheap)
    parts = []
    for i in range(1, n + 1):
        s, sr = read_wav(paths.audio / scene_file(i, "wav"))
        parts.append(resample(s, sr, NARRATION_SR))
    narration = concat_with_gaps(parts, [gap] * (n - 1), NARRATION_SR)
    write_wav(paths.audio / "narration.wav", narration, NARRATION_SR)
    ctx.progress(1.0, "Narration ready")
    total = len(narration) / NARRATION_SR
    return StageResult(message=f"{n} scenes, {total:.1f}s narration ({generated} generated, {n - generated} reused)",
                       backend=backend.name, model=backend.model_label(),
                       fingerprint=fingerprint([ctx.item("voiceover", s.id).fingerprint for s in script.scenes]
                                               + [gap]))


def run_timing(ctx: RunContext) -> StageResult:
    script = ctx.script()
    paths = ctx.paths
    gap = ctx.brief.scene_gap_s
    n = len(script.scenes)
    w, h = ctx.out_size
    t = 0.0
    scenes: list[TimelineScene] = []
    source = "tts"
    for i, scene in enumerate(script.scenes, start=1):
        wav = paths.audio / scene_file(i, "wav")
        dur = wav_duration(wav)
        side = read_json(paths.audio / scene_file(i, "json"), {}) or {}
        if side.get("words"):
            words = [WordTiming(w=x["w"], start=round(t + float(x["start"]), 3), end=round(t + float(x["end"]), 3))
                     for x in side["words"]]
        else:
            source = "estimate"
            words = estimate_word_timings(scene.narration, t, t + dur)
        gap_after = gap if i < n else TAIL_SECONDS
        scenes.append(TimelineScene(id=scene.id, index=i, start=round(t, 3), end=round(t + dur + gap_after, 3),
                                    audio_file=f"audio/{wav.name}", audio_duration=round(dur, 3),
                                    gap_after=gap_after, words=words))
        t += dur + gap_after
        ctx.progress(i / n)
    target = float(ctx.brief.target_duration_s)
    deviation = (t - target) / target * 100 if target else None
    tl = Timeline(total_duration=round(t, 3), width=w, height=h, fps=ctx.fps, sample_rate=NARRATION_SR,
                  target_duration=target, deviation_pct=round(deviation, 1) if deviation is not None else None,
                  word_timing_source=source if source == "tts" else "estimate", scenes=scenes)
    ctx.store.write_timeline(ctx.story_id, tl)
    if deviation is not None and abs(deviation) > 25:
        ctx.warn(f"The reel will be {t:.1f}s long ({deviation:+.0f}% vs. the {target:.0f}s target). "
                 "Edit the script or enable 'fit to duration'.")
    if t > 90:
        ctx.warn(f"The reel is {t:.0f}s long. Instagram Reels/TikTok/Shorts work best under 90 seconds.")
    return StageResult(message=f"Total {t:.1f}s ({n} scenes, word timing: {tl.word_timing_source})",
                       fingerprint=fingerprint(json.loads(tl.model_dump_json())))
