"""Per-stage model assignment: validation, persistence, presets, resolution into the pipeline."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.errors import ModelNotConfigured
from reelforge.models.workflow import NONE, resolve_stage_models
from reelforge.pipeline.runner import PipelineRunner
from reelforge.schemas.settings import AppSettings, StageModelMap
from reelforge.settings_store import save_app_settings
from tests.support.fake_models import build_fake_library

from .conftest import needs_ffmpeg
from .test_pipeline_queue import make_story, run_until_idle


@pytest.fixture()
def client(env, tmp_path):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        lib = tmp_path / "lib"
        build_fake_library(lib)
        c.rf = app.state.rf  # type: ignore[attr-defined]
        c.lib = lib  # type: ignore[attr-defined]
        c.post("/api/models/folders", json={"path": str(lib), "scan": False})
        c.rf.scanner.scan()
        yield c


def model(client, **match):
    for m in client.get("/api/models").json()["models"]:
        if all(m.get(k) == v for k, v in match.items()):
            return m
    raise AssertionError(f"no model {match}")


def ids(client) -> dict[str, str]:
    return {
        "script_model": model(client, format="ollama")["id"],
        "voice_model": model(client, family="kokoro")["id"],
        "keyframes_model": model(client, family="flux", kind="image", format="gguf")["id"],
        "motion_model": model(client, family="wan22_5b")["id"],
        "caption_model": model(client, family="faster_whisper")["id"],
    }


def test_options_list_every_stage_with_compatibility(client) -> None:
    wf = client.get("/api/models/workflow").json()
    by_key = {s["key"]: s for s in wf["stages"]}
    assert set(by_key) == {"script_model", "voice_model", "keyframes_model", "motion_model", "caption_model"}
    names = {k: {o["name"] for o in s["options"]} for k, s in by_key.items()}
    assert any("FLUX.1 schnell" in n for n in names["keyframes_model"])
    assert any("sdxl" in n.lower() for n in names["keyframes_model"])
    assert any("Wan2.2" in n for n in names["motion_model"])
    assert any("faster-whisper" in n.lower() or "whisper" in n.lower() for n in names["caption_model"])
    # an LLM can never be offered for the image stage, and options carry the info needed to choose
    assert not names["keyframes_model"] & names["script_model"]
    opt = next(o for o in by_key["keyframes_model"]["options"] if o["name"].startswith("FLUX.1 schnell"))
    assert opt["compatible"] and opt["format"] == "gguf" and opt["quant"] and opt["size_gb"]
    assert by_key["motion_model"]["optional"] and by_key["caption_model"]["optional"]
    assert not by_key["script_model"]["optional"]
    # FLUX as a diffusers folder is listed but flagged: ComfyUI cannot load it, with the reason shown
    dif = next(o for o in by_key["keyframes_model"]["options"] if o["format"] == "diffusers")
    assert not dif["compatible"] and "ComfyUI" in dif["errors"][0]


def test_incompatible_assignments_are_rejected(client) -> None:
    m = ids(client)
    r = client.put("/api/models/workflow", json={"model_map": {"keyframes_model": m["voice_model"]}})
    assert r.status_code == 422 and "needs a image" in r.json()["error"]["message"]
    r = client.put("/api/models/workflow", json={"model_map": {"voice_model": m["keyframes_model"]}})
    assert r.status_code == 422
    r = client.put("/api/models/workflow", json={"model_map": {"script_model": NONE}})
    assert r.status_code == 422 and "cannot be disabled" in r.json()["error"]["message"]
    r = client.put("/api/models/workflow", json={"model_map": {"caption_model": "deadbeef"}})
    assert r.status_code == 422 and "not in the registry" in r.json()["error"]["message"]
    r = client.put("/api/models/workflow", json={"model_map": {"nonsense_model": "x"}})
    assert r.status_code == 422
    # nothing was persisted by the failures
    assert client.get("/api/models/workflow").json()["global_map"]["voice_model"] is None


def test_lm_studio_model_is_selected_explicitly_and_gguf_file_is_selectable(client, monkeypatch) -> None:
    from tests.support.fake_servers import FakeLLMServers

    fake = FakeLLMServers()
    monkeypatch.setattr("reelforge.models.llm_discovery.hardware", lambda reserve: {
        "gpu": "RTX 3050", "vram_total_gb": 6.0, "vram_free_gb": 5.0, "budget_gb": 5.2, "ram_gb": 16.0,
        "gpu_available": True})
    fake.add_lm("qwen-27b")
    fake.add_lm("unsloth/qwen3.5-4b", loaded=True)
    client.put("/api/settings", json={"openai_compat_url": fake.lmstudio_url})
    stage = next(s for s in client.get("/api/models/workflow").json()["stages"] if s["key"] == "script_model")
    server = {o["name"]: o for o in stage["options"] if o["format"] == "openai_compat"}
    assert set(server) == {"qwen-27b", "unsloth/qwen3.5-4b"} and server["unsloth/qwen3.5-4b"]["compatible"]
    gguf = next(o for o in stage["options"] if o["format"] == "gguf")        # the file on disk
    assert gguf["compatible"] and any("LM Studio" in w for w in gguf["warnings"])
    r = client.put("/api/models/workflow", json={"model_map": {"script_model": "openai:unsloth/qwen3.5-4b"}})
    assert r.status_code == 200, r.text
    sm = resolve_stage_models(client.rf.settings(), None, client.rf.db).sm
    assert sm.llm.backend == "openai_compat" and sm.llm.model == "unsloth/qwen3.5-4b"   # never ""
    fake.stop()


def _gguf_llm(client, stem: str) -> dict:
    return next(m for m in client.rf.scanner.list("llm") if m["format"] == "gguf" and stem in m["path"])


def test_gguf_script_model_runs_through_lm_studio_when_it_serves_the_file(client, env) -> None:
    from tests.support.fake_servers import FakeLLMServers

    fake = FakeLLMServers()
    fake.add_lm("qwen2.5-7b-instruct")                    # LM Studio id of qwen2.5-7b-instruct-Q4_K_M.gguf
    client.put("/api/settings", json={"openai_compat_url": fake.lmstudio_url, "ollama_url": "http://127.0.0.1:9"})
    rec = _gguf_llm(client, "qwen2.5-7b")
    assert client.put("/api/models/workflow", json={"model_map": {"script_model": rec["id"]}}).status_code == 200
    res = resolve_stage_models(client.rf.settings(), None, client.rf.db, env=env, auto_llm=True)
    assert (res.sm.llm.backend, res.sm.llm.model) == ("openai_compat", "qwen2.5-7b-instruct")
    assert any("served by LM Studio" in w for w in res.warnings)
    fake.stop()


def test_gguf_script_model_is_imported_into_ollama_once(client, env) -> None:
    from reelforge.models.gguf_llm import ollama_tag
    from tests.support.fake_servers import FakeLLMServers

    fake = FakeLLMServers()                                   # LM Studio offers nothing that matches
    client.put("/api/settings", json={"openai_compat_url": fake.lmstudio_url, "ollama_url": fake.ollama_url})
    rec = _gguf_llm(client, "qwen2.5-7b")
    client.put("/api/models/workflow", json={"model_map": {"script_model": rec["id"]}})
    before = Path(rec["path"]).read_bytes()
    # preflight / run start: nothing is copied yet, the plan says it will be
    res = resolve_stage_models(client.rf.settings(), None, client.rf.db, env=env, auto_llm=True)
    assert res.sm.llm.backend == "ollama" and res.bindings[0]["import_pending"] and not fake.blobs
    # the script stage: imported once, then reused
    res = resolve_stage_models(client.rf.settings(), None, client.rf.db, env=env, auto_llm=True, import_gguf=True)
    tag = ollama_tag(rec["path"])
    assert (res.sm.llm.backend, res.sm.llm.model) == ("ollama", tag)
    assert len(fake.created) == 1 and fake.created[0]["files"] == {Path(rec["path"]).name: next(iter(fake.blobs))}
    assert list(fake.blobs.values()) == [len(before)] and Path(rec["path"]).read_bytes() == before  # read-only
    res = resolve_stage_models(client.rf.settings(), None, client.rf.db, env=env, auto_llm=True, import_gguf=True)
    assert len(fake.created) == 1 and "imported earlier" in " ".join(res.warnings)
    fake.stop()


def test_gguf_script_model_without_any_server_explains_what_to_start(client, env) -> None:
    client.put("/api/settings", json={"openai_compat_url": "http://127.0.0.1:9/v1", "ollama_url": "http://127.0.0.1:9"})
    rec = _gguf_llm(client, "qwen2.5-7b")
    client.put("/api/models/workflow", json={"model_map": {"script_model": rec["id"]}})
    res = resolve_stage_models(client.rf.settings(), None, client.rf.db, env=env, auto_llm=True)  # not fatal yet
    assert any("needs LM Studio or Ollama" in w for w in res.warnings)
    with pytest.raises(ModelNotConfigured) as exc:
        resolve_stage_models(client.rf.settings(), None, client.rf.db, env=env, auto_llm=True, import_gguf=True)
    assert exc.value.code == "gguf_unavailable"


def test_save_load_and_resolve_all_five_stages(client) -> None:
    m = ids(client)
    r = client.put("/api/models/workflow", json={"model_map": m})
    assert r.status_code == 200, r.text
    reloaded = client.get("/api/models/workflow").json()          # persisted
    assert reloaded["global_map"] == m and reloaded["resolved"]["ok"], reloaded["resolved"]
    sm = resolve_stage_models(client.rf.settings(), None, client.rf.db).sm
    assert sm.llm.backend == "ollama" and sm.llm.model == "qwen3:4b"
    assert sm.tts.backend == "kokoro_onnx" and sm.tts.model_path.endswith("kokoro-v1.0.onnx")
    assert sm.tts.voices_path.endswith("voices-v1.0.bin")
    assert sm.image.template == "flux_schnell_gguf_t2i" and sm.image.models["unet_name"].endswith(".gguf")
    # companions (VAE, T5, CLIP-L) are filled from the registry without manual steps
    assert sm.image.models["vae_name"] == "ae.safetensors" and sm.image.models["clip_name2"] == "clip_l.safetensors"
    assert sm.video.backend == "comfyui" and sm.video.template == "wan22_ti2v_5b_gguf_i2v"
    assert sm.video.models["vae_name"] == "wan2.2_vae.safetensors"
    assert sm.align.backend == "faster_whisper" and sm.align.model_path.endswith("faster-whisper-base")


def test_none_disables_optional_stages_and_sdxl_switches_template(client) -> None:
    m = ids(client)
    sdxl = model(client, family="sdxl")["id"]
    client.put("/api/models/workflow", json={"model_map": {**m, "keyframes_model": sdxl, "motion_model": NONE,
                                                           "caption_model": NONE}})
    sm = resolve_stage_models(client.rf.settings(), None, client.rf.db).sm
    assert sm.image.template == "sdxl_t2i" and "ckpt_name" in sm.image.models and "unet_name" not in sm.image.models
    assert sm.video.backend == "none" and sm.align.backend == "script"


def test_precedence_global_project_run(client) -> None:
    m = ids(client)
    sdxl = model(client, family="sdxl")["id"]
    client.put("/api/models/workflow", json={"model_map": m})
    slug = client.post("/api/projects", json={"name": "History", "preset": "history"}).json()["project"]["slug"]
    r = client.put("/api/models/workflow", json={"model_map": {"keyframes_model": sdxl}, "scope": "project",
                                                 "project": slug})
    assert r.status_code == 200 and r.json()["project_map"] == {"keyframes_model": sdxl}
    app, cfg, db = client.rf.settings(), client.rf.projects.get_config(slug), client.rf.db
    assert resolve_stage_models(app, None, db).sm.image.template == "flux_schnell_gguf_t2i"      # global
    assert resolve_stage_models(app, cfg, db).sm.image.template == "sdxl_t2i"                    # project wins
    flux = m["keyframes_model"]
    assert resolve_stage_models(app, cfg, db, {"keyframes_model": flux}).sm.image.template == "flux_schnell_gguf_t2i"  # run wins


def test_missing_or_moved_model_fails_with_advice(client) -> None:
    m = ids(client)
    app = client.rf.settings()
    app.model_map = StageModelMap(voice_model="gone", keyframes_model=m["keyframes_model"])
    save_app_settings(client.rf.db, app)
    with pytest.raises(ModelNotConfigured) as ei:
        resolve_stage_models(client.rf.settings(), None, client.rf.db)
    assert "not in the model registry" in ei.value.message and ei.value.advice
    # model file deleted after assignment
    app.model_map = StageModelMap(caption_model=m["caption_model"])
    save_app_settings(client.rf.db, app)
    import shutil
    from pathlib import Path

    shutil.rmtree(Path(model(client, family="faster_whisper")["path"]))
    with pytest.raises(ModelNotConfigured, match="no longer exists"):
        resolve_stage_models(client.rf.settings(), None, client.rf.db)


def test_presets_round_trip(client) -> None:
    m = ids(client)
    client.put("/api/models/workflow", json={"model_map": m})
    client.put("/api/models/stages/image", json={"config": {"steps": 6, "cfg": 1.0, "sampler": "euler"}})
    r = client.post("/api/models/workflow/presets", json={"name": "Quality FLUX", "description": "6 steps"})
    assert r.status_code == 200 and "Quality FLUX" in r.json()["presets"]
    saved = r.json()["presets"]["Quality FLUX"]
    assert saved["model_map"] == m and saved["stage_models"]["image"]["steps"] == 6
    # change everything, then load the preset back
    sdxl = model(client, family="sdxl")["id"]
    client.put("/api/models/workflow", json={"model_map": {"keyframes_model": sdxl, "motion_model": NONE}})
    client.put("/api/models/stages/image", json={"config": {"steps": 20}})
    r = client.post("/api/models/workflow/presets/Quality FLUX/apply", json={})
    assert r.status_code == 200, r.text
    assert client.get("/api/models/workflow").json()["global_map"]["keyframes_model"] == m["keyframes_model"]
    assert client.rf.settings().stage_models.image.steps == 6
    assert client.delete("/api/models/workflow/presets/Quality FLUX").json()["presets"] == {}
    assert client.post("/api/models/workflow/presets/nope/apply", json={}).status_code == 404
    assert client.post("/api/models/workflow/presets", json={"name": ""}).status_code == 422


def test_legacy_mock_settings_are_migrated(env, db) -> None:
    from reelforge.settings_store import load_app_settings

    db.set_setting("app_settings", {"mode": "mock", "encoder": "h264_nvenc",
                                    "stage_models": {"llm": {"backend": "mock", "model": "x"}, "image": {"backend": "mock"},
                                                     "video": {"backend": "mock"}}})
    app = load_app_settings(db)
    assert not hasattr(app, "mode") and app.stage_models.llm.backend == "ollama"
    assert app.stage_models.llm.model == "x" and app.stage_models.video.backend == "none"
    assert app.stage_models.image.backend == "comfyui"


# ----------------------------------------------------------------- the pipeline really uses them
@needs_ffmpeg
def test_each_stage_runs_its_assigned_model(client, env, db, queue, projects, fake_backends) -> None:
    m = ids(client)
    sdxl = model(client, family="sdxl")["id"]
    client.put("/api/models/workflow", json={"model_map": {**m, "keyframes_model": sdxl}})
    slug, sid = make_story(projects, auto_approve=True, motion_mode="ai_all")
    runner = PipelineRunner(env, db, queue, projects)
    job = queue.enqueue(slug, sid, "pipeline", {"until_stage": "motion"})
    assert run_until_idle(runner, queue) == "completed"
    assert fake_backends["llm"]["backend"] == "ollama" and fake_backends["llm"]["model"] == "qwen3:4b"
    assert fake_backends["tts"]["model_path"].endswith("kokoro-v1.0.onnx")
    assert fake_backends["image"]["template"] == "sdxl_t2i"
    assert fake_backends["image"]["models"]["ckpt_name"].endswith("sdxl_lightning_4step.safetensors")
    assert fake_backends["video"]["backend"] == "comfyui" and fake_backends["video"]["template"].startswith("wan22")
    events = [e for e in client.get(f"/api/jobs/{job['id']}/events").json() if e["event"] == "models.plan"]
    assert events and {b["key"] for b in events[0]["data"]["bindings"]} == set(m)

    # a per-run map overrides the saved one for that job only
    job2 = queue.enqueue(slug, sid, "pipeline", {"from_stage": "keyframes", "until_stage": "keyframes",
                                                 "model_map": {"keyframes_model": m["keyframes_model"],
                                                               "motion_model": NONE}})
    assert run_until_idle(runner, queue) == "completed"
    assert fake_backends["image"]["template"] == "flux_schnell_gguf_t2i"
    plan2 = next(e for e in client.get(f"/api/jobs/{job2['id']}/events").json() if e["event"] == "models.plan")
    motion = next(b for b in plan2["data"]["bindings"] if b["key"] == "motion_model")
    assert motion["model_id"] == NONE and motion["backend"] == "none"
    assert client.rf.settings().model_map.keyframes_model == sdxl and job2["id"] != job["id"]


def test_unassigned_real_stage_fails_loudly_not_silently(env, db, queue, projects) -> None:
    """No fake backends, no models configured: the first stage must fail with advice (no simulated output)."""
    from reelforge.settings_store import patch_app_settings

    patch_app_settings(db, {"ollama_url": "http://127.0.0.1:9", "openai_compat_url": "http://127.0.0.1:9/v1"})  # no servers
    slug, sid = make_story(projects)
    runner = PipelineRunner(env, db, queue, projects)
    job = queue.enqueue(slug, sid, "pipeline", {"until_stage": "script"})
    assert run_until_idle(runner, queue) == "failed"
    err = queue.get(job["id"])["error"]
    assert err["code"] in ("model_not_configured", "backend_unavailable") and err["advice"], err
    assert "LM Studio" in err["message"] and "Ollama" in err["message"]          # not an Ollama-only message
    st = projects.stories(slug).read_state(sid)
    assert st.stages["script"].status == "failed"
    assert projects.stories(slug).read_script(sid) is None


def test_settings_default_models_are_real_backends() -> None:
    s = AppSettings()
    assert (s.stage_models.llm.backend, s.stage_models.tts.backend, s.stage_models.image.backend) == (
        "ollama", "kokoro_onnx", "comfyui")
    assert not hasattr(s, "mode")
