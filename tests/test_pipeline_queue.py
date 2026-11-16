from __future__ import annotations

import threading
import time

import pytest

from reelforge.errors import Conflict
from reelforge.jobs.queue import JobQueue
from reelforge.pipeline.gates import approve, is_approved
from reelforge.pipeline.runner import PipelineRunner
from reelforge.schemas.brief import brief_with_defaults
from reelforge.schemas.script import Script

from .conftest import needs_ffmpeg


def make_story(projects, idea="A night guard notices the statues move every morning.", **extra):
    cfg = projects.create("Horror Stories", "horror") if not projects.exists("horror_stories") else \
        projects.get_config("horror_stories")
    b = brief_with_defaults({"idea": idea, "target_duration_s": 20, **extra}, cfg.defaults)
    return cfg.slug, projects.stories(cfg.slug).create(b)


# ------------------------------------------------------------------- queue
def test_queue_claim_is_atomic_and_one_job_per_story(queue: JobQueue) -> None:
    a = queue.enqueue("p", "story_001", "pipeline", {})
    with pytest.raises(Conflict):
        queue.enqueue("p", "story_001", "pipeline", {})
    queue.enqueue("p", "story_002", "pipeline", {})
    claimed: list[str] = []

    def worker() -> None:
        while True:
            j = queue.claim("w")
            if j is None:
                return
            claimed.append(j["id"])
    ts = [threading.Thread(target=worker) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(claimed) == sorted({*claimed}) and len(claimed) == 2  # no job claimed twice
    assert queue.get(a["id"])["status"] == "running"


def test_queue_controls_and_recovery(queue: JobQueue) -> None:
    j = queue.enqueue("p", "s1", "pipeline", {})
    queue.request(j["id"], "pause")
    assert queue.get(j["id"])["status"] == "paused"
    queue.request(j["id"], "resume")
    claimed = queue.claim("w1")
    assert claimed["id"] == j["id"]
    queue.request(j["id"], "pause")
    assert queue.control(j["id"]) == "pause"
    queue.request(j["id"], "cancel")
    assert queue.get(j["id"])["status"] == "cancelling" and queue.control(j["id"]) == "cancel"
    j2 = queue.enqueue("p", "s2", "pipeline", {})
    queue.claim("w2")
    queue.update(j2["id"], current_stage="keyframes")
    assert queue.recover_interrupted("w2") == 1
    assert queue.get(j2["id"])["status"] == "interrupted"
    queue.request(j2["id"], "retry")
    j2b = queue.get(j2["id"])
    assert j2b["status"] == "queued" and j2b["plan"]["from_stage"] == "keyframes" and j2b["attempt"] == 1
    with pytest.raises(Conflict):
        queue.request(j2["id"], "resume")


# ---------------------------------------------------------------- pipeline
def run_until_idle(runner: PipelineRunner, queue: JobQueue) -> str:
    status = "idle"
    while True:
        j = queue.claim("test")
        if j is None:
            return status
        status = runner.run(j)


@needs_ffmpeg
def test_full_pipeline_resume_and_regenerate(env, db, queue, projects, fake_backends) -> None:
    slug, sid = make_story(projects, music={"enabled": True, "track": "builtin:dark_drone"})
    runner = PipelineRunner(env, db, queue, projects)
    store = projects.stories(slug)
    job = queue.enqueue(slug, sid, "pipeline", {})
    assert run_until_idle(runner, queue) == "awaiting_approval"
    assert queue.get(job["id"])["current_stage"] == "script_review"
    script = store.read_script(sid)
    assert isinstance(script, Script) and len(script.scenes) >= 3

    approve(store, sid, "script")
    queue.requeue(job["id"])
    assert run_until_idle(runner, queue) == "awaiting_approval"
    st = store.read_state(sid)
    assert st.stages["assembly"].status == "done" and st.stages["quality_check"].status == "done"
    paths = store.paths(sid)
    assert (paths.final / "reel.mp4").is_file() and (paths.final / "qc_report.json").is_file()
    assert len(list(paths.images.glob("scene_*.png"))) == len(script.scenes)
    fp_before = {k: v.fingerprint for k, v in st.stages["keyframes"].items.items()}
    mtimes = {p.name: p.stat().st_mtime_ns for p in paths.images.glob("scene_*.png")}

    # regenerate only scene 2's image (new seed) -> only that file changes
    data = script.model_dump(mode="json")
    data["scenes"][1]["seed"] = 424242
    store.write_script(sid, Script.model_validate(data))
    time.sleep(0.01)
    queue.requeue(job["id"], plan_update={"from_stage": "keyframes"})
    assert run_until_idle(runner, queue) == "awaiting_approval"
    st2 = store.read_state(sid)
    changed = [k for k, v in st2.stages["keyframes"].items.items() if v.fingerprint != fp_before[k]]
    assert changed == [script.scenes[1].id]
    new_mtimes = {p.name: p.stat().st_mtime_ns for p in paths.images.glob("scene_*.png")}
    assert [n for n in mtimes if mtimes[n] != new_mtimes[n]] == ["scene_02.png"]
    assert not is_approved(store, sid, "final")  # re-rendered video needs a new approval

    approve(store, sid, "final")
    queue.requeue(job["id"], plan_update={"from_stage": "final_review"})
    assert run_until_idle(runner, queue) == "completed"
    out = list((paths.project_dir / "output").glob("*.mp4"))
    assert len(out) == 1 and store.read_state(sid).exported_at
    assert (paths.final / "publish.txt").read_text(encoding="utf-8").strip()
    assert (paths.logs / "pipeline.log").is_file() and (paths.logs / "events.jsonl").is_file()


def test_auto_approve_and_cancel(env, db, queue, projects, fake_backends) -> None:
    slug, sid = make_story(projects, auto_approve=True)
    runner = PipelineRunner(env, db, queue, projects)
    job = queue.enqueue(slug, sid, "pipeline", {"until_stage": "timing"})
    assert run_until_idle(runner, queue) == "completed"
    st = projects.stories(slug).read_state(sid)
    assert st.approvals["script"].by == "auto" and st.stages["timing"].status == "done"
    # cancellation is honoured at the next checkpoint
    queue2 = queue
    j = queue2.enqueue(slug, sid, "pipeline", {"from_stage": "voiceover", "until_stage": "keyframes"})
    claimed = queue2.claim("t")
    queue2.update(j["id"], control="cancel")
    assert runner.run(claimed) == "cancelled"
    assert queue2.get(j["id"])["status"] == "cancelled"
    assert job["id"] != j["id"]


def test_missing_script_fails_with_advice(env, db, queue, projects) -> None:
    slug, sid = make_story(projects)
    runner = PipelineRunner(env, db, queue, projects)
    j = queue.enqueue(slug, sid, "pipeline", {"from_stage": "voiceover", "until_stage": "voiceover"})
    assert runner.run(queue.claim("t")) == "failed"
    err = queue.get(j["id"])["error"]
    assert "no script" in err["message"].lower()
    assert projects.stories(slug).read_state(sid).stages["voiceover"].status == "failed"
