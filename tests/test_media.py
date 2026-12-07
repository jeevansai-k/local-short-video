from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from reelforge.media import audio, captions
from reelforge.media.assemble import (
    EncodeSettings,
    LogoSpec,
    MusicSpec,
    SegmentSpec,
    final_args,
    segment_args,
)
from reelforge.media.encoders import EncoderChoice
from reelforge.media.kenburns import still_filter, zoompan_exprs
from reelforge.schemas.brief import CaptionSettings
from reelforge.schemas.state import WordTiming
from reelforge.util.timefmt import ass_time, srt_time
from tests.support.fake_media import mock_speech, render_mock_keyframe

from .conftest import needs_ffmpeg


def test_time_formats() -> None:
    assert srt_time(3661.5) == "01:01:01,500"
    assert ass_time(61.234) == "0:01:01.23"


def test_scene_overlays_are_timed_and_independent_of_captions() -> None:
    chunks = captions.build_chunks(captions.estimate_word_timings("Spoken words", 0, 1))
    ass = captions.to_ass(chunks, CaptionSettings(enabled=False), 1080, 1920,
                          overlays=[(1.25, 3.5, "A {sign}\\here"), (3.5, 5, "Next scene")])
    assert "Dialogue: 1,0:00:01.25,0:00:03.50,Overlay,,0,0,0,,A (sign)/here" in ass
    assert "Dialogue: 1,0:00:03.50,0:00:05.00,Overlay,,0,0,0,,Next scene" in ass
    assert "Spoken" not in ass
    assert "Spoken" in captions.to_srt(chunks)


def test_caption_stage_writes_scene_text_with_scene_times(tmp_path) -> None:
    from types import SimpleNamespace

    from reelforge.pipeline.stage_captions import run_captions
    from reelforge.schemas.script import Scene, Script
    from reelforge.schemas.state import Timeline, TimelineScene

    script = Script(scenes=[Scene(id="s01", narration="Spoken words", image_prompt="A picture",
                                  on_screen_text="Scene title")])
    timeline = Timeline(total_duration=2, width=320, height=240, scenes=[
        TimelineScene(id="s01", index=1, start=0.5, end=2, audio_file="audio/scene_01.wav",
                      audio_duration=1, gap_after=0.5)])
    ctx = SimpleNamespace(script=lambda: script, store=SimpleNamespace(read_timeline=lambda _: timeline),
                          story_id="story_001", factory=SimpleNamespace(aligner=lambda: None),
                          brief=SimpleNamespace(captions=CaptionSettings(enabled=False)),
                          out_size=(320, 240), paths=SimpleNamespace(subtitles=tmp_path), progress=lambda *_: None)
    run_captions(ctx)
    ass = (tmp_path / "captions.ass").read_text()
    assert "Dialogue: 1,0:00:00.50,0:00:02.00,Overlay,,0,0,0,,Scene title" in ass
    assert "Spoken words" in (tmp_path / "captions.srt").read_text()
    assert "Spoken" not in ass


def test_visual_bible_changes_keyframe_prompt_and_cache_key() -> None:
    from types import SimpleNamespace

    from reelforge.pipeline.stage_visuals import keyframe_fingerprint
    from reelforge.schemas.script import Scene

    image = SimpleNamespace(negative_prompt="", steps=4, cfg=1, sampler="x", scheduler="x", models={})
    script = SimpleNamespace(visual_bible="A red coat")
    ctx = SimpleNamespace(story_id="story_001", brief=SimpleNamespace(seed=1, visual_style="cinematic"),
                          sm=SimpleNamespace(image=image), prompt_file=lambda _: "", script=lambda: script)
    backend = SimpleNamespace(perf_key=lambda: "image")
    scene = Scene(id="s01", narration="Hello", image_prompt="A person walks")
    first_fp, first = keyframe_fingerprint(ctx, backend, scene, 1, (512, 512))
    script.visual_bible = "A blue coat"
    second_fp, second = keyframe_fingerprint(ctx, backend, scene, 1, (512, 512))
    assert "A red coat" in first["prompt"] and "A blue coat" in second["prompt"]
    assert first_fp != second_fp


