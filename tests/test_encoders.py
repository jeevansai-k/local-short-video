"""GPU-first encoder planning with a VRAM-aware CPU fallback."""

from __future__ import annotations

from pathlib import Path

import pytest

from reelforge.media import encoders as enc
from reelforge.media.assemble import EncodeSettings, SegmentSpec, final_args, segment_args
from reelforge.media.ffmpeg import FFmpegInfo
from reelforge.runtime.resources import GpuInfo

from .conftest import needs_ffmpeg

ALL = {"libx264", "libx265", "h264_nvenc", "hevc_nvenc", "h264_vaapi", "hevc_vaapi", "h264_videotoolbox",
       "hevc_videotoolbox"}


def info(encoders=ALL) -> FFmpegInfo:
    return FFmpegInfo(ffmpeg="ffmpeg", ffprobe="ffprobe", encoders=set(encoders))


def gpu(free_mb: float, total_mb: float = 6144) -> GpuInfo:
    return GpuInfo(available=True, name="RTX 3050 Laptop", total_gb=total_mb / 1024, free_gb=free_mb / 1024,
                   used_gb=(total_mb - free_mb) / 1024)


def ok_probe(i, e, d):
    return True, ""


def calls_probe(log):
    def probe(i, e, d):
        log.append(e)
        return True, ""
    return probe


# --------------------------------------------------------------------------- decisions
def test_gpu_is_used_when_vram_is_free() -> None:
    c = enc.plan_encoder(info(), gpu=gpu(4000), system="linux", probe=ok_probe)
    assert (c.encoder, c.hardware, c.label, c.fallback) == ("h264_nvenc", True, "GPU [NVENC]", False)
    c = enc.plan_encoder(info(), codec="hevc", gpu=gpu(4000), system="win32", probe=ok_probe)
    assert c.encoder == "hevc_nvenc"


def test_cpu_fallback_when_a_model_occupies_vram() -> None:
    probed: list[str] = []
    c = enc.plan_encoder(info(), gpu=gpu(600), occupant="qwen3:4b", min_free_vram_mb=1024, system="linux",
                         probe=calls_probe(probed))
    assert c.encoder == "libx264" and not c.hardware and c.fallback
    assert c.label == "CPU Fallback [VRAM Occupied by qwen3:4b]"
    assert "600 MB" in c.reason and "1024 MB" in c.reason
    assert probed == []   # no NVENC session is even attempted
    c = enc.plan_encoder(info(), codec="hevc", gpu=gpu(100), occupant="FLUX", system="linux", probe=ok_probe)
    assert c.encoder == "libx265" and "FLUX" in c.label


def test_threshold_is_the_boundary() -> None:
    assert enc.plan_encoder(info(), gpu=gpu(1024), min_free_vram_mb=1024, system="linux", probe=ok_probe).hardware
    assert not enc.plan_encoder(info(), gpu=gpu(1023), min_free_vram_mb=1024, system="linux", probe=ok_probe).hardware
    assert enc.plan_encoder(info(), gpu=gpu(600), min_free_vram_mb=512, system="linux", probe=ok_probe).hardware


def test_cpu_when_no_hardware_encoder_works_or_user_chooses_cpu() -> None:
    c = enc.plan_encoder(info(), gpu=gpu(4000), system="linux", probe=lambda i, e, d: (False, "no device"))
    assert c.encoder == "libx264" and c.fallback and c.label == "CPU [libx264]" and "no device" in c.reason
    c = enc.plan_encoder(info({"libx264"}), gpu=None, system="linux", probe=ok_probe)
    assert c.encoder == "libx264" and "not in this FFmpeg build" in c.reason
    c = enc.plan_encoder(info(), backend="cpu", gpu=gpu(4000), probe=ok_probe)
    assert c.label == "CPU [libx264]" and not c.fallback


def test_platform_order_and_vaapi() -> None:
    assert enc.platform_order("darwin") == ["videotoolbox"]
    assert enc.platform_order("win32") == ["nvenc"]
    assert enc.platform_order("linux") == ["nvenc", "vaapi"]
    seen: list[str] = []

    def probe(i, e, d):
        seen.append(e)
        return e.endswith("_vaapi"), "nvenc unavailable"
    c = enc.plan_encoder(info(), gpu=gpu(4000), system="linux", probe=probe, vaapi_device="/dev/dri/renderD128")
    assert seen == ["h264_nvenc", "h264_vaapi"] and c.label == "GPU [VAAPI]" and c.vaapi_device == "/dev/dri/renderD128"
    c = enc.plan_encoder(info(), system="darwin", probe=ok_probe)
    assert c.encoder == "h264_videotoolbox" and c.label == "GPU [VideoToolbox]"


