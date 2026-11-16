"""Disk footprint of ReelForge's own data (models, generated stories, caches), cached briefly."""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_cache: dict[str, tuple[float, int]] = {}
TTL = 20.0


def dir_bytes(path: Path, *, skip: set[str] | None = None) -> int:
    """Total size of regular files under ``path`` (symlinks are not followed)."""
    total = 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if skip and e.name in skip:
                                continue
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def cached(key: str, fn) -> int:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < TTL:
            return hit[1]
    value = fn()
    with _lock:
        _cache[key] = (now, value)
    return value


def invalidate() -> None:
    with _lock:
        _cache.clear()


def story_dirs(projects_root: Path) -> list[Path]:
    out: list[Path] = []
    if not projects_root.is_dir():
        return out
    for proj in projects_root.iterdir():
        sd = proj / "stories"
        if sd.is_dir() and not proj.is_symlink():
            out += [d for d in sd.iterdir() if d.is_dir() and not d.is_symlink()]
    return out


def breakdown(projects_root: Path, cache_dir: Path, models_bytes: int) -> dict[str, Any]:
    stories = story_dirs(projects_root)
    stories_bytes = cached("stories", lambda: sum(dir_bytes(d, skip={"temp"}) for d in stories))
    temp_bytes = cached("temp", lambda: sum(dir_bytes(d / "temp") for d in stories if (d / "temp").is_dir())
                        + (dir_bytes(cache_dir) if cache_dir.is_dir() else 0))
    exports = cached("exports", lambda: sum(dir_bytes(p / "output") for p in projects_root.iterdir()
                                            if (p / "output").is_dir()) if projects_root.is_dir() else 0)
    return {"models_bytes": models_bytes, "stories_bytes": stories_bytes, "stories_count": len(stories),
            "exports_bytes": exports, "temp_bytes": temp_bytes}


def clear_temp(projects_root: Path, cache_dir: Path, busy: set[tuple[str, str]]) -> dict[str, Any]:
    """Delete every story's temp/ (cached segments, concat lists) and data/cache. Stories with a running job
    are left alone. Nothing the user made (audio, images, clips, final video, exports) is touched."""
    freed, cleaned, skipped = 0, 0, 0
    for sd in story_dirs(projects_root):
        key = (sd.parent.parent.name, sd.name)
        if key in busy:
            skipped += 1
            continue
        t = sd / "temp"
        if t.is_dir():
            freed += dir_bytes(t)
            shutil.rmtree(t, ignore_errors=True)
            t.mkdir(exist_ok=True)
            cleaned += 1
    if cache_dir.is_dir():
        freed += dir_bytes(cache_dir)
        for child in cache_dir.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except OSError:
                    pass
    invalidate()
    return {"freed_bytes": freed, "stories_cleaned": cleaned, "skipped_active": skipped}