def test_word_timing_estimate_covers_span() -> None:
    w = captions.estimate_word_timings("Hello there, brave new world.", 1.0, 4.0)
    assert [x.w for x in w] == ["Hello", "there,", "brave", "new", "world."]
    assert w[0].start == 1.0 and w[-1].end == 4.0
    assert all(a.end <= b.start + 1e-6 for a, b in zip(w, w[1:], strict=False))


def test_chunks_have_no_orphans_and_respect_limits() -> None:
    text = "And it is still waiting for the next keeper. Every night at 3 AM, the knocking began again."
    words = captions.estimate_word_timings(text, 0, 8)
    chunks = captions.build_chunks(words, max_words=4)
    assert all(1 < len(c.words) <= 4 for c in chunks)
    assert all(c.end > c.start for c in chunks)
    for a, b in zip(chunks, chunks[1:], strict=False):
        assert a.end <= b.start + 1e-6


def test_cjk_chunking() -> None:
    words = captions.estimate_word_timings("今日は良い天気です。明日も晴れるでしょう。", 0, 4)
    chunks = captions.build_chunks(words)
    assert chunks and all(len(c.text(cjk=True).replace("\n", "")) <= 20 for c in chunks)


def test_srt_vtt_ass_output() -> None:
    words = [WordTiming(w="Hello", start=0.0, end=0.4), WordTiming(w="{world}\\", start=0.5, end=1.0)]
    chunks = captions.build_chunks(words)
    srt = captions.to_srt(chunks)
    assert srt.startswith("1\n00:00:00,000 --> ") and "Hello" in srt
    assert captions.to_vtt(chunks).startswith("WEBVTT")
    ass = captions.to_ass(chunks, CaptionSettings(style="bold_pop"), 1080, 1920)
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    assert "{world}" not in ass and "(world)/" in ass  # braces/backslashes escaped
    assert "\\c&H0000E5FF&" not in ass and "{\\c&H0000E5FF}" in ass  # karaoke highlight


def test_kenburns_expressions() -> None:
    z, x, y = zoompan_exprs("zoom_in", 90)
    assert z.startswith("1+0.12*") and "on/89" in z
    z, x, y = zoompan_exprs("pan_left", 90)
    assert z == "1.1200" and "(1-" in x
    assert zoompan_exprs("static", 10) == ("1", "0", "0")
    f = still_filter("zoom_out", 60, 1080, 1920, 30)
    assert "scale=2160:3840" in f and "d=60:s=1080x1920:fps=30" in f


def test_segment_and_final_args(tmp_path: Path) -> None:
    root = tmp_path
    (root / "images").mkdir()
    spec = SegmentSpec(1, "s01", "still", root / "images" / "scene_01.png", 90, "zoom_in", fingerprint="abc")
    args = segment_args(root, spec, root / "temp" / "seg.mp4", 1080, 1920, 30, 2)
    assert args[args.index("-i") + 1] == "images/scene_01.png"  # relative paths only
    assert "-frames:v" in args and "90" in args
    clip = SegmentSpec(2, "s02", "clip", root / "clips" / "scene_02.mp4", 150, clip_duration=1.4)
    cargs = segment_args(root, clip, root / "temp" / "seg2.mp4", 1080, 1920, 30, 2)
    assert "reverse" in cargs[cargs.index("-filter_complex") + 1]
    fa = final_args(root, video=root / "temp" / "v.mp4", narration=root / "audio" / "n.wav", out=root / "final" / "r.mp4",
                    duration=12.5, width=1080, height=1920, enc=EncodeSettings(), ass_file=root / "subtitles" / "c.ass",
                    music=MusicSpec(path=root / "m.wav"), logo=LogoSpec(path=root / "logo.png"))
    graph = fa[fa.index("-filter_complex") + 1]
    assert "subtitles=filename=subtitles/c.ass" in graph and "sidechaincompress" in graph and "overlay" in graph
    assert "loudnorm=I=-14.0" in graph
    assert fa[-1] == "final/r.mp4" and "+faststart" in fa
    nv = final_args(root, video=root / "v.mp4", narration=root / "n.wav", out=root / "o.mp4", duration=5, width=1080,
                    height=1920, enc=EncodeSettings(choice=EncoderChoice("h264_nvenc", "h264", "nvenc", True, "GPU [NVENC]", "t")))
    assert "h264_nvenc" in nv and "sidechaincompress" not in nv[nv.index("-filter_complex") + 1]


