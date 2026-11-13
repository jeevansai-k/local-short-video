"""Read-only folder browser for picking model folders (lists directory names only)."""

from __future__ import annotations

import os
import string
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from ...errors import NotFound, ValidationFailed
from ...models.detectors import COMFY_FOLDERS
from ..state import AppState, get_state

router = APIRouter(tags=["filesystem"])
MAX_ENTRIES = 500


def _roots() -> list[dict[str, str]]:
    home = Path.home()
    out = [{"label": "Home", "path": str(home)}]
    for name in ("Desktop", "Documents", "Downloads"):
        p = home / name
        if p.is_dir():
            out.append({"label": name, "path": str(p)})
    if sys.platform.startswith("win"):
        drives = []
        if hasattr(os, "listdrives"):
            try:
                drives = list(os.listdrives())  # Python 3.12+
            except OSError:
                drives = []
        if not drives:
            drives = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
        out += [{"label": f"Drive {d[:2]}", "path": d} for d in drives]
    else:
        out.append({"label": "/", "path": "/"})
        for m in ("/mnt", "/media", "/data"):
            if Path(m).is_dir():
                out.append({"label": m, "path": m})
    return out


@router.get("/fs/roots")
def roots(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return {"roots": _roots(), "models_dir": str(state.env.models_path)}


@router.get("/fs/browse")
def browse(path: str) -> dict[str, Any]:
    p = Path(os.path.expandvars(path or "")).expanduser()
    if not p.is_absolute():
        raise ValidationFailed("Give a full folder path.")
    if not p.is_dir():
        raise NotFound(f"Folder not found: {p}")
    dirs: list[dict[str, Any]] = []
    hidden = 0
    model_files = 0
    try:
        with os.scandir(p) as it:
            for i, e in enumerate(it):
                if i > 5000:
                    break
                try:
                    if e.is_dir():
                        if e.name.startswith(".") or e.name.startswith("$"):
                            hidden += 1
                            continue
                        dirs.append({"name": e.name, "path": e.path,
                                     "models_hint": e.name in COMFY_FOLDERS or e.name in ("models", "manifests", "blobs")})
                    elif e.name.lower().endswith((".gguf", ".safetensors", ".onnx", ".ckpt", ".sft")):
                        model_files += 1
                except OSError:
                    continue
    except PermissionError:
        raise ValidationFailed(f"No permission to read {p}.")
    dirs.sort(key=lambda d: d["name"].lower())
    parent = str(p.parent) if p.parent != p else None
    return {"path": str(p), "parent": parent, "dirs": dirs[:MAX_ENTRIES], "truncated": len(dirs) > MAX_ENTRIES,
            "hidden": hidden, "model_files_here": model_files}
