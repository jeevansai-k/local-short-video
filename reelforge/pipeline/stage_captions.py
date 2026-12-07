"""Stage 8: captions (SRT, VTT, ASS) from script timing or faster-whisper alignment."""

from __future__ import annotations

from ..backends.align_whisper import map_timings
from ..media.captions import build_chunks, estimate_word_timings, to_ass, to_srt, to_vtt
from ..schemas.state import WordTiming
from ..util.atomic import atomic_write_text
from ..util.ids import fingerprint
from ..util.text import normalize_ws, words
from .common import StageResult
from .context import RunContext


def run_captions(ctx: RunContext) -> StageResult:
    script = ctx.script()
    tl = ctx.store.read_timeline(ctx.story_id)
    if tl is None:
        from ..errors import ReelForgeError

        raise ReelForgeError("Scene timing is missing; run the timing stage first.")
    aligner = ctx.factory.aligner()
    source = tl.word_timing_source
    n = len(tl.scenes)
    if aligner is not None:
        with ctx.runtime.exclusive("captions", aligner):
            for k, (scene, ts) in enumerate(zip(script.scenes, tl.scenes, strict=False)):
                ctx.checkpoint()
                ctx.progress(k / n, f"Aligning scene {k + 1}/{n}")
                recognized = aligner.transcribe_words(ctx.paths.root / ts.audio_file, ctx.brief.language,
                                                      cancel=ctx.cancel_requested)
                ts.words = map_timings(words(scene.narration), recognized, ts.start, ts.start + ts.audio_duration)
        source = "whisper"
        tl.word_timing_source = "whisper"
        ctx.store.write_timeline(ctx.story_id, tl)

    all_words: list[WordTiming] = []
    for scene, ts in zip(script.scenes, tl.scenes, strict=False):
        caption = scene.caption_source
        if normalize_ws(caption) != normalize_ws(scene.narration) or not ts.words:
            all_words += estimate_word_timings(caption, ts.start, ts.start + ts.audio_duration)
        else:
            all_words += ts.words
    cap = ctx.brief.captions
    chunks = build_chunks(all_words, max_words=cap.max_words)
    w, h = ctx.out_size
    overlays = [(ts.start, ts.end, scene.on_screen_text) for scene, ts in
                zip(script.scenes, tl.scenes, strict=False) if scene.on_screen_text]
    ass = to_ass(chunks, cap, w, h, overlays=overlays)
    ctx.paths.subtitles.mkdir(parents=True, exist_ok=True)
    atomic_write_text(ctx.paths.subtitles / "captions.srt", to_srt(chunks, cap.uppercase))
    atomic_write_text(ctx.paths.subtitles / "captions.vtt", to_vtt(chunks, cap.uppercase))
    atomic_write_text(ctx.paths.subtitles / "captions.ass", ass)
    ctx.progress(1.0, f"{len(chunks)} caption blocks")
    return StageResult(message=f"{len(chunks)} caption blocks (timing: {source})"
                       + ("" if cap.enabled else "; burn-in disabled"),
                       backend=aligner.name if aligner else "script", fingerprint=fingerprint(ass))
