"""Story folders inside a project: projects/<slug>/stories/story_NNN/."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..errors import NotFound, ValidationFailed
from ..schemas.brief import Brief
from ..schemas.script import Script
from ..schemas.state import StoryState, Timeline
from ..security import validate_story_id
from ..util.atomic import atomic_write_json, read_json
from ..util.locks import file_lock
from ..util.timefmt import now_iso

STORY_SUBDIRS = ("audio", "images", "clips", "subtitles", "final", "logs", "temp")
_STORY_DIR_RE = re.compile(r"^story_(\d{3,5})$")


@dataclass(frozen=True)
class StoryPaths:
    root: Path

    @property
    def story_id(self) -> str:
        return self.root.name

    @property
    def brief(self) -> Path:
        return self.root / "brief.json"

    @property
    def script(self) -> Path:
        return self.root / "script.json"

    @property
    def state(self) -> Path:
        return self.root / "state.json"

    @property
    def timeline(self) -> Path:
        return self.root / "timeline.json"

    @property
    def lock(self) -> Path:
        return self.root / ".story.lock"

    @property
    def audio(self) -> Path:
        return self.root / "audio"

    @property
    def images(self) -> Path:
        return self.root / "images"

    @property
    def clips(self) -> Path:
        return self.root / "clips"

    @property
    def subtitles(self) -> Path:
        return self.root / "subtitles"

    @property
    def final(self) -> Path:
        return self.root / "final"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def temp(self) -> Path:
        return self.root / "temp"

    @property
    def events_file(self) -> Path:
        return self.logs / "events.jsonl"

    @property
    def pipeline_log(self) -> Path:
        return self.logs / "pipeline.log"

    @property
    def project_dir(self) -> Path:
        return self.root.parent.parent

    def ensure(self) -> None:
        for d in STORY_SUBDIRS:
            (self.root / d).mkdir(parents=True, exist_ok=True)

    def rel(self, p: Path) -> str:
        return Path(p).resolve().relative_to(self.root.resolve()).as_posix()


def _validated(model, data: Any, what: str):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ValidationFailed(f"{what} is invalid: {exc.errors()[0].get('msg', exc)}",
                               details={"errors": exc.errors(include_url=False)})


class StoryStore:
    def __init__(self, project_dir: Path, project_slug: str) -> None:
        self.project_dir = Path(project_dir)
        self.project = project_slug
        self.dir = self.project_dir / "stories"

    # ------------------------------------------------------------ discovery
    def ids(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        out = [d.name for d in self.dir.iterdir() if d.is_dir() and _STORY_DIR_RE.match(d.name)]
        return sorted(out, key=lambda n: int(n.split("_")[1]))

    def paths(self, story_id: str, *, must_exist: bool = True) -> StoryPaths:
        validate_story_id(story_id)
        p = StoryPaths(self.dir / story_id)
        if must_exist and not p.root.is_dir():
            raise NotFound(f"Story '{story_id}' does not exist in project '{self.project}'.")
        return p

    def exists(self, story_id: str) -> bool:
        try:
            return self.paths(story_id).root.is_dir()
        except Exception:
            return False

    # --------------------------------------------------------------- create
    def create(self, brief: Brief) -> str:
        self.dir.mkdir(parents=True, exist_ok=True)
        existing = [int(i.split("_")[1]) for i in self.ids()]
        n = (max(existing) if existing else 0) + 1
        while True:
            sid = f"story_{n:03d}"
            root = self.dir / sid
            try:
                root.mkdir(parents=False, exist_ok=False)
                break
            except FileExistsError:
                n += 1
        paths = StoryPaths(root)
        paths.ensure()
        now = now_iso()
        brief = brief.model_copy(update={"created_at": now, "updated_at": now})
        atomic_write_json(paths.brief, brief)
        atomic_write_json(paths.state, StoryState(story_id=sid, project=self.project, updated_at=now))
        return sid

    # ------------------------------------------------------------ brief/script
    def read_brief(self, story_id: str) -> Brief:
        p = self.paths(story_id)
        data = read_json(p.brief)
        if data is None:
            raise NotFound(f"{story_id} has no brief.json")
        return _validated(Brief, data, "brief.json")

    def write_brief(self, story_id: str, brief: Brief) -> Brief:
        p = self.paths(story_id)
        old = read_json(p.brief, {}) or {}
        brief = brief.model_copy(update={"created_at": old.get("created_at") or now_iso(), "updated_at": now_iso()})
        with file_lock(p.lock):
            atomic_write_json(p.brief, brief)
        return brief

    def read_script(self, story_id: str) -> Script | None:
        p = self.paths(story_id)
        data = read_json(p.script)
        if data is None:
            return None
        return _validated(Script, data, "script.json")

    def write_script(self, story_id: str, script: Script) -> Script:
        p = self.paths(story_id)
        script = script.model_copy(update={"updated_at": now_iso()})
        with file_lock(p.lock):
            atomic_write_json(p.script, script)
        return script

    # ----------------------------------------------------------------- state
    def read_state(self, story_id: str) -> StoryState:
        p = self.paths(story_id)
        data = read_json(p.state)
        if data is None:
            return StoryState(story_id=story_id, project=self.project)
        try:
            return StoryState.model_validate(data)
        except ValidationError:
            # Corrupted state: start fresh but keep a backup for inspection.
            backup = p.state.with_suffix(".corrupt.json")
            try:
                os.replace(p.state, backup)
            except OSError:
                pass
            return StoryState(story_id=story_id, project=self.project)

    def write_state(self, story_id: str, state: StoryState) -> None:
        p = self.paths(story_id)
        state.updated_at = now_iso()
        atomic_write_json(p.state, state)

    def update_state(self, story_id: str, fn: Callable[[StoryState], None]) -> StoryState:
        p = self.paths(story_id)
        with file_lock(p.lock):
            state = self.read_state(story_id)
            fn(state)
            self.write_state(story_id, state)
        return state

    def read_timeline(self, story_id: str) -> Timeline | None:
        data = read_json(self.paths(story_id).timeline)
        if data is None:
            return None
        try:
            return Timeline.model_validate(data)
        except ValidationError:
            return None

    def write_timeline(self, story_id: str, timeline: Timeline) -> None:
        atomic_write_json(self.paths(story_id).timeline, timeline)

    # --------------------------------------------------------------- summary
    def summary(self, story_id: str) -> dict[str, Any]:
        p = self.paths(story_id)
        brief = read_json(p.brief, {}) or {}
        script = read_json(p.script, None)
        state = self.read_state(story_id)
        title = (script or {}).get("title") or brief.get("title") or _first_words(brief.get("idea", ""))
        final_video = p.final / "reel.mp4"
        thumb = p.final / "thumbnail.jpg"
        first_image = p.images / "scene_01.png"
        poster = None
        if thumb.is_file():
            poster = "final/thumbnail.jpg"
        elif first_image.is_file():
            poster = "images/scene_01.png"
        try:
            mtime = max(f.stat().st_mtime for f in (p.brief, p.state, p.script) if f.exists())
        except ValueError:
            mtime = p.root.stat().st_mtime
        return {
            "id": story_id,
            "project": self.project,
            "title": title,
            "idea": brief.get("idea", "")[:240],
            "story_type": brief.get("story_type"),
            "target_duration_s": brief.get("target_duration_s"),
            "status": story_status(state, script is not None, final_video.is_file()),
            "has_script": script is not None,
            "has_final": final_video.is_file(),
            "poster": poster,
            "scene_count": len((script or {}).get("scenes", [])),
            "created_at": brief.get("created_at"),
            "updated_at": mtime,
            "exported_at": state.exported_at,
            "last_job_id": state.last_job_id,
        }

    def list(self) -> list[dict[str, Any]]:
        out = []
        for sid in self.ids():
            try:
                out.append(self.summary(sid))
            except Exception:  # pragma: no cover - skip broken folders, never crash listings
                continue
        return out


def _first_words(text: str, n: int = 8) -> str:
    w = text.split()
    return " ".join(w[:n]) + ("…" if len(w) > n else "")


def story_status(state: StoryState, has_script: bool, has_final: bool) -> str:
    st = state.stages
    if state.exported_at:
        return "exported"
    if any(s.status == "running" for s in st.values()):
        return "running"
    if st.get("final_review") and st["final_review"].status == "awaiting_approval":
        return "awaiting_final_review"
    if st.get("script_review") and st["script_review"].status == "awaiting_approval":
        return "awaiting_script_approval"
    if any(s.status == "failed" for s in st.values()):
        return "failed"
    if any(s.status == "blocked" for s in st.values()):
        return "blocked"
    if has_final:
        return "ready"
    if has_script:
        return "scripted"
    return "draft"