def test_vram_check_only_applies_to_nvenc() -> None:
    c = enc.plan_encoder(info(), backend="vaapi", gpu=gpu(10), system="linux", probe=ok_probe,
                         vaapi_device="/dev/dri/renderD128")
    assert c.hardware and c.api == "vaapi"     # iGPU / VAAPI does not use the NVIDIA card's VRAM


def test_missing_cpu_encoder_is_an_actionable_error() -> None:
    from reelforge.errors import ReelForgeError

    with pytest.raises(ReelForgeError, match="libx264"):
        enc.plan_encoder(info({"h264_nvenc"}), backend="cpu")


# --------------------------------------------------------------------------- arguments
def choice(api: str, codec: str = "h264", device: str | None = None) -> enc.EncoderChoice:
    name = enc.ENCODER_NAMES[(api, codec)]
    return enc.EncoderChoice(name, codec, api, api != "cpu", "x", "t", False, device)


def test_video_args_per_encoder() -> None:
    a = enc.video_args(choice("cpu"), crf=20, preset="medium")
    assert a[:6] == ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]
    a = enc.video_args(choice("cpu", "hevc"), crf=20, preset="slow")
    assert "libx265" in a and a[a.index("-crf") + 1] == "24" and "hvc1" in a
    a = enc.video_args(choice("nvenc"), crf=20, preset="medium")
    assert "h264_nvenc" in a and a[a.index("-cq") + 1] == "21" and a[a.index("-rc") + 1] == "vbr" and "-b:v" in a
    a = enc.video_args(choice("nvenc", "hevc"), crf=20, preset="medium")
    assert a[a.index("-cq") + 1] == "25" and "hvc1" in a
    a = enc.video_args(choice("vaapi"), crf=20, preset="medium")
    assert a[a.index("-qp") + 1] == "22" and "-pix_fmt" not in a
    a = enc.video_args(choice("videotoolbox"), crf=20, preset="medium")
    assert a[a.index("-b:v") + 1] == "14M"
    seg = enc.video_args(choice("cpu"), crf=20, preset="medium", intermediate=True)
    assert seg[seg.index("-crf") + 1] == "16" and "veryfast" in seg


def test_vaapi_needs_device_and_hwupload(tmp_path: Path) -> None:
    c = choice("vaapi", device="/dev/dri/renderD128")
    spec = SegmentSpec(1, "s1", "still", tmp_path / "images" / "a.png", 60, "zoom_in")
    a = segment_args(tmp_path, spec, tmp_path / "o.mp4", 1080, 1920, 30, 2, c)
    assert a[:2] == ["-vaapi_device", "/dev/dri/renderD128"]
    assert "hwupload" in a[a.index("-filter_complex") + 1] and "-pix_fmt" not in a
    fa = final_args(tmp_path, video=tmp_path / "v.mp4", narration=tmp_path / "n.wav", out=tmp_path / "o.mp4",
                    duration=5, width=1080, height=1920, enc=EncodeSettings(choice=c))
    assert fa[:2] == ["-vaapi_device", "/dev/dri/renderD128"] and "format=nv12,hwupload[vout]" in fa[fa.index("-filter_complex") + 1]
    cpu = final_args(tmp_path, video=tmp_path / "v.mp4", narration=tmp_path / "n.wav", out=tmp_path / "o.mp4",
                     duration=5, width=1080, height=1920, enc=EncodeSettings())
    assert "format=yuv420p[vout]" in cpu[cpu.index("-filter_complex") + 1] and "libx264" in cpu


def test_segment_cache_name_includes_encoder(tmp_path: Path) -> None:
    from reelforge.media.assemble import Assembler

    spec = SegmentSpec(3, "s3", "still", tmp_path / "a.png", 30, fingerprint="abcdef0123456789")
    gpu_name = Assembler(info(), tmp_path, 1080, 1920, EncodeSettings(choice=choice("nvenc"))).segment_path(spec).name
    cpu_name = Assembler(info(), tmp_path, 1080, 1920, EncodeSettings()).segment_path(spec).name
    assert gpu_name != cpu_name and "h264_nvenc" in gpu_name and "libx264" in cpu_name


