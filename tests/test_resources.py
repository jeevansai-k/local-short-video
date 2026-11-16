"""Dashboard Resources hub: telemetry, storage breakdown, loaded models, assignments, clear temp cache."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.models import llm_discovery as ld
from reelforge.runtime import storage
from tests.support.fake_models import build_fake_library
from tests.support.fake_servers import FakeLLMServers

HW = {"gpu": "RTX 3050", "vram_total_gb": 6.0, "vram_free_gb": 5.0, "budget_gb": 5.2, "ram_gb": 16.0,
      "gpu_available": True}


@pytest.fixture()
def servers(monkeypatch):
    monkeypatch.setattr(ld, "hardware", lambda reserve: HW)
    s = FakeLLMServers()
    s.add_lm("qwen3.5-4b", loaded=True)
    s.add_lm("big-27b")
    s.ollama_models = [{"name": "qwen3:4b", "details": {"parameter_size": "4.0B", "quantization_level": "Q4_K_M"}}]
    s.ollama_loaded = ["qwen3:4b"]
    yield s
    s.stop()


@pytest.fixture()
def client(env, servers, tmp_path):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        c.put("/api/settings", json={"openai_compat_url": servers.lmstudio_url, "ollama_url": servers.ollama_url})
        yield c


def make_story(client, idea):
    slug = "horror_stories"
    if not client.rf.projects.exists(slug):
        client.post("/api/projects", json={"name": "Horror Stories", "preset": "horror"})
    sid = client.post(f"/api/projects/{slug}/stories", json={"idea": idea}).json()["summary"]["id"]
    return slug, sid, client.rf.projects.stories(slug).paths(sid)


def test_detail_reports_every_section(client, tmp_path) -> None:
    build_fake_library(tmp_path / "lib")
    client.post("/api/models/folders", json={"path": str(tmp_path / "lib"), "scan": False})
    client.rf.scanner.scan()
    d = client.get("/api/system/resources/detail").json()
    for key in ("gpu", "ram", "cpu", "disk", "worker", "storage", "loaded_models", "assignments", "services", "servers"):
        assert key in d, key
    assert {"used_gb", "total_gb", "free_gb", "util_pct", "temp_c", "available"} <= set(d["gpu"])
    assert d["ram"]["total_gb"] > 0 and "used_pct" in d["ram"] and d["cpu"]["cores"] >= 1
    assert {"models", "projects"} <= set(d["disk"]) and d["disk"]["models"]["free_gb"] > 0
    assert d["storage"]["models_bytes"] > 0 and d["storage"]["models_count"] >= 10
    names = {(m["provider"], m["model"]) for m in d["loaded_models"]}
    assert names == {("LM Studio", "qwen3.5-4b"), ("Ollama", "qwen3:4b")}                 # only what is loaded now
    assert d["servers"]["lmstudio"]["reachable"] and d["servers"]["ollama"]["reachable"]
    assert {s["id"] for s in d["services"]} >= {"lmstudio", "ollama", "comfyui", "worker", "ffmpeg"}
    assert d["worker"]["running"] in (True, False)


def test_assignments_show_the_active_model_per_stage(client, tmp_path) -> None:
    build_fake_library(tmp_path / "lib")
    client.post("/api/models/folders", json={"path": str(tmp_path / "lib"), "scan": False})
    client.rf.scanner.scan()
    models = {m["family"] + ":" + m["kind"]: m for m in client.get("/api/models").json()["models"]}
    client.put("/api/models/workflow", json={"model_map": {
        "script_model": "openai:qwen3.5-4b", "voice_model": models["kokoro:tts"]["id"],
        "caption_model": models["faster_whisper:stt"]["id"], "motion_model": "none"}})
    rows = {r["label"]: r for r in client.get("/api/system/resources/detail").json()["assignments"]["stages"]}
    assert set(rows) == {"Script", "Voice", "Keyframes", "Motion", "Captions"}
    assert rows["Script"]["name"] == "qwen3.5-4b" and rows["Script"]["backend"] == "openai_compat" and rows["Script"]["from_workflow"]
    assert rows["Voice"]["name"].startswith("kokoro") and rows["Captions"]["name"].startswith("faster-whisper")
    assert rows["Motion"]["name"] == "none" and rows["Keyframes"]["from_workflow"] is False


def test_storage_breakdown_and_clear_temp_cache(client, env) -> None:
    storage.invalidate()
    slug, a, pa = make_story(client, "First story about a haunted lighthouse.")
    _, b, pb = make_story(client, "Second story about a talking clock tower.")
    for p, tag in ((pa, "a"), (pb, "b")):
        (p.audio / "scene_01.wav").write_bytes(b"A" * 5000)
        (p.final).mkdir(exist_ok=True)
        (p.final / "reel.mp4").write_bytes(b"V" * 7000)
        (p.temp / "segments").mkdir(parents=True, exist_ok=True)
        (p.temp / "segments" / f"seg_{tag}.mp4").write_bytes(b"T" * 3000)
    (env.cache_path / "music").mkdir(parents=True, exist_ok=True)
    (env.cache_path / "music" / "pad.wav").write_bytes(b"M" * 2000)
    storage.invalidate()
    st = client.get("/api/system/resources/detail").json()["storage"]
    assert st["stories_count"] == 2 and st["stories_bytes"] >= 2 * 12000
    assert st["temp_bytes"] == 2 * 3000 + 2000                       # temp/ of both stories + data/cache
    assert st["stories_bytes"] < 2 * 12000 + 3000                    # temp is reported separately, not double-counted

    # story b has a running job: its temp must survive; a's is cleared; user-made files are never touched
    job = client.rf.queue.enqueue(slug, b, "pipeline", {})
    client.rf.queue.claim("w")
    r = client.post("/api/system/cache/clear").json()
    assert r["stories_cleaned"] == 1 and r["skipped_active"] == 1 and r["freed_bytes"] == 3000 + 2000
    assert not list((pa.temp).rglob("*.mp4")) and (pb.temp / "segments" / "seg_b.mp4").exists()
    assert (pa.audio / "scene_01.wav").exists() and (pa.final / "reel.mp4").exists() and (pb.final / "reel.mp4").exists()
    assert not list((env.cache_path).rglob("*.wav"))
    client.rf.queue.set_status(job["id"], "cancelled", message="x")
    assert client.post("/api/system/cache/clear").json()["freed_bytes"] == 3000          # now b's temp goes too
    storage.invalidate()
    assert client.get("/api/system/resources/detail").json()["storage"]["temp_bytes"] == 0


def test_dir_bytes_ignores_symlinks_and_skips(tmp_path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f").write_bytes(b"x" * 100)
    (tmp_path / "temp").mkdir()
    (tmp_path / "temp" / "g").write_bytes(b"x" * 50)
    outside = tmp_path.parent / "outside_dir"
    outside.mkdir(exist_ok=True)
    (outside / "big").write_bytes(b"x" * 9999)
    try:
        (tmp_path / "link").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    assert storage.dir_bytes(tmp_path) == 150 and storage.dir_bytes(tmp_path, skip={"temp"}) == 100
