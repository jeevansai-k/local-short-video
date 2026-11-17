"""Find model folders without asking: LM Studio's models folder (from its own settings file) and ComfyUI's
``models`` folder (from Settings → Managed ComfyUI or a standard install), plus folders of paths saved in Settings."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from ..schemas.settings import AppSettings

log = logging.getLogger(__name__)


def _lmstudio_settings_files() -> list[Path]:
    home = Path.home()
    return [home / ".lmstudio" / "settings.json", home / ".cache" / "lm-studio" / "settings.json",
            Path(os.environ.get("APPDATA", home)) / "LM Studio" / "settings.json"]


def lmstudio_models_dirs() -> list[Path]:
    """LM Studio's downloads folder (where it keeps GGUF models), as configured in its settings.json."""
    found: list[Path] = []

    def visit(obj: Any, key: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                visit(v, k)
        elif isinstance(obj, str) and any(t in key.lower() for t in ("downloadsfolder", "modelsfolder", "modelsdir")):
            p = Path(os.path.expandvars(obj)).expanduser()
            if p.is_dir():
                found.append(p)
    for f in _lmstudio_settings_files():
        try:
            visit(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    home = Path.home()
    for default in (home / ".lmstudio" / "models", home / ".cache" / "lm-studio" / "models"):
        if default.is_dir():
            found.append(default)
    out, seen = [], set()
    for p in found:
        r = str(p.resolve())
        if r not in seen:
            seen.add(r)
            out.append(Path(r))
    return out


def comfyui_models_dir(app: AppSettings) -> Path | None:
    from ..runtime.services import comfy_command

    cands: list[Path] = []
    if app.comfyui.cwd.strip():
        cwd = Path(app.comfyui.cwd).expanduser()
        cands += [cwd / "models", cwd / "ComfyUI" / "models"]
    cmd = comfy_command(app)
    if cmd:
        argv, cwd = cmd
        cands.append(Path(cwd) / "models")
        cands += [Path(a).expanduser().parent / "models" for a in argv if a.endswith("main.py") and Path(a).is_absolute()]
    home = Path.home()
    cands += [home / "AI" / "ComfyUI_windows_portable" / "ComfyUI" / "models", Path("C:/ComfyUI_windows_portable/ComfyUI/models")]
    for c in cands:
        if (c / "checkpoints").is_dir() or (c / "unet").is_dir() or (c / "diffusion_models").is_dir():
            return c
    return None


def auto_register(scanner: Any, app: AppSettings) -> list[str]:
    """Register every discoverable model folder not covered yet. Returns the folders added (never raises)."""
    added: list[str] = []
    dirs = lmstudio_models_dirs()
    comfy = comfyui_models_dir(app)
    if comfy:
        dirs.append(comfy)
    for d in dirs:
        try:
            if scanner.covering_folder(d) is None:
                scanner.add_folder(str(d), "LM Studio models" if comfy != d else "ComfyUI models")
                added.append(str(d))
        except Exception as exc:  # unreadable / unmounted: skip silently, it is only a convenience
            log.debug("auto_register %s: %s", d, exc)
    sm = app.stage_models
    added += scanner.ensure_registered([sm.tts.model_path, sm.tts.voices_path, sm.align.model_path])
    return added