# --------------------------------------------------------------------------- planner wiring
def test_plan_for_settings_names_the_resident_model(env, monkeypatch) -> None:
    from reelforge.runtime import encode_plan
    from reelforge.schemas.settings import AppSettings

    monkeypatch.setattr(encode_plan, "gpu_info", lambda with_processes=False: gpu(300))
    monkeypatch.setattr(encode_plan.EngineControl, "ollama_loaded", lambda self: [{"name": "qwen3:4b"}])
    app = AppSettings(encode_min_free_vram_mb=1024)
    c = encode_plan.plan_for_settings(app, env, info())
    assert c.label == "CPU Fallback [VRAM Occupied by qwen3:4b]" and c.encoder == "libx264"
    # the runtime manager's currently-loaded model wins over a guess
    c = encode_plan.plan_for_settings(app, env, info(), current_model={"model": "flux1-schnell-Q4_K_S"})
    assert "flux1-schnell-Q4_K_S" in c.label
    # no GPU process info at all -> still a clear label
    monkeypatch.setattr(encode_plan.EngineControl, "ollama_loaded", lambda self: [])
    assert encode_plan.plan_for_settings(app, env, info()).label == "CPU Fallback [VRAM Occupied by another GPU process]"


def test_probe_reason_keeps_the_root_cause() -> None:
    nvenc = ("[h264_nvenc @ 0x5619fbc32e80] Cannot load libcuda.so.1\n"
             "[vost#0:0/h264_nvenc @ 0x5619fbc32ac0] Error while opening encoder - maybe incorrect parameters\n"
             "Error while filtering: Operation not permitted\n"
             "[out#0/null @ 0x5619fbc317c0] Nothing was written into output file, because at least one stream\n")
    assert enc.probe_reason(nvenc) == "Cannot load libcuda.so.1"
    vaapi = "[AVHWDeviceContext @ 0x1] No VA display found for device /dev/dri/renderD128.\nDevice creation failed: -22.\n"
    assert enc.probe_reason(vaapi) == "No VA display found for device /dev/dri/renderD128."
    assert "exit code 1" in enc.probe_reason("", 1)
    assert enc.probe_reason("Nothing was written into output file") == "Nothing was written into output file"


def test_comfy_clip_encode_uses_the_planner() -> None:
    from reelforge.backends.comfyui.backends import ComfyUIVideo

    gpu_choice = choice("nvenc")
    vid = ComfyUIVideo.__new__(ComfyUIVideo)
    vid.encoder_planner = lambda codec: gpu_choice
    assert vid._clip_encoder() is gpu_choice
    tail = ComfyUIVideo._encode_tail(gpu_choice, Path("o.mp4"))
    assert "h264_nvenc" in tail and tail[-1] == "o.mp4"
    vid.encoder_planner = None
    assert vid._clip_encoder().encoder == "libx264"
    vaapi_tail = ComfyUIVideo._encode_tail(choice("vaapi", device="/dev/dri/renderD128"), Path("o.mp4"))
    assert vaapi_tail[:2] == ["-vf", "format=nv12,hwupload"]


# --------------------------------------------------------------------------- real FFmpeg
@needs_ffmpeg
@pytest.mark.parametrize("codec,ffprobe_codec", [("h264", "h264"), ("hevc", "hevc")])
def test_cpu_encoders_produce_valid_video(tmp_path: Path, codec: str, ffprobe_codec: str) -> None:
    from PIL import Image

    from reelforge.media.assemble import Assembler
    from reelforge.media.ffmpeg import locate
    from reelforge.media.probe import ffprobe

    ff = locate()
    if enc.ENCODER_NAMES[("cpu", codec)] not in ff.encoders:
        pytest.skip(f"{enc.ENCODER_NAMES[('cpu', codec)]} missing in this FFmpeg build")
    (tmp_path / "images").mkdir()
    Image.new("RGB", (320, 568), (30, 60, 90)).save(tmp_path / "images" / "a.png")
    spec = SegmentSpec(1, "s1", "still", tmp_path / "images" / "a.png", 30, "zoom_in", fingerprint="fp")
    asm = Assembler(ff, tmp_path, 288, 512, EncodeSettings(choice=choice("cpu", codec)))
    out, cached = asm.render_segment(spec)
    assert not cached and out.is_file()
    streams = ffprobe(ff.ffprobe, out)
    assert streams["streams"][0]["codec_name"] == ffprobe_codec


@needs_ffmpeg
def test_real_probe_never_raises_and_returns_a_usable_plan() -> None:
    from reelforge.media.ffmpeg import locate

    ff = locate()
    enc.clear_probe_cache()
    c = enc.plan_encoder(ff, gpu=None)
    assert c.encoder in ff.encoders and c.label.split(" ")[0] in ("GPU", "CPU")
    for row in enc.detect_hardware(ff):
        assert isinstance(row["working"], bool)
