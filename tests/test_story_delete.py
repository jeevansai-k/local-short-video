"""Story deletion: any state, aborts the job, removes DB rows and files, stays inside the story's own folder."""

from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.pipeline.runner import PipelineRunner

from .conftest import needs_ffmpeg
from .test_pipeline_queue import make_story, run_until_idle


@pytest.fixture()
def client(env):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        yield c


def story(client, idea="A lighthouse keeper hears knocking from inside the lamp."):
    slug = "horror_stories"
    if not client.rf.projects.exists(slug):
        client.post("/api/projects", json={"name": "Horror Stories", "preset": "horror"})
    sid = client.post(f"/api/projects/{slug}/stories", json={"idea": idea, "target_duration_s": 20}
                      ).json()["summary"]["id"]
    return slug, sid


def story_ids(client, slug) -> list[str]:
    return [s["id"] for s in client.get(f"/api/projects/{slug}/stories").json()]


@needs_ffmpeg
def test_deleting_a_completed_story_removes_record_files_exports_and_jobs(client, env, fake_backends) -> None:
    st = client.rf
    slug, sid = make_story(st.projects, auto_approve=True)
    keep_slug, keep = make_story(st.projects, idea="A different story that must survive the deletion.",
                                 auto_approve=True)
    assert slug == keep_slug and sid != keep
    runner = PipelineRunner(env, st.db, st.queue, st.projects)
    job = st.queue.enqueue(slug, sid, "pipeline", {})
    assert run_until_idle(runner, st.queue) == "completed"
    paths = st.projects.stories(slug).paths(sid)
    out_dir = paths.project_dir / "output"
    assert list(paths.audio.glob("*.wav")) and list(paths.images.glob("*.png")) and (paths.final / "reel.mp4").is_file()
    assert [f for f in out_dir.iterdir() if f"_{sid}_" in f.name]
    other_export = out_dir / "2026-01-01_story_0099_other.mp4"        # another story's export: never touched
    other_export.write_bytes(b"x")
    keep_paths = st.projects.stories(slug).paths(keep)

    r = client.delete(f"/api/projects/{slug}/stories/{sid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deleted"] and body["freed_bytes"] > 10_000 and body["jobs_removed"] == 1
    assert {"mp4", "srt", "jpg", "txt"} <= {n.rsplit(".", 1)[-1] for n in body["removed_exports"]}
    assert not paths.root.exists() and not [f for f in out_dir.iterdir() if f"_{sid}_" in f.name]
    assert other_export.exists() and keep_paths.root.is_dir()
    assert sid not in story_ids(client, slug) and keep in story_ids(client, slug)
    assert st.queue.get(job["id"]) is None
    assert st.db.query("SELECT 1 FROM job_events WHERE job_id=?", (job["id"],)) == []
    assert client.get(f"/api/projects/{slug}/stories/{sid}").status_code == 404
    assert client.delete(f"/api/projects/{slug}/stories/{sid}").status_code == 404


def test_deleting_a_failed_story_and_keeping_exports_when_asked(client) -> None:
    slug, sid = story(client)
    st = client.rf
    job = st.queue.enqueue(slug, sid, "pipeline", {})
    st.queue.claim("w")
    st.queue.set_status(job["id"], "failed", message="LLM crashed")
    out = st.projects.stories(slug).paths(sid).project_dir / "output"
    out.mkdir(exist_ok=True)
    export = out / f"2026-01-01_{sid}_title.mp4"
    export.write_bytes(b"video")
    r = client.delete(f"/api/projects/{slug}/stories/{sid}", params={"delete_exports": "false"})
    assert r.status_code == 200 and r.json()["removed_exports"] == []
    assert export.exists() and sid not in story_ids(client, slug) and st.queue.get(job["id"]) is None


def test_deleting_aborts_a_running_job_first(client) -> None:
    slug, sid = story(client)
    st = client.rf
    job = st.queue.enqueue(slug, sid, "pipeline", {})
    st.queue.claim("w")                                                    # status: running
    seen: dict[str, str] = {}

    def fake_worker() -> None:                                             # honours the cancel like the real runner
        end = time.time() + 10
        while time.time() < end:
            if st.queue.control(job["id"]) == "cancel":
                seen["control"] = "cancel"
                time.sleep(0.4)
                st.queue.set_status(job["id"], "cancelled", message="Cancelled", control=None)
                return
            time.sleep(0.05)
    t = threading.Thread(target=fake_worker)
    t.start()
    r = client.delete(f"/api/projects/{slug}/stories/{sid}")
    t.join()
    assert r.status_code == 200 and seen["control"] == "cancel"            # the worker was told to stop, then we deleted
    assert sid not in story_ids(client, slug) and st.queue.get(job["id"]) is None


def test_deleting_is_confined_to_the_story_folder(client, tmp_path) -> None:
    slug, sid = story(client)
    st = client.rf
    # a story id that is a prefix of another must not catch the other's exports
    out = st.projects.stories(slug).paths(sid).project_dir / "output"
    out.mkdir(exist_ok=True)
    (out / f"2026-01-01_{sid}0_x.mp4").write_bytes(b"x")                   # e.g. story_0010 for story_001
    # a symlinked story folder pointing outside the project is refused and the target survives
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep me")
    link = st.projects.stories(slug).dir / "story_077"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    r = client.delete(f"/api/projects/{slug}/stories/story_077")
    assert r.status_code in (404, 422) and (outside / "keep.txt").read_text() == "keep me"
    assert client.delete(f"/api/projects/{slug}/stories/{sid}").status_code == 200
    assert (out / f"2026-01-01_{sid}0_x.mp4").exists()
    assert client.delete(f"/api/projects/{slug}/stories/..%2F..%2Fx").status_code in (404, 405, 422)
    assert st.projects.exists(slug) and (outside / "keep.txt").exists()                  # traversal touched nothing
