"""Stale text-model protection: live discovery, risk labels, test ping, sanitizer, use-for-all, crash recovery."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.models import llm_discovery as ld
from reelforge.pipeline.runner import PipelineRunner
from tests.support.fake_servers import FakeLLMServers
from tests.support.fake_writer import mock_script_json

from .test_pipeline_queue import make_story, run_until_idle

DEAD = "qwen3.8-27b-uncensored"
GOOD = "qwen3.5-4b"
HW = {"gpu": "RTX 3050", "vram_total_gb": 6.0, "vram_free_gb": 5.0, "budget_gb": 5.2, "ram_gb": 16.0,
      "gpu_available": True}


@pytest.fixture()
def servers(monkeypatch):
    monkeypatch.setattr(ld, "hardware", lambda reserve: HW)
    s = FakeLLMServers()
    yield s
    s.stop()


@pytest.fixture()
def client(env, servers):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        c.put("/api/settings", json={"openai_compat_url": servers.lmstudio_url, "ollama_url": servers.ollama_url})
        yield c


# ---------------------------------------------------------------- estimates
def test_size_estimates_and_risk_labels() -> None:
    assert ld.estimate_params_b("unsloth/qwen3.5-4b") == 4 and ld.estimate_params_b("qwen3.8-27b-uncensored") == 27
    assert ld.estimate_params_b("gemma-270m") == 0.27 and ld.estimate_params_b("4.0B") == 4.0
    assert ld.estimate_params_b("llama-3") is None
    four = ld.estimate_vram_gb(4, "qwen3.5-4b", "Q4_K_M")
    big = ld.estimate_vram_gb(27, DEAD, "Q4_K_M")
    assert four == 3.2 and big > 15
    assert ld.risk_for(four, 5.2) == "safe" and ld.risk_for(big, 5.2) == "high" and ld.risk_for(7.0, 5.2) == "tight"
    assert "Safe for RTX 3050" in ld._label(4, four, "safe", "RTX 3050")
    assert ld._label(27, big, "high", "RTX 3050").endswith("High OOM Risk")
    assert ld.estimate_vram_gb(7, "x-q8_0") > ld.estimate_vram_gb(7, "x-q4_k_m") > 0     # quantisation matters
    assert ld.is_load_failure('Failed to load model "x". signal=SIGSEGV') and not ld.is_load_failure("bad request")


# ---------------------------------------------------------------- discovery + ping
def test_discovery_lists_both_servers_with_state_and_risk(client, servers) -> None:
    servers.add_lm(DEAD)
    servers.add_lm(GOOD, loaded=True)
    servers.ollama_models = [{"name": "qwen3:4b", "details": {"parameter_size": "4.0B", "quantization_level": "Q4_K_M"}}]
    servers.ollama_loaded = ["qwen3:4b"]
    found = client.get("/api/llm/models").json()
    by = {m["model"]: m for m in found["models"]}
    assert by[GOOD]["provider"] == "lmstudio" and by[GOOD]["loaded"] is True and by[GOOD]["risk"] == "safe"
    assert by[DEAD]["loaded"] is False and by[DEAD]["risk"] == "high" and "High OOM Risk" in by[DEAD]["label"]
    assert by["qwen3:4b"]["provider"] == "ollama" and by["qwen3:4b"]["loaded"] is True
    assert found["providers"]["lmstudio"]["reachable"] and found["providers"]["ollama"]["reachable"]
    assert found["suggested"] in (f"openai:{GOOD}", "ollama:qwen3:4b")                   # never the 27B


def test_discovery_falls_back_to_v1_models_and_reports_unreachable(client, servers) -> None:
    servers.native_api = False
    servers.add_lm(GOOD)
    by = {m["model"]: m for m in client.get("/api/llm/models").json()["models"]}
    assert by[GOOD]["loaded"] is None                                                      # llama.cpp: no load state
    client.put("/api/settings", json={"openai_compat_url": "http://127.0.0.1:9/v1"})        # nothing listens there
    found = client.get("/api/llm/models").json()
    assert found["providers"]["lmstudio"]["reachable"] is False


def test_test_model_ping_reports_success_and_crash(client, servers) -> None:
    servers.add_lm(GOOD)
    servers.add_lm(DEAD)
    servers.fail_models = {DEAD}
    ok = client.post("/api/llm/test", json={"model_id": f"openai:{GOOD}"}).json()
    assert ok["ok"] and ok["status"] == 200 and ok["latency_ms"] >= 0
    assert servers.chat_requests[-1]["max_tokens"] == 1 and servers.chat_requests[-1]["model"] == GOOD
    bad = client.post("/api/llm/test", json={"model_id": f"openai:{DEAD}"}).json()
    assert not bad["ok"] and bad["status"] == 400 and bad["load_failure"] and "SIGSEGV" in bad["error"]
    assert client.post("/api/llm/test", json={"model_id": "somefile.gguf"}).status_code == 422


# ---------------------------------------------------------------- sanitizer
def test_sanitizer_migrates_a_dead_model_in_every_place(client, servers) -> None:
    servers.add_lm(GOOD, loaded=True)                          # the 27B is NOT installed any more
    st = client.rf
    slug = client.post("/api/projects", json={"name": "History", "preset": "history"}).json()["project"]["slug"]
    client.put("/api/settings", json={"stage_models": {"llm": {"backend": "openai_compat", "model": DEAD}}})
    client.put("/api/models/stages/llm", json={"config": {"backend": "openai_compat", "model": DEAD},
                                               "scope": "project", "project": slug})
    app = st.settings()
    app.model_map.script_model = f"openai:{DEAD}"
    from reelforge.settings_store import save_app_settings
    save_app_settings(st.db, app)
    cfg = st.projects.get_config(slug)
    cfg.model_map = {"script_model": f"openai:{DEAD}", "voice_model": "abc"}
    st.projects.save_config(slug, cfg)
    sid = st.projects.stories(slug).create(__import__("reelforge.schemas.brief", fromlist=["Brief"]).Brief(idea="x y z"))
    job = st.queue.enqueue(slug, sid, "pipeline", {"model_map": {"script_model": f"openai:{DEAD}"}})
    st.queue.set_status(job["id"], "failed", message="boom")

    changes = client.post("/api/llm/sanitize").json()["changes"]
    scopes = {(c["scope"], c["field"]) for c in changes}
    assert {("all projects", "script_model"), ("all projects", "llm.model"), (f"project {slug}", "script_model"),
            (f"project {slug}", "llm.model"), (f"job {job['id']}", "script_model")} <= scopes
    assert all(c["to"] == GOOD or c["to"] == f"openai:{GOOD}" for c in changes)
    app = st.settings()
    assert app.model_map.script_model == f"openai:{GOOD}" and app.stage_models.llm.model == GOOD
    cfg = st.projects.get_config(slug)
    assert cfg.model_map == {"script_model": f"openai:{GOOD}", "voice_model": "abc"}     # other stages untouched
    assert cfg.stage_models["llm"]["model"] == GOOD
    assert st.queue.get(job["id"])["plan"]["model_map"]["script_model"] == f"openai:{GOOD}"
    assert DEAD not in str(st.db.query("SELECT plan FROM jobs")) + str(st.settings().model_dump())
    assert client.post("/api/llm/sanitize").json()["changes"] == []                       # idempotent
    assert client.get("/api/llm/sanitizer-report").json()["report"]


def test_sanitizer_clears_when_server_has_no_models_and_leaves_unreachable_alone(client, servers) -> None:
    client.put("/api/settings", json={"stage_models": {"llm": {"backend": "openai_compat", "model": DEAD}}})
    changes = client.post("/api/llm/sanitize").json()["changes"]          # server reachable but lists nothing
    assert changes and changes[0]["to"] == "(cleared)" and client.rf.settings().stage_models.llm.model == ""
    client.put("/api/settings", json={"stage_models": {"llm": {"backend": "openai_compat", "model": DEAD}},
                                      "openai_compat_url": "http://127.0.0.1:9/v1"})
    assert client.post("/api/llm/sanitize").json()["changes"] == []       # unknown != dead
    assert client.rf.settings().stage_models.llm.model == DEAD


def test_startup_runs_the_sanitizer(env, servers) -> None:
    from reelforge.db import Database
    from reelforge.schemas.settings import AppSettings
    from reelforge.settings_store import save_app_settings

    servers.add_lm(GOOD)
    db = Database(env.db_path)
    app = AppSettings(openai_compat_url=servers.lmstudio_url)
    app.stage_models.llm.backend, app.stage_models.llm.model = "openai_compat", DEAD
    save_app_settings(db, app)
    with TestClient(create_app(env, start_worker=False), base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/settings").json()["settings"]["stage_models"]["llm"]["model"] == GOOD


# ---------------------------------------------------------------- end to end
def test_selected_model_is_what_the_server_receives_and_a_crash_can_be_recovered(
        client, servers, env, db, queue, projects) -> None:
    servers.add_lm(DEAD)
    servers.add_lm(GOOD, loaded=True)
    servers.fail_models = {DEAD}
    slug, sid = make_story(projects)
    servers.script_json = mock_script_json(projects.stories(slug).read_brief(sid))
    st = client.rf
    runner = PipelineRunner(env, st.db, st.queue, st.projects)

    # 1) the big model is selected: LM Studio crashes while loading it -> a clear, recoverable failure
    client.put("/api/models/workflow", json={"model_map": {"script_model": f"openai:{DEAD}"}})
    job = st.queue.enqueue(slug, sid, "pipeline", {"until_stage": "script"})
    assert run_until_idle(runner, st.queue) == "failed"
    err = st.queue.get(job["id"])["error"]
    assert err["code"] == "llm_load_failed" and DEAD in err["message"] and "SIGSEGV" in err["message"]
    assert err["details"]["model"] == DEAD and err["advice"]
    assert [r["model"] for r in servers.chat_requests] == [DEAD]                           # no pointless retry

    # 2) recover: pick the small model + retry the failed stage in one call, progress kept
    r = client.post("/api/llm/use-for-all", json={"model_id": f"openai:{GOOD}", "retry_job_id": job["id"]}).json()
    assert r["saved"] and r["retried"] and r["name"] == GOOD
    assert st.queue.get(job["id"])["status"] == "queued"
    assert run_until_idle(runner, st.queue) == "completed"
    sent = {req["model"] for req in servers.chat_requests[1:]}
    assert sent == {GOOD}                                                                 # "model": "qwen3.5-4b"
    assert projects.stories(slug).read_script(sid) is not None

    # 3) it is persisted: a fresh settings read (like a page reload / restart) still says the 4B
    assert client.get("/api/models/workflow").json()["global_map"]["script_model"] == f"openai:{GOOD}"
    assert st.settings().stage_models.llm.model == ""                                    # no shadow copy left behind


def test_a_change_made_while_a_job_waits_is_picked_up_by_the_next_stage(client, servers, env, projects) -> None:
    servers.add_lm(DEAD)
    servers.add_lm(GOOD)
    slug, sid = make_story(projects)
    servers.script_json = mock_script_json(projects.stories(slug).read_brief(sid))
    st = client.rf
    runner = PipelineRunner(env, st.db, st.queue, st.projects)
    client.put("/api/models/workflow", json={"model_map": {"script_model": f"openai:{DEAD}"}})
    ctx = runner.build_context(st.queue.enqueue(slug, sid, "pipeline", {"until_stage": "script"}))   # snapshot: 27B
    assert ctx.sm.llm.model == DEAD
    client.put("/api/models/workflow", json={"model_map": {"script_model": f"openai:{GOOD}"}})        # user changes it
    runner._refresh_models(ctx, "script")                                                             # stage starts
    assert ctx.sm.llm.model == GOOD and ctx.factory.sm.llm.model == GOOD


# ---------------------------------------------------------------- nothing assigned: LM Studio works like Ollama
def test_unassigned_script_model_is_taken_from_lm_studio_or_ollama(client, servers, env, projects) -> None:
    """No model chosen anywhere: the script stage must not insist on Ollama - it uses what is installed."""
    servers.add_lm("big-27b")                          # not safe for 6 GB: must never be auto-picked
    servers.add_lm(GOOD, loaded=True)
    slug, sid = make_story(projects)
    servers.script_json = mock_script_json(projects.stories(slug).read_brief(sid))
    st = client.rf
    assert st.settings().model_map.script_model is None and st.settings().stage_models.llm.model == ""
    runner = PipelineRunner(env, st.db, st.queue, st.projects)
    job = st.queue.enqueue(slug, sid, "pipeline", {"until_stage": "script"})
    assert run_until_idle(runner, st.queue) == "completed"
    assert {r["model"] for r in servers.chat_requests} == {GOOD}                       # LM Studio, the small loaded model
    events = [e for e in client.get(f"/api/jobs/{job['id']}/events").json() if e["event"] == "models.plan"]
    auto = next(b for b in events[0]["data"]["bindings"] if b["key"] == "script_model")
    assert auto["auto"] and auto["name"] == GOOD and auto["backend"] == "openai_compat"
    assert st.settings().model_map.script_model is None                                 # nothing was saved behind your back
    pf = client.post(f"/api/projects/{slug}/stories/{sid}/preflight", json={"regenerate_script": True}).json()
    script = next(s for s in pf["stages"] if s["stage"] == "script")
    assert script["backend"] == "openai_compat" and script["model"] == GOOD and not script["blocking"]


def test_unassigned_script_model_prefers_ollama_when_only_ollama_has_one(client, servers, env, projects) -> None:
    servers.ollama_models = [{"name": "qwen3:4b", "details": {"parameter_size": "4.0B", "quantization_level": "Q4_K_M"}}]
    slug, sid = make_story(projects)
    st = client.rf
    res = __import__("reelforge.models.workflow", fromlist=["x"]).resolve_stage_models(
        st.settings(), st.projects.get_config(slug), st.db, env=env, auto_llm=True)
    assert res.sm.llm.backend == "ollama" and res.sm.llm.model == "qwen3:4b"
    assert any("no model was chosen" in w for w in res.warnings)


def test_an_explicit_choice_is_never_overridden_by_the_auto_pick(client, servers, env, projects) -> None:
    servers.add_lm(GOOD, loaded=True)
    servers.add_lm("other-7b")
    slug, _ = make_story(projects)
    client.put("/api/models/workflow", json={"model_map": {"script_model": "openai:other-7b"}})
    st = client.rf
    from reelforge.models.workflow import resolve_stage_models
    res = resolve_stage_models(st.settings(), st.projects.get_config(slug), st.db, env=env, auto_llm=True)
    assert res.sm.llm.model == "other-7b" and not any(b.get("auto") for b in res.bindings)
