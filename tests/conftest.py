from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reelforge.config import Settings  # noqa: E402
from reelforge.db import Database  # noqa: E402
from reelforge.jobs.queue import JobQueue  # noqa: E402
from reelforge.projects.manager import ProjectManager  # noqa: E402

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg/ffprobe not installed")


@pytest.fixture()
def env(tmp_path: Path) -> Settings:
    s = Settings(
        home=tmp_path, projects_dir=tmp_path / "projects", data_dir=tmp_path / "data", models_dir=tmp_path / "models",
        frontend_dist=tmp_path / "dist", autostart_worker=False, open_browser=False,
        offline=False, port=8000, host="127.0.0.1",
    )
    s.ensure_dirs()
    return s


@pytest.fixture()
def db(env: Settings) -> Database:
    return Database(env.db_path)


@pytest.fixture()
def queue(db: Database) -> JobQueue:
    return JobQueue(db)


@pytest.fixture()
def projects(env: Settings) -> ProjectManager:
    return ProjectManager(env.projects_path)


@pytest.fixture()
def fake_backends(monkeypatch):
    """Drive the real pipeline with deterministic fake model backends (no GPU / models needed).

    Only the *model* backends are replaced; FFmpeg assembly, captions, QC, export, the job queue, the
    model-map resolution and the encoder planner all run for real."""
    from reelforge.backends.registry import BackendFactory
    from reelforge.pipeline import runner as runner_mod

    from .support.fake_backends import FakeImage, FakeLLM, FakeTTS, FakeVideo

    seen: dict[str, dict] = {}  # stage -> the resolved stage settings its backend was built from

    def llm(self):
        seen["llm"] = self.sm.llm.model_dump()
        return FakeLLM()

    def tts(self):
        seen["tts"] = self.sm.tts.model_dump()
        return FakeTTS()

    def image(self):
        seen["image"] = self.sm.image.model_dump()
        return FakeImage(0.0, self.story_type)

    def video(self):
        seen["video"] = self.sm.video.model_dump()
        if self.sm.video.backend == "none":
            return None
        return FakeVideo(self.ffmpeg)

    monkeypatch.setattr(BackendFactory, "llm", llm)
    monkeypatch.setattr(BackendFactory, "tts", tts)
    monkeypatch.setattr(BackendFactory, "image", image)
    monkeypatch.setattr(BackendFactory, "video", video)

    real_script = runner_mod.STAGE_FUNCS["script"]

    def script_with_brief(ctx):
        FakeLLM.current_brief = ctx.brief
        return real_script(ctx)

    monkeypatch.setitem(runner_mod.STAGE_FUNCS, "script", script_with_brief)
    return seen
