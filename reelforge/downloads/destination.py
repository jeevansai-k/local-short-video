"""Download destinations: any folder the user can write to.

There is deliberately no allow-list of folders. What is checked instead:

* the path is a real, absolute folder path (not a drive/filesystem root, not an existing file),
* missing parent folders are created (``mkdir -p``),
* the folder is writable *in practice* (a temporary file is created and removed),
* there is enough free disk space on that volume (size + 5 % + 1 GiB).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from ..errors import DiskFull, ValidationFailed

GIB = 1024**3


def resolve_directory(folder: str, default_root: Path) -> Path:
    """Expand ``~`` / environment variables; a relative path is placed under ``default_root``."""
    raw = (folder or "").strip().strip('"').strip("'")
    if not raw or "\x00" in raw:
        raise ValidationFailed("Choose a destination folder.")
    p = Path(os.path.expandvars(raw)).expanduser()
    if not p.is_absolute():
        p = default_root / p
    return Path(os.path.abspath(p)).resolve()


def _nearest_existing(p: Path) -> Path:
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def needed_bytes(size: int | None) -> int:
    return int(size * 1.05 + GIB) if size else 0


def inspect_directory(path: Path, size: int | None = None) -> dict[str, Any]:
    """Non-destructive report used by the UI while the user types a path."""
    problems: list[str] = []
    exists = path.exists()
    anc = _nearest_existing(path)
    if path == Path(path.anchor):
        problems.append("That is a drive / filesystem root. Choose a folder.")
    if exists and not path.is_dir():
        problems.append("That path is a file, not a folder.")
    elif not anc.is_dir():
        problems.append(f"{anc} is not a folder.")
    writable = os.access(anc, os.W_OK | os.X_OK) if anc.is_dir() else False
    if anc.is_dir() and not writable:
        problems.append(f"No permission to write in {anc}.")
    free = None
    try:
        free = shutil.disk_usage(anc).free
    except OSError:
        pass
    need = needed_bytes(size)
    enough = True if free is None or not need else free >= need
    if not enough:
        problems.append(f"Not enough disk space: {need / GIB:.1f} GB needed, {(free or 0) / GIB:.1f} GB free.")
    return {"path": str(path), "exists": exists, "will_create": not exists, "writable": writable,
            "free_bytes": free, "needed_bytes": need or None, "enough_space": enough, "problems": problems,
            "ok": not problems}


def ensure_directory(path: Path, size: int | None = None) -> Path:
    """Validate, create (``mkdir -p``) and prove writability. Raises with an actionable message."""
    report = inspect_directory(path, size)
    if not report["enough_space"]:
        raise DiskFull(report["problems"][-1])
    if report["problems"]:
        raise ValidationFailed(report["problems"][0], details=report)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValidationFailed(f"Cannot create {path}: {exc.strerror or exc}. Choose a folder you can write to.",
                               details=report) from exc
    try:
        with tempfile.NamedTemporaryFile(dir=path, prefix=".reelforge_write_test_"):
            pass
    except OSError as exc:
        raise ValidationFailed(f"Cannot write to {path}: {exc.strerror or exc}. Choose a folder you can write to.",
                               details=report) from exc
    return path
