"""Full-script fast track: parse locally, skip script + approval, start at the voiceover."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.llm.fullscript import looks_like_full_script, parse_full_script
from reelforge.pipeline.fullscript import SKIP_MESSAGE
from reelforge.pipeline.runner import PipelineRunner

from .conftest import needs_ffmpeg
from .test_pipeline_queue import run_until_idle

SCRIPT = ("Title: The Night Guard\n\n[Scene 1]\nThe museum was silent. Every light was off.\n\n"
          "[Scene 2]\nThen a statue moved. He froze, and his heart began to pound.\n\n"
          "Scene 3: Morning came and nothing was out of place. Nothing at all.")


def test_parser_layouts() -> None:
    p = parse_full_script(SCRIPT)
    assert p.method == "markers" and p.title == "The Night Guard" and len(p.scenes) == 3
    assert p.scenes[0] == "The museum was silent. Every light was off."          # words untouched, markers removed
    assert "Scene" not in " ".join(p.scenes) and "Title" not in " ".join(p.scenes)

    ts = parse_full_script("0:00 Hello there everybody welcome back\n0:05 - 0:11 Today we look at something strange\n"
                           "[0:11] And it ends here.")
    assert ts.method == "timestamps" and ts.hints == [5.0, 6.0, None] and len(ts.scenes) == 3

    para = parse_full_script("First paragraph with enough words to stand alone for sure.\n\nOk.\n\n"
                             "Third paragraph is also long enough to be its own scene here.")
    assert para.method == "paragraphs" and len(para.scenes) == 2 and para.scenes[1].startswith("Ok. Third")

    long_one = " ".join(f"Sentence number {i} has a handful of words." for i in range(30))
    assert parse_full_script(long_one, 45).method == "sentences"
    huge = "\n\n".join(f"Paragraph {i} carries a reasonable number of words for one scene." for i in range(60))
    assert len(parse_full_script(huge).scenes) <= 24                                # capped, not truncated
    assert " ".join(parse_full_script(huge).scenes).count("Paragraph") == 60


def test_detection() -> None:
    assert not looks_like_full_script("a surprising fact about gpus")
    assert not looks_like_full_script("The haunted lighthouse that blinks in morse code")
    assert looks_like_full_script(SCRIPT) and looks_like_full_script("0:00 hi there\n0:05 more text here")
    assert looks_like_full_script("One.\n\nTwo.\n\nThree.")


@pytest.fixture()
def client(env):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        yield c


def create(client, **brief):
    slug = client.post("/api/projects", json={"name": "Horror Stories", "preset": "horror"}).json()["project"]["slug"]
    r = client.post(f"/api/projects/{slug}/stories", json={"idea": SCRIPT, "input_mode": "full_script",
                                                           "target_duration_s": 30, **brief})
    assert r.status_code == 200, r.text
    return slug, r.json()


def test_creating_a_full_script_story_skips_script_and_approval_without_any_model(client) -> None:
    slug, d = create(client)
    sid = d["summary"]["id"]
    assert [s["narration"] for s in d["script"]["scenes"]][0].startswith("The museum was silent")
    assert d["script"]["title"] == "The Night Guard" and d["script"]["generated_by"]["backend"] == "user"
    stages = d["state"]["stages"]
    assert stages["script"]["status"] == "skipped" and stages["script"]["message"] == SKIP_MESSAGE
    assert stages["script_review"]["status"] == "skipped" and stages["script_review"]["message"] == SKIP_MESSAGE
    assert d["state"]["approvals"]["script"]["by"] == "user_script" and d["state"]["approvals"]["script"]["approved"]
    # nothing needs a language model: no confirmation, no heavy stage in the preflight
    pf = client.post(f"/api/projects/{slug}/stories/{sid}/preflight", json={"from_stage": "voiceover"}).json()
    assert pf["stages"][0]["stage"] == "voiceover"
    full = client.post(f"/api/projects/{slug}/stories/{sid}/preflight", json={}).json()
    script_stage = next(s for s in full["stages"] if s["stage"] == "script")
    assert script_stage["backend"] is None and "as written" in script_stage["note"]


@needs_ffmpeg
def test_full_script_runs_from_voiceover_and_never_calls_the_llm(client, env, fake_backends, monkeypatch) -> None:
    from reelforge.backends.registry import BackendFactory

    called: list[str] = []
    monkeypatch.setattr(BackendFactory, "llm", lambda self: called.append("llm") or pytest.fail("LLM was called"))
    slug, d = create(client, auto_approve=False)
    sid = d["summary"]["id"]
    st = client.rf
    r = client.post(f"/api/projects/{slug}/stories/{sid}/run", json={"from_stage": "voiceover", "until_stage": "keyframes"})
    assert r.status_code == 200 and r.json()["job"]["plan"]["from_stage"] == "voiceover"
    runner = PipelineRunner(env, st.db, st.queue, st.projects)
    assert run_until_idle(runner, st.queue) == "completed"
    state = st.projects.stories(slug).read_state(sid)
    assert called == []
    assert state.stages["voiceover"].status == "done" and state.stages["keyframes"].status == "done"
    assert state.stages["script"].status == "skipped" and state.stages["script_review"].status == "skipped"
    started = [s for s in ("script", "script_review", "voiceover", "timing", "keyframes") if state.stages[s].attempts]
    assert started == ["voiceover", "timing", "keyframes"]                    # execution began at the voiceover


@needs_ffmpeg
def test_running_the_whole_pipeline_also_bypasses_script_stages(client, env, fake_backends) -> None:
    """Even a run from the very start (brief) never stops at the script or its approval."""
    slug, d = create(client)
    sid = d["summary"]["id"]
    st = client.rf
    job = st.queue.enqueue(slug, sid, "pipeline", {"until_stage": "timing"})
    runner = PipelineRunner(env, st.db, st.queue, st.projects)
    assert run_until_idle(runner, st.queue) == "completed"
    state = st.projects.stories(slug).read_state(sid)
    assert state.stages["script"].status == "skipped" and state.stages["script"].message.startswith(SKIP_MESSAGE)
    assert state.stages["script_review"].status == "skipped" and state.stages["timing"].status == "done"
    assert st.queue.get(job["id"])["status"] == "completed"                   # never parked at awaiting_approval


def test_editing_the_script_later_still_works(client) -> None:
    slug, d = create(client)
    sid = d["summary"]["id"]
    first = d["script"]["scenes"][0]["id"]
    r = client.patch(f"/api/projects/{slug}/stories/{sid}/scenes/{first}", json={"narration": "A new opening line."})
    assert r.status_code == 200 and r.json()["script"]["scenes"][0]["narration"] == "A new opening line."
    st = client.get(f"/api/projects/{slug}/stories/{sid}").json()["state"]
    assert st["approvals"]["script"]["approved"]                                # user edits keep the approval valid


def test_full_script_image_prompt_has_no_doubled_punctuation() -> None:
    from reelforge.pipeline.fullscript import build_script
    from reelforge.schemas.brief import Brief

    s = build_script(Brief(idea="[Scene 1]\nThe museum was silent.\n\n[Scene 2]\nThen it moved!", input_mode="full_script",
                           visual_style="dark film still"))
    assert s.scenes[0].image_prompt == "The museum was silent, dark film still"
    assert s.scenes[1].image_prompt == "Then it moved, dark film still"