def test_wav_roundtrip_and_fake_speech(tmp_path: Path) -> None:
    samples, words = mock_speech("Hello brave new world. Again!", voice="mock_deep")
    assert len(words) == 5 and words[0][1] == 0.0
    assert abs(len(samples) / 24000 - words[-1][2]) < 0.01
    p = tmp_path / "a.wav"
    audio.write_wav(p, samples, 24000)
    back, sr = audio.read_wav(p)
    assert sr == 24000 and len(back) == len(samples)
    assert abs(audio.wav_duration(p) - len(samples) / 24000) < 1e-6
    up = audio.resample(back, 24000, 48000)
    assert abs(len(up) - 2 * len(back)) <= 1
    joined = audio.concat_with_gaps([back, back], [0.5], 24000)
    assert len(joined) == 2 * len(back) + 12000


def test_builtin_music(tmp_path: Path) -> None:
    p = audio.generate_builtin_track("uplift", tmp_path / "m.wav", duration=4.0, sr=22050)
    s, sr = audio.read_wav(p)
    assert sr == 22050 and 0.1 < float(np.max(np.abs(s))) <= 0.6


@needs_ffmpeg
def test_real_ffmpeg_render(tmp_path: Path) -> None:
    from reelforge.media.assemble import Assembler
    from reelforge.media.ffmpeg import locate
    from reelforge.media.probe import ffprobe, is_faststart

    info = locate()
    root = tmp_path
    for d in ("images", "audio", "subtitles", "final", "temp"):
        (root / d).mkdir()
    render_mock_keyframe(root / "images" / "scene_01.png", 288, 512, scene_index=1, scene_count=1, prompt="test",
                         seed=1)
    s, words = mock_speech("Testing one two three.")
    audio.write_wav(root / "audio" / "narration.wav", s, 24000)
    dur = len(s) / 24000 + 0.3
    wt = [WordTiming(w=w, start=a, end=b) for w, a, b in words]
    (root / "subtitles" / "c.ass").write_text(captions.to_ass(captions.build_chunks(wt), CaptionSettings(), 540, 960),
                                              encoding="utf-8")
    asm = Assembler(info, root, 540, 960, EncodeSettings(preset="ultrafast", threads=2))
    frames = round(dur * 30)
    seg, cached = asm.render_segment(SegmentSpec(1, "s01", "still", root / "images" / "scene_01.png", frames,
                                                 fingerprint="f1"))
    assert not cached and asm.render_segment(SegmentSpec(1, "s01", "still", root / "images" / "scene_01.png", frames,
                                                         fingerprint="f1"))[1]
    concat = asm.concat([seg])
    out = asm.final(video=concat, narration=root / "audio" / "narration.wav", out=root / "final" / "reel.mp4",
                    duration=dur, ass_file=root / "subtitles" / "c.ass", fonts_dir=None, music=None, logo=None)
    pr = ffprobe(info.ffprobe, out)
    v = [x for x in pr["streams"] if x["codec_type"] == "video"][0]
    assert (v["width"], v["height"], v["codec_name"], v["pix_fmt"]) == (540, 960, "h264", "yuv420p")
    assert any(x["codec_type"] == "audio" for x in pr["streams"])
    assert abs(float(pr["format"]["duration"]) - dur) < 0.2
    assert is_faststart(out)


@needs_ffmpeg
def test_ffmpeg_failure_is_reported(tmp_path: Path) -> None:
    from reelforge.errors import FFmpegError
    from reelforge.media.ffmpeg import locate, run_ffmpeg

    with pytest.raises(FFmpegError) as ei:
        run_ffmpeg(locate().ffmpeg, ["-i", str(tmp_path / "missing.png"), str(tmp_path / "o.mp4")],
                   log_path=tmp_path / "log.txt")
    assert "missing.png" in ei.value.message or ei.value.details.get("stderr_tail")
