from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.pipeline.runner import PipelineRunner

from .conftest import needs_ffmpeg


@pytest.fixture()
def client(env):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        yield c


def drain(client) -> list[str]:
    st = client.rf
    runner = PipelineRunner(st.env, st.db, st.queue, st.projects)
    statuses = []
    while (job := st.queue.claim("test")) is not None:
        statuses.append(runner.run(job))
    return statuses


def test_health_and_info(client) -> None:
    h = client.get("/api/health").json()
    assert h["ok"] and "mode" not in h
    info = client.get("/api/system/info").json()
    assert info["bind"]["loopback"] and len(info["stages"]) == 12
    assert {p["id"] for p in info["presets"]} >= {"horror", "motivation", "history", "ai_facts"}


def test_security_guards(client) -> None:
    r = client.get("/api/health", headers={"Host": "evil.example.com"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_host"
    r = client.post("/api/projects", json={"name": "x"}, headers={"Origin": "http://evil.example.com"})
    assert r.status_code == 403
    r = client.post("/api/projects", content=b'{"name": "x"}', headers={"Content-Type": "text/plain"})
    assert r.status_code == 415
    r = client.post("/api/projects", json={"name": "Ok"}, headers={"Origin": "http://127.0.0.1:8000"})
    assert r.status_code == 200
    assert client.get("/api/projects/..%2Fetc/stories").status_code in (400, 404)
    r = client.put("/api/settings", json={"ollama_url": "http://ollama.example.com:11434"})
    assert r.status_code == 422 and "outside" in r.json()["error"]["message"]
    assert client.get("/api/nope").status_code == 404


def test_projects_and_story_crud(client) -> None:
    r = client.post("/api/projects", json={"name": "History Stories", "preset": "history"})
    assert r.status_code == 200
    slug = r.json()["project"]["slug"]
    assert client.get("/api/projects").json()["active"] == slug
    r = client.post(f"/api/projects/{slug}/stories", json={"idea": "The day the printing press changed everything"})
    assert r.status_code == 200, r.text
    d = r.json()
    sid = d["summary"]["id"]
    assert d["brief"]["story_type"] == "history" and d["brief"]["visual_style"]
    r = client.put(f"/api/projects/{slug}/stories/{sid}/brief", json={"target_duration_s": 30})
    assert r.json()["brief"]["target_duration_s"] == 30
    bad = client.post(f"/api/projects/{slug}/stories", json={"idea": ""})
    assert bad.status_code == 422
    assert client.get(f"/api/projects/{slug}/stories/{sid}/files/..%2F..%2Fconfig.json").status_code == 400
    assert client.get(f"/api/projects/{slug}/stories/story_999").status_code == 404
    r = client.put(f"/api/projects/{slug}/prompts/negative.txt", json={"content": "blurry"})
    assert r.json()["content"] == "blurry"
    files = {"file": ("theme.mp3", b"ID3data", "audio/mpeg")}
    up = client.post(f"/api/projects/{slug}/assets/music", files=files)
    assert up.status_code == 200 and up.json()["name"] == "theme.mp3"


def test_confirmation_required_for_real_models(client) -> None:
    slug = client.post("/api/projects", json={"name": "AI Facts", "preset": "ai_facts"}).json()["project"]["slug"]
    sid = client.post(f"/api/projects/{slug}/stories", json={"idea": "Why GPUs are fast"}).json()["summary"]["id"]
    client.put("/api/settings", json={"stage_models": {"llm": {"backend": "ollama", "model": "qwen3:4b"}}})
    r = client.post(f"/api/projects/{slug}/stories/{sid}/generate-script", json={})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "confirmation_required"
    stages = {s["stage"]: s for s in err["details"]["preflight"]["stages"]}
    assert stages["script"]["backend"] == "ollama" and stages["script"]["blocking"]  # Ollama not running here
    r = client.post(f"/api/projects/{slug}/stories/{sid}/generate-script", json={"confirm_heavy": True})
    assert r.status_code == 200 and r.json()["job"]["status"] == "queued"


def test_invalid_scene_edit_returns_validation_error(client) -> None:
    slug = client.post("/api/projects", json={"name": "Review Demo"}).json()["project"]["slug"]
    sid = client.post(f"/api/projects/{slug}/stories", json={"idea": "A synthetic story"}).json()["summary"]["id"]
    script = {"scenes": [{"id": "s01", "narration": "Original", "image_prompt": "A picture"}]}
    assert client.put(f"/api/projects/{slug}/stories/{sid}/script", json={"script": script}).status_code == 200
    response = client.patch(f"/api/projects/{slug}/stories/{sid}/scenes/s01", json={"narration": "   "})
    assert response.status_code == 422
    assert "must not be empty" in response.json()["error"]["message"]
    assert client.get(f"/api/projects/{slug}/stories/{sid}").json()["script"]["scenes"][0]["narration"] == "Original"


@needs_ffmpeg
def test_end_to_end_through_api(client, fake_backends) -> None:
    slug = client.post("/api/projects", json={"name": "Horror Stories", "preset": "horror"}).json()["project"]["slug"]
    sid = client.post(f"/api/projects/{slug}/stories",
                      json={"idea": "A radio host gets calls from listeners who died years ago.", "target_duration_s": 20}
                      ).json()["summary"]["id"]
    pf = client.post(f"/api/projects/{slug}/stories/{sid}/preflight", json={}).json()
    assert pf["requires_confirmation"] is False and pf["blocking"] == []
    job = client.post(f"/api/projects/{slug}/stories/{sid}/generate-script", json={}).json()["job"]
    assert drain(client) == ["completed"]
    d = client.get(f"/api/projects/{slug}/stories/{sid}").json()
    assert d["script"] and d["summary"]["status"] == "scripted"
    # edit a scene, then approve and continue
    first = d["script"]["scenes"][0]["id"]
    r = client.patch(f"/api/projects/{slug}/stories/{sid}/scenes/{first}", json={"narration": "Edited first line."})
    assert r.json()["script"]["scenes"][0]["narration"] == "Edited first line."
    r = client.post(f"/api/projects/{slug}/stories/{sid}/approve", json={"gate": "script", "continue": True})
    assert r.status_code == 200
    assert drain(client) == ["awaiting_approval"]
    d = client.get(f"/api/projects/{slug}/stories/{sid}").json()
    assert d["summary"]["status"] == "awaiting_final_review" and d["qc_report"]["overall"] in ("pass", "warn")
    names = {f["name"] for f in d["files"]["final"]}
    assert "reel.mp4" in names
    video = client.get(f"/api/projects/{slug}/stories/{sid}/files/final/reel.mp4", headers={"Range": "bytes=0-99"})
    assert video.status_code == 206 and len(video.content) == 100
    # regenerate one scene while the job waits for final approval
    r = client.post(f"/api/projects/{slug}/stories/{sid}/scenes/{first}/regenerate", json={"targets": ["image"]})
    assert r.status_code == 200
    assert drain(client) == ["awaiting_approval"]
    r = client.post(f"/api/projects/{slug}/stories/{sid}/export")
    assert r.status_code == 200
    assert drain(client) == ["completed"]
    outs = client.get(f"/api/projects/{slug}/outputs").json()
    assert len(outs) == 1 and {"mp4", "srt", "jpg", "txt"} <= set(outs[0]["files"])
    events = client.get(f"/api/jobs/{job['id']}/events").json()
    kinds = {e["event"] for e in events}
    assert {"stage.started", "stage.completed", "model.loading", "model.unloaded"} <= kinds
    recent = client.get("/api/recent").json()
    assert recent["reels"] and recent["reels"][0]["id"] == sid


def test_models_and_downloads_routes(client, tmp_path) -> None:
    from tests.support.fake_models import build_fake_library

    lib = tmp_path / "lib"
    build_fake_library(lib)
    r = client.post("/api/models/folders", json={"path": str(lib), "scan": False})
    assert r.status_code == 200
    client.rf.scanner.scan()
    models = client.get("/api/models").json()["models"]
    kokoro = next(m for m in models if m["family"] == "kokoro")
    r = client.post(f"/api/models/{kokoro['id']}/use", json={})
    body = r.json()
    assert body["model_map"]["voice_model"] == kokoro["id"]
    assert body["effective"]["tts"]["backend"] == "kokoro_onnx" and body["effective"]["tts"]["model_path"] == kokoro["path"]
    templates = client.get("/api/models/comfyui/templates").json()
    assert {t["id"] for t in templates["templates"]} >= {"flux_schnell_gguf_t2i", "wan22_ti2v_5b_gguf_i2v"}
    cat = client.get("/api/downloads/catalog").json()
    assert cat["allow_downloads"] is False and cat["entries"] and not any("mock" in e["id"] for e in cat["entries"])
    r = client.post("/api/downloads", json={"catalog_id": "clip-l", "dest_folder": str(lib), "approve": True})
    assert r.status_code == 400 and r.json()["error"]["code"] == "download_blocked"
    r = client.post("/api/downloads", json={"catalog_id": "clip-l", "dest_folder": str(lib)})
    assert r.status_code == 422  # approval flag missing
    browse = client.get("/api/fs/browse", params={"path": str(lib)}).json()
    assert {d["name"] for d in browse["dirs"]} >= {"ComfyUI", "tts"}
