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
        frontend_dist=tmp_path / "dist", mock_delay_scale=0.0, autostart_worker=False, open_browser=False,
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
