"""End-to-end checks of the GPU-first encoder policy inside the real pipeline."""

from __future__ import annotations

import json

import pytest

from reelforge.media.ffmpeg import locate
from reelforge.media.probe import ffprobe
from reelforge.pipeline.runner import PipelineRunner
from reelforge.runtime import encode_plan
from reelforge.runtime.resources import GpuInfo
from reelforge.settings_store import patch_app_settings

from .conftest import needs_ffmpeg
from .test_pipeline_queue import make_story, run_until_idle


def video_codec(path) -> str:
    streams = ffprobe(locate().ffprobe, path)["streams"]
    return next(s for s in streams if s["codec_type"] == "video")["codec_name"]


@needs_ffmpeg
def test_assembly_falls_back_to_cpu_when_a_model_occupies_vram(env, db, queue, projects, fake_backends,
                                                              monkeypatch) -> None:
    """A model is resident and < 1 GB of VRAM is free: the encode runs on the CPU and the telemetry says why."""
    monkeypatch.setattr(encode_plan, "gpu_info", lambda with_processes=False: GpuInfo(
        available=True, name="RTX 3050 Laptop", total_gb=6.0, used_gb=5.6, free_gb=0.4))
    monkeypatch.setattr(encode_plan.EngineControl, "ollama_loaded", lambda self: [{"name": "qwen3:4b"}])
    slug, sid = make_story(projects, auto_approve=True)
    runner = PipelineRunner(env, db, queue, projects)
    job = queue.enqueue(slug, sid, "pipeline", {"until_stage": "assembly"})
    assert run_until_idle(runner, queue) == "completed"

    asm = projects.stories(slug).read_state(sid).stages["assembly"]
    assert asm.backend == "CPU Fallback [VRAM Occupied by qwen3:4b]" and asm.model == "libx264"
    rows = db.query("SELECT data FROM job_events WHERE job_id=? AND type='encode.backend'", (job["id"],))
    assert len(rows) == 1
    data = json.loads(rows[0]["data"])
    assert data["fallback"] is True and data["hardware"] is False and "410 MB" in data["reason"]
    assert video_codec(projects.stories(slug).paths(sid).final / "reel.mp4") == "h264"   # a valid reel regardless


@needs_ffmpeg
def test_hevc_on_cpu_end_to_end(env, db, queue, projects, fake_backends) -> None:
    if "libx265" not in locate().encoders:
        pytest.skip("libx265 is not in this FFmpeg build")
    patch_app_settings(db, {"video_codec": "hevc", "encode_backend": "cpu"})
    slug, sid = make_story(projects, auto_approve=True)
    runner = PipelineRunner(env, db, queue, projects)
    queue.enqueue(slug, sid, "pipeline", {"until_stage": "assembly"})
    assert run_until_idle(runner, queue) == "completed"
    asm = projects.stories(slug).read_state(sid).stages["assembly"]
    assert asm.backend == "CPU [libx265]"
    assert video_codec(projects.stories(slug).paths(sid).final / "reel.mp4") == "hevc"


@needs_ffmpeg
def test_preflight_reports_the_encoder_before_the_run(env, db, projects, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from reelforge.api.app import create_app

    monkeypatch.setattr(encode_plan, "gpu_info", lambda with_processes=False: GpuInfo(
        available=True, name="RTX 3050 Laptop", total_gb=6.0, used_gb=5.5, free_gb=0.5))
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        slug = c.post("/api/projects", json={"name": "Facts", "preset": "ai_facts"}).json()["project"]["slug"]
        sid = c.post(f"/api/projects/{slug}/stories", json={"idea": "Why GPUs are fast"}).json()["summary"]["id"]
        pf = c.post(f"/api/projects/{slug}/stories/{sid}/preflight", json={}).json()
        asm = next(s for s in pf["stages"] if s["stage"] == "assembly")
        assert asm["backend"].startswith("CPU Fallback [VRAM Occupied by") and asm["encoder"]["fallback"] is True
        enc = c.get("/api/system/encoders").json()
        assert enc["plan"]["encoder"] == "libx264" and enc["gpu"]["free_mb"] == 512
