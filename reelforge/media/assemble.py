"""Final video assembly with FFmpeg.

1. One cached segment per scene (Ken Burns still, or a conformed AI clip).
2. Concat demuxer joins the segments without re-encoding.
3. Final pass: burn captions (ASS), optional logo, narration + ducked music,
   loudness normalisation, H.264/AAC with +faststart.

FFmpeg runs with the story folder as working directory and relative paths, so
Windows drive letters never appear inside filtergraph strings.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import encoders as enc_mod
from .encoders import EncoderChoice
from .ffmpeg import FFmpegInfo, default_threads, run_ffmpeg
from .kenburns import still_filter

CPU_H264 = EncoderChoice("libx264", "h264", "cpu", False, "CPU [libx264]", "default", False)


@dataclass
class EncodeSettings:
    choice: EncoderChoice = CPU_H264
    preset: str = "medium"
    crf: int = 20
    threads: int = 0
    fps: int = 30
    audio_bitrate: str = "192k"
    loudness_lufs: float = -14.0
    true_peak: float = -1.5

    @property
    def encoder(self) -> str:
        return self.choice.encoder


@dataclass
class SegmentSpec:
    index: int
    scene_id: str
    kind: str  # "still" | "clip"
    source: Path
    frames: int
    move: str = "zoom_in"
    clip_duration: float | None = None
    fingerprint: str = ""
    intensity: float = 0.12


@dataclass
class LogoSpec:
    path: Path
    position: str = "top_right"
    opacity: float = 0.85
    scale: float = 0.16


@dataclass
class MusicSpec:
    path: Path
    volume_db: float = -20.0
    ducking: bool = True
    fade_in: float = 1.0
    fade_out: float = 2.0


def _rel(root: Path, p: Path) -> str:
    p = Path(p)
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(p.resolve())


def segment_args(root: Path, spec: SegmentSpec, out: Path, width: int, height: int, fps: int,
                 threads: int, choice: EncoderChoice = CPU_H264) -> list[str]:
    src = _rel(root, spec.source)
    tail = enc_mod.filter_tail(choice)
    common_out = ["-frames:v", str(spec.frames), "-r", str(fps),
                  *enc_mod.video_args(choice, crf=16, preset="veryfast", intermediate=True),
                  "-video_track_timescale", "15360", "-an", "-threads", str(threads), _rel(root, out)]
    pre = enc_mod.pre_input_args(choice)
    if spec.kind == "still":
        vf = still_filter(spec.move, spec.frames, width, height, fps, intensity=spec.intensity)
        graph = f"[0:v]{vf}" + ("" if choice.api != "vaapi" else f",{tail}") + "[v]"
        return [*pre, "-i", src, "-filter_complex", graph, "-map", "[v]", *common_out]
    # AI clip: cover-scale, then stretch or ping-pong loop to fill the scene
    target = spec.frames / fps
    clip_d = max(0.04, spec.clip_duration or target)
    cover = (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
             f"crop={width}:{height},setsar=1")
    stretch = target / clip_d
    if stretch <= 1.0:
        graph = f"[0:v]{cover},fps={fps},{tail}[v]"
    elif stretch <= 1.3:
        graph = f"[0:v]setpts={stretch:.4f}*PTS,{cover},fps={fps},{tail}[v]"
    else:
        cf = max(1, round(clip_d * fps))
        period = 2 * cf
        loops = math.ceil(spec.frames / period)
        graph = (f"[0:v]fps={fps},{cover},split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1:a=0,"
                 f"loop=loop={loops}:size={period}:start=0,setpts=N/({fps}*TB),{tail}[v]")
    return [*pre, "-i", src, "-filter_complex", graph, "-map", "[v]", *common_out]


def concat_args(list_file_rel: str, out_rel: str) -> list[str]:
    return ["-f", "concat", "-safe", "0", "-i", list_file_rel, "-c", "copy", "-movflags", "+faststart", out_rel]


def video_codec_args(enc: EncodeSettings) -> list[str]:
    return [*enc_mod.video_args(enc.choice, crf=enc.crf, preset=enc.preset), "-r", str(enc.fps),
            "-g", str(enc.fps * 2)]


def final_args(
    root: Path,
    *,
    video: Path,
    narration: Path,
    out: Path,
    duration: float,
    width: int,
    height: int,
    enc: EncodeSettings,
    ass_file: Path | None = None,
    fonts_dir: Path | None = None,
    music: MusicSpec | None = None,
    logo: LogoSpec | None = None,
) -> list[str]:
    d = f"{duration:.3f}"
    args = [*enc_mod.pre_input_args(enc.choice), "-i", _rel(root, video), "-i", _rel(root, narration)]
    idx = 2
    music_idx = logo_idx = None
    if music:
        args += ["-stream_loop", "-1", "-i", _rel(root, music.path)]
        music_idx = idx
        idx += 1
    if logo:
        args += ["-i", _rel(root, logo.path)]
        logo_idx = idx
        idx += 1

    parts: list[str] = []
    vlabel = "[0:v]"
    vchain = ["setpts=PTS-STARTPTS"]
    if ass_file is not None:
        sub = f"subtitles=filename={_rel(root, ass_file)}"
        if fonts_dir is not None:
            sub += f":fontsdir={_rel(root, fonts_dir)}"
        vchain.append(sub)
    parts.append(f"{vlabel}{','.join(vchain)}[vs]")
    vcur = "[vs]"
    if logo is not None and logo_idx is not None:
        lw = max(16, int(width * logo.scale))
        mx, my = int(width * 0.05), int(height * 0.04)
        pos = {
            "top_right": (f"W-w-{mx}", f"{my}"),
            "top_left": (f"{mx}", f"{my}"),
            "bottom_right": (f"W-w-{mx}", f"H-h-{my}"),
            "bottom_left": (f"{mx}", f"H-h-{my}"),
        }.get(logo.position, (f"W-w-{mx}", f"{my}"))
        parts.append(f"[{logo_idx}:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={logo.opacity:.2f}[lg]")
        parts.append(f"{vcur}[lg]overlay={pos[0]}:{pos[1]}:format=auto[vl]")
        vcur = "[vl]"
    parts.append(f"{vcur}{enc_mod.filter_tail(enc.choice)}[vout]")

    loud = f"loudnorm=I={enc.loudness_lufs}:TP={enc.true_peak}:LRA=11"
    parts.append(f"[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad=whole_dur={d}[nar]")
    if music is not None and music_idx is not None:
        fo_start = max(0.0, duration - music.fade_out)
        mchain = (f"[{music_idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                  f"volume={music.volume_db:.1f}dB,atrim=0:{d},asetpts=PTS-STARTPTS")
        if music.fade_in > 0:
            mchain += f",afade=t=in:st=0:d={music.fade_in:.2f}"
        if music.fade_out > 0:
            mchain += f",afade=t=out:st={fo_start:.3f}:d={music.fade_out:.2f}"
        parts.append(mchain + "[mus]")
        if music.ducking:
            parts.append("[nar]asplit=2[nar_a][nar_sc]")
            parts.append("[mus][nar_sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]")
            parts.append("[nar_a][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix]")
        else:
            parts.append("[nar][mus]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix]")
        parts.append(f"[mix]{loud},aresample=48000[aout]")
    else:
        parts.append(f"[nar]{loud},aresample=48000[aout]")

    args += ["-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
             *video_codec_args(enc),
             "-c:a", "aac", "-b:a", enc.audio_bitrate, "-ar", "48000", "-ac", "2",
             "-movflags", "+faststart", "-t", d, "-threads", str(default_threads(enc.threads)),
             _rel(root, out)]
    return args


class Assembler:
    def __init__(self, info: FFmpegInfo, root: Path, width: int, height: int, enc: EncodeSettings,
                 *, cancel_check: Callable[[], bool] | None = None, log_path: Path | None = None) -> None:
        self.info = info
        self.root = Path(root)
        self.width = width
        self.height = height
        self.enc = enc
        self.cancel_check = cancel_check
        self.log_path = log_path or (self.root / "logs" / "ffmpeg_assembly.log")
        self.seg_dir = self.root / "temp" / "segments"

    def segment_path(self, spec: SegmentSpec) -> Path:
        # the encoder is part of the name: segments from different encoders are never concatenated together
        return self.seg_dir / f"seg_{spec.index:02d}_{spec.fingerprint[:12] or 'x'}_{self.enc.choice.tag}.mp4"

    def render_segment(self, spec: SegmentSpec, on_progress: Callable[[float], None] | None = None) -> tuple[Path, bool]:
        """Returns (path, reused_from_cache)."""
        out = self.segment_path(spec)
        if out.is_file() and out.stat().st_size > 1000:
            return out, True
        self.seg_dir.mkdir(parents=True, exist_ok=True)
        for old in self.seg_dir.glob(f"seg_{spec.index:02d}_*.mp4"):
            try:
                old.unlink()
            except OSError:
                pass
        tmp = out.with_name(out.stem + ".part.mp4")
        args = segment_args(self.root, spec, tmp, self.width, self.height, self.enc.fps,
                            default_threads(self.enc.threads), self.enc.choice)
        run_ffmpeg(self.info.ffmpeg, args, cwd=self.root, duration=spec.frames / self.enc.fps,
                   on_progress=on_progress, cancel_check=self.cancel_check, log_path=self.log_path)
        tmp.replace(out)
        return out, False

    def concat(self, segments: list[Path]) -> Path:
        list_file = self.root / "temp" / "concat.txt"
        list_file.write_text("".join(f"file '{p.relative_to(list_file.parent).as_posix()}'\n" for p in segments),
                             encoding="utf-8")
        out = self.root / "temp" / "video_concat.mp4"
        run_ffmpeg(self.info.ffmpeg, concat_args(_rel(self.root, list_file), _rel(self.root, out)),
                   cwd=self.root, cancel_check=self.cancel_check, log_path=self.log_path)
        return out

    def final(self, *, video: Path, narration: Path, out: Path, duration: float,
              ass_file: Path | None, fonts_dir: Path | None, music: MusicSpec | None, logo: LogoSpec | None,
              on_progress: Callable[[float], None] | None = None) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".part.mp4")
        args = final_args(self.root, video=video, narration=narration, out=tmp, duration=duration,
                          width=self.width, height=self.height, enc=self.enc, ass_file=ass_file,
                          fonts_dir=fonts_dir, music=music, logo=logo)
        run_ffmpeg(self.info.ffmpeg, args, cwd=self.root, duration=duration, on_progress=on_progress,
                   cancel_check=self.cancel_check, log_path=self.log_path)
        tmp.replace(out)
        return out
