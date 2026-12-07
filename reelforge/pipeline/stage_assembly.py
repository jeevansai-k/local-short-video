"""Stage 9: FFmpeg assembly (cached segments → concat → final mix)."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from ..errors import ReelForgeError
from ..media.assemble import Assembler, EncodeSettings, LogoSpec, MusicSpec, SegmentSpec
from ..media.audio import BUILTIN_TRACKS, generate_builtin_track
from ..media.probe import media_duration
from ..security import safe_join
from ..util.ids import fingerprint
from .common import StageResult, scene_file
from .context import RunContext
from .stage_visuals import motion_plan


def _file_sig(p: Path) -> list:
    try:
        st = p.stat()
        return [p.name, st.st_size, int(st.st_mtime)]
    except OSError:
        return [p.name, None, None]


def resolve_music(ctx: RunContext) -> MusicSpec | None:
    m = ctx.brief.music
    if not m.enabled or not m.track:
        return None
    if m.track.startswith("builtin:"):
        name = m.track.split(":", 1)[1]
        if name not in BUILTIN_TRACKS:
            ctx.warn(f"Unknown built-in track '{name}'; music skipped.")
            return None
        path = ctx.env.cache_path / "music" / f"{name}.wav"
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            generate_builtin_track(name, path)
    else:
        try:
            path = safe_join(ctx.paths.project_dir / "assets" / "music", m.track)
        except ReelForgeError:
            ctx.warn(f"Music track '{m.track}' is not a valid file name; music skipped.")
            return None
        if not path.is_file():
            ctx.warn(f"Music track '{m.track}' was not found in assets/music; music skipped.")
            return None
    return MusicSpec(path=path, volume_db=m.volume_db, ducking=m.ducking, fade_in=m.fade_in_s, fade_out=m.fade_out_s)


def resolve_logo(ctx: RunContext) -> LogoSpec | None:
    b = ctx.project_cfg.brand
    if not b.logo_enabled:
        return None
    try:
        path = safe_join(ctx.paths.project_dir / "assets", b.logo_file)
    except ReelForgeError:
        return None
    if not path.is_file():
        ctx.warn(f"Logo file assets/{b.logo_file} not found; logo skipped.")
        return None
    return LogoSpec(path=path, position=b.position, opacity=b.opacity, scale=b.scale)


def encode_settings(ctx: RunContext) -> EncodeSettings:
    choice = ctx.encoder_choice(announce=True)
    return EncodeSettings(choice=choice, preset=ctx.app.x264_preset, crf=ctx.app.crf, threads=ctx.app.ffmpeg_threads,
                          fps=ctx.fps, audio_bitrate=f"{ctx.app.audio_bitrate_kbps}k",
                          loudness_lufs=ctx.app.loudness_lufs, true_peak=ctx.app.true_peak_db)


def run_assembly(ctx: RunContext) -> StageResult:
    script = ctx.script()
    tl = ctx.store.read_timeline(ctx.story_id)
    if tl is None:
        raise ReelForgeError("Scene timing is missing; run the timing stage first.")
    info = ctx.ffmpeg()
    w, h = ctx.out_size
    fps = ctx.fps
    enc = encode_settings(ctx)
    asm = Assembler(info, ctx.paths.root, w, h, enc, cancel_check=ctx.cancel_requested,
                    log_path=ctx.paths.logs / "ffmpeg_assembly.log")

    clips, _ = motion_plan(ctx)
    clip_fp = {}
    for it in clips:
        st = ctx.item("motion", it.scene.id)
        cpath = ctx.paths.clips / scene_file(it.index, "mp4")
        if st and st.status == "done" and st.fingerprint == it.fingerprint and cpath.is_file():
            clip_fp[it.scene.id] = (cpath, it.fingerprint)

    specs: list[SegmentSpec] = []
    for i, (scene, ts) in enumerate(zip(script.scenes, tl.scenes, strict=False), start=1):
        f0 = round(ts.start * fps)
        f1 = round(ts.end * fps)
        frames = max(1, f1 - f0)
        move = "static" if ctx.brief.motion_mode == "static" else scene.camera_move
        if scene.id in clip_fp:
            cpath, cfp = clip_fp[scene.id]
            dur = media_duration(info.ffprobe, cpath)
            fp = fingerprint(["clip", cfp, frames, w, h, fps, dur])
            specs.append(SegmentSpec(i, scene.id, "clip", cpath, frames, move, clip_duration=dur, fingerprint=fp))
        else:
            img = ctx.paths.images / scene_file(i, "png")
            if not img.is_file():
                raise ReelForgeError(f"Keyframe for scene {i} is missing; run the keyframes stage first.")
            key = ctx.item("keyframes", scene.id)
            fp = fingerprint(["still", key.fingerprint if key else _file_sig(img), frames, w, h, fps, move])
            specs.append(SegmentSpec(i, scene.id, "still", img, frames, move, fingerprint=fp))

    music = resolve_music(ctx)
    logo = resolve_logo(ctx)
    cap = ctx.brief.captions
    ass = ctx.paths.subtitles / "captions.ass"
    has_overlays = any(s.on_screen_text and s.on_screen_text.strip() for s in script.scenes)
    use_ass = (cap.enabled or has_overlays) and ass.is_file()
    if use_ass and not info.has_libass:
        ctx.warn("This FFmpeg build has no libass, so captions and on-screen text cannot be burned in. Captions are still exported as SRT.")
        use_ass = False
    fonts_dir = ctx.paths.project_dir / "assets" / "fonts"
    has_fonts = fonts_dir.is_dir() and any(fonts_dir.glob("*.[ot]tf"))
    narration = ctx.paths.audio / "narration.wav"
    final_fp = fingerprint({
        "segments": [s.fingerprint for s in specs], "narration": _file_sig(narration),
        "ass": hashlib.sha256(ass.read_bytes()).hexdigest() if use_ass else None, "fonts": has_fonts,
        "music": [str(music.path), music.volume_db, music.ducking, music.fade_in, music.fade_out] if music else None,
        "logo": [_file_sig(logo.path), logo.position, logo.opacity, logo.scale] if logo else None,
        "enc": [enc.choice.codec, enc.preset, enc.crf, enc.fps, enc.audio_bitrate, enc.loudness_lufs, enc.true_peak], "size": [w, h], "duration": tl.total_duration,
    })
    out = ctx.paths.final / "reel.mp4"
    prev = ctx.state().stages.get("assembly")
    if out.is_file() and prev and prev.fingerprint == final_fp and not ctx.plan.get("force_assembly"):
        ctx.progress(1.0, "Final video is up to date")
        return StageResult(message="Final video is up to date", fingerprint=final_fp)

    t0 = time.monotonic()
    total_frames = sum(s.frames for s in specs) or 1
    done_frames = 0
    reused = 0
    seg_paths = []
    for s in specs:
        ctx.checkpoint()
        base = done_frames / total_frames
        ctx.progress(0.55 * base, f"Scene {s.index}/{len(specs)}: rendering {s.kind} segment")
        p, cached = asm.render_segment(
            s, on_progress=lambda f, s=s, base=base: ctx.progress(0.55 * (base + f * s.frames / total_frames),
                                                                  f"Scene {s.index}/{len(specs)}: {s.kind} segment"))
        reused += int(cached)
        seg_paths.append(p)
        done_frames += s.frames
    ctx.progress(0.56, "Joining segments")
    concat = asm.concat(seg_paths)
    ctx.progress(0.6, "Final mix: captions, music, loudness, encoding")
    asm.final(video=concat, narration=narration, out=out, duration=tl.total_duration,
              ass_file=ass if use_ass else None, fonts_dir=fonts_dir if has_fonts else None, music=music, logo=logo,
              on_progress=lambda f: ctx.progress(0.6 + 0.4 * f, "Encoding final video"))
    elapsed = time.monotonic() - t0
    ctx.estimator.record("assembly_per_second", elapsed / max(1.0, tl.total_duration))

    def reset_final(st) -> None:
        st.approvals.pop("final", None)
        st.outputs["video"] = "final/reel.mp4"
    ctx.update_state(reset_final)
    size_mb = out.stat().st_size / 1024 / 1024
    return StageResult(message=f"{w}x{h}, {tl.total_duration:.1f}s, {size_mb:.1f} MB ({reused} cached segments, "
                               f"{elapsed:.0f}s, {enc.choice.label})", backend=enc.choice.label, model=enc.choice.encoder,
                       fingerprint=final_fp)
