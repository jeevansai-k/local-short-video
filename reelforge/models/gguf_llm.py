"""Run a GGUF *file* as the script model, through LM Studio or Ollama.

1. LM Studio already serves it (the file lives in LM Studio's models folder) -> use LM Studio's model id.
2. Ollama already has it (imported earlier as ``rf-<file name>``) -> use that tag.
3. Ollama is running -> import the file once (``POST /api/blobs`` + ``POST /api/create``; Ollama keeps a copy) and use it.
4. Otherwise: a clear error saying what to start.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from ..errors import ModelNotConfigured
from ..schemas.settings import AppSettings
from ..security import check_engine_url

log = logging.getLogger(__name__)
QUANT_SUFFIX = re.compile(r"[-_.](?:ud[-_])?(?:i?q\d[a-z0-9_]*|f16|bf16|f32|fp16|mxfp4)$", re.I)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def ollama_tag(path: str) -> str:
    stem = re.sub(r"[^a-z0-9._-]+", "-", Path(path).stem.lower()).strip("-.")[:60] or "model"
    return f"rf-{stem}"


def match_lmstudio(rec: dict[str, Any], lm_models: list[dict[str, Any]]) -> str | None:
    """LM Studio id for this file: exact name match first (with / without quant suffix), then a unique partial match."""
    stem = Path(rec["path"]).stem
    keys = {_norm(stem), _norm(QUANT_SUFFIX.sub("", stem)), _norm(rec.get("name") or "")} - {""}
    ids = [m["model"] for m in lm_models]
    for mid in ids:
        tail = mid.split("/")[-1].split("@")[0]
        if _norm(tail) in keys or _norm(mid) in keys:
            return mid
    def close(mid: str, k: str) -> bool:
        tail = _norm(mid.split("/")[-1].split("@")[0])
        return len(k) >= 5 and len(tail) >= 5 and (k in tail or tail in k)
    partial = [mid for mid in ids if any(close(mid, k) for k in keys)]
    return partial[0] if len(partial) == 1 else None


def _sha256(path: Path, on_progress: Callable[[float], None] | None = None) -> str:
    h = hashlib.sha256()
    total = max(1, path.stat().st_size)
    done = 0
    with open(path, "rb") as f:
        while chunk := f.read(8 * 1024 * 1024):
            h.update(chunk)
            done += len(chunk)
            if on_progress:
                on_progress(done / total)
    return h.hexdigest()


def import_into_ollama(rec: dict[str, Any], app: AppSettings, env: Settings,
                       on_progress: Callable[[str], None] | None = None) -> str:
    """Create an Ollama model from the GGUF file. Ollama stores its own copy (it never modifies the original)."""
    path = Path(rec["path"])
    tag = ollama_tag(str(path))
    base = check_engine_url(app.ollama_url, allow_remote=env.allow_remote_backends, what="Ollama")
    note = on_progress or (lambda m: None)
    note(f"Hashing {path.name} for Ollama…")
    digest = "sha256:" + _sha256(path)
    with httpx.Client(timeout=httpx.Timeout(30.0, read=1800.0, write=1800.0), trust_env=False) as c:
        if c.head(f"{base}/api/blobs/{digest}").status_code != 200:
            note(f"Copying {path.name} into Ollama ({path.stat().st_size / 1024**3:.1f} GB, one time)…")

            def chunks():
                with open(path, "rb") as f:
                    while b := f.read(8 * 1024 * 1024):
                        yield b
            r = c.post(f"{base}/api/blobs/{digest}", content=chunks())
            if r.status_code >= 400:
                raise ModelNotConfigured(f"Ollama refused the GGUF upload ({r.status_code}): {r.text[:200]}",
                                         code="gguf_unavailable")
        note(f"Registering {tag} in Ollama…")
        r = c.post(f"{base}/api/create", json={"model": tag, "files": {path.name: digest}, "stream": False})
        if r.status_code >= 400:  # very old Ollama: Modelfile with a server-side path
            r = c.post(f"{base}/api/create", json={"name": tag, "modelfile": f"FROM {path}", "stream": False})
        if r.status_code >= 400:
            raise ModelNotConfigured(f"Ollama could not create a model from {path.name}: {r.text[:300]}",
                                     code="gguf_unavailable", advice=["Update Ollama to a recent version, or load the file in LM Studio instead."])
    return tag


def resolve_gguf(rec: dict[str, Any], app: AppSettings, env: Settings, *, allow_import: bool,
                 on_progress: Callable[[str], None] | None = None) -> tuple[str, str, str, bool]:
    """Returns (backend, model, note, import_pending)."""
    from .llm_discovery import discover

    found = discover(app, env)
    lm = [m for m in found["models"] if m["provider"] == "lmstudio"]
    ol = [m for m in found["models"] if m["provider"] == "ollama"]
    name = Path(rec["path"]).name
    hit = match_lmstudio(rec, lm)
    if hit:
        return "openai_compat", hit, f"{name} is served by LM Studio as '{hit}'.", False
    tag = ollama_tag(rec["path"])
    if any(m["model"].split(":")[0] == tag for m in ol):
        return "ollama", tag, f"{name} runs in Ollama as '{tag}' (imported earlier).", False
    if found["providers"]["ollama"]["reachable"]:
        if not allow_import:
            return "ollama", tag, f"{name} will be imported into Ollama as '{tag}' when the run starts (one-time copy).", True
        tag = import_into_ollama(rec, app, env, on_progress)
        return "ollama", tag, f"{name} was imported into Ollama as '{tag}' (one time) and is used from there.", False
    raise ModelNotConfigured(
        f"The GGUF file {name} needs LM Studio or Ollama to run, and neither can serve it right now.",
        code="gguf_unavailable",
        advice=["LM Studio: keep the file in LM Studio's models folder and start its server (Settings → Local services).",
                "Or start Ollama: ReelForge then imports the file into Ollama automatically (a one-time copy).",
                f"LM Studio reachable: {'yes' if found['providers']['lmstudio']['reachable'] else 'no'}; "
                "Ollama reachable: no."])
