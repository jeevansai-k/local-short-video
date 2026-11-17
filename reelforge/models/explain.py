"""Explain, in plain words, why a path did not produce a model (so the user is never left with "nothing found")."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .detectors import PICKLE_EXT, WEIGHT_EXT

MODEL_HINT = ("Kokoro voice: kokoro-v1.0.onnx + voices-v1.0.bin · Piper voice: voice.onnx + voice.onnx.json · "
              "Whisper: a folder with model.bin + config.json + vocabulary/tokenizer · FLUX / Wan: .gguf · SDXL / SD 1.5: .safetensors")


def _listing(d: Path, limit: int = 12) -> str:
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return ""
    shown = ", ".join(names[:limit]) + (f" … (+{len(names) - limit} more)" if len(names) > limit else "")
    return f" It contains: {shown}." if names else " The folder is empty."


def explain_path(p: Path) -> list[str]:
    """Reasons ``p`` was not recognised as a model. Never raises."""
    try:
        if not p.exists():
            parent = p.parent
            why = [f"Nothing exists at {p}."]
            if not parent.exists():
                top = next((a for a in parent.parents if a.exists()), None)
                why.append(f"The folder {parent} does not exist" + (f" (the deepest existing folder is {top})." if top else "."))
                if sys.platform.startswith("linux") and str(p).startswith(("/mnt/", "/media/")):
                    why.append("Is the drive mounted and readable by this user? Open it once in the file manager, or mount it, "
                               "then try again.")
            else:
                why.append("Check the spelling of the file name." + _listing(parent))
            return why
        if not os.access(p, os.R_OK):
            return [f"No permission to read {p}. Fix the permissions or mount options (the drive must be readable by your user)."]
        if p.is_file():
            ext = p.suffix.lower()
            if ext not in WEIGHT_EXT:
                return [f"{p.name} is not a model file type ({ext or 'no extension'}).", MODEL_HINT]
            if ext == ".onnx":
                sibs = set(os.listdir(p.parent))
                return [f"{p.name} was read but is not recognised as a voice model: it is not named / placed like Kokoro "
                        "('kokoro' in the file or folder name, or a voices-*.bin next to it) and has no "
                        f"'{p.name}.json' next to it (Piper).",
                        "Fix: rename the file to kokoro-v1.0.onnx, or put voices-v1.0.bin in the same folder "
                        + ("(a voices file was not found there)." if not any(s.lower().startswith("voices") for s in sibs) else "."),
                        MODEL_HINT]
            if ext in PICKLE_EXT:
                return [f"{p.name} is a pickle-style file (.{ext.lstrip('.')}) smaller than 1 MB or not a known model layout; "
                        "ReelForge never loads those. Use a .safetensors / .gguf version.", MODEL_HINT]
            return [f"{p.name} could not be identified (unknown architecture or unreadable header).", MODEL_HINT]
        return [f"No model was recognised in the folder {p}.{_listing(p)}", MODEL_HINT]
    except OSError as exc:
        return [f"Cannot read {p}: {exc.strerror or exc}."]
