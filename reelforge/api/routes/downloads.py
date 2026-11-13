"""Model downloads: catalog, inspection, approval, control. Nothing downloads
without an explicit, per-file approval request."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from ...downloads.inspect import inspect_hf, inspect_ollama, inspect_url
from ...downloads.policy import check_allowed, tier_for_url
from ...errors import DownloadError, NotFound, ValidationFailed
from ...models.catalog import catalog_entry, load_catalog
from ..state import AppState, get_state

router = APIRouter(tags=["downloads"])
MOCK_BLOCK = 1024 * 1024


@lru_cache(maxsize=1)
def _mock_block() -> bytes:
    import numpy as np

    return np.random.RandomState(42).bytes(MOCK_BLOCK)


@lru_cache(maxsize=8)
def _mock_sha(size: int) -> str:
    h = hashlib.sha256()
    block = _mock_block()
    full, rest = divmod(size, MOCK_BLOCK)
    for _ in range(full):
        h.update(block)
    h.update(block[:rest])
    return h.hexdigest()


class SourceBody(BaseModel):
    catalog_id: str | None = None
    hf_repo: str | None = None
    hf_file: str | None = None
    url: str | None = None
    ollama_model: str | None = None


class CreateBody(SourceBody):
    dest_folder: str | None = None
    approve: bool = False
    acknowledge_third_party: bool = False


def _resolve_source(body: SourceBody) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if body.catalog_id:
        e = catalog_entry(body.catalog_id)
        if not e:
            raise NotFound("Unknown catalog entry.")
        return e["source"], e
    if body.hf_repo and body.hf_file:
        return {"type": "hf", "repo": body.hf_repo.strip(), "file": body.hf_file.strip()}, None
    if body.url:
        return {"type": "url", "url": body.url.strip()}, None
    if body.ollama_model:
        return {"type": "ollama", "model": body.ollama_model.strip()}, None
    raise ValidationFailed("Choose a catalog entry, a Hugging Face repo + file, a URL or an Ollama model.")


def _destinations(state: AppState, hint: str | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    hint = hint or ""
    sub = hint.split(":", 1)[1] if hint.startswith("comfyui:") else ""
    if sub:
        for f in state.scanner.folders():
            p = Path(f["path"])
            cands = [p / sub] if p.name == "models" else []
            cands += [p / "models" / sub] if (p / "models").is_dir() else []
            if p.name == sub:
                cands.append(p)
            for c in cands:
                out.append({"label": f"ComfyUI {sub} ({f['label']})", "path": str(c)})
        out.append({"label": f"ReelForge models/comfyui/{sub} (add it to ComfyUI's extra_model_paths.yaml)",
                    "path": str(state.env.models_path / "comfyui" / sub)})
    elif hint:
        out.append({"label": f"ReelForge models/{hint}", "path": str(state.env.models_path / hint)})
    else:
        out.append({"label": "ReelForge models folder", "path": str(state.env.models_path / "downloads")})
    seen, uniq = set(), []
    for d in out:
        if d["path"] not in seen:
            seen.add(d["path"])
            uniq.append(d)
    return uniq


def _inspect(state: AppState, src: dict[str, Any], request: Request | None = None) -> dict[str, Any]:
    t = src.get("type")
    token = state.env.hf_token.get_secret_value() if state.env.hf_token else None
    if t == "mock":
        size = 32 * 1024 * 1024
        base = state.env.base_url
        return {"files": [{"file": "reelforge-test-download.bin", "url": f"{base}/api/downloads/_mock_blob?size={size}",
                           "size_bytes": size, "sha256": _mock_sha(size)}],
                "license": "n/a", "tier": "official", "publisher": "ReelForge (local)", "gated": False,
                "needs_token": False, "local_test": True}
    if state.env.offline:
        raise DownloadError("Offline mode (RF_OFFLINE=true): cannot contact download sources.", code="download_blocked")
    if t == "hf":
        info = inspect_hf(src["repo"], src["file"], token=token)
        return {"files": [{"file": Path(src["file"]).name, "url": info["url"], "size_bytes": info["size_bytes"],
                           "sha256": info["sha256"]}], **{k: info[k] for k in ("license", "tier", "publisher", "gated",
                                                                               "needs_token", "repo_url")}}
    if t == "hf_folder":
        files = []
        first = None
        for f in src["files"]:
            info = inspect_hf(src["repo"], f, token=token)
            first = first or info
            files.append({"file": Path(f).name, "url": info["url"], "size_bytes": info["size_bytes"],
                          "sha256": info["sha256"]})
        return {"files": files, **{k: first[k] for k in ("license", "tier", "publisher", "gated", "needs_token",
                                                         "repo_url")}}
    if t == "url":
        info = inspect_url(src["url"])
        name = Path(src["url"].split("?")[0]).name or "download.bin"
        return {"files": [{"file": name, "url": info["url"], "size_bytes": info["size_bytes"], "sha256": None}],
                "license": info["license"], "tier": tier_for_url(src["url"]), "publisher": info["publisher"],
                "gated": False, "needs_token": False}
    if t == "ollama":
        info = inspect_ollama(src["model"])
        return {"files": [], "ollama_model": info["ollama_model"], "size_bytes": info["size_bytes"],
                "license": info["license"], "tier": info["tier"], "publisher": info["publisher"], "gated": False,
                "needs_token": False, "note": info["note"], "page_url": info["url"]}
    raise ValidationFailed(f"Unknown source type '{t}'.")


@router.get("/downloads/catalog")
def catalog(state: AppState = Depends(get_state)) -> dict[str, Any]:
    app = state.settings()
    return {"entries": load_catalog(include_mock=True), "allow_downloads": app.allow_downloads,
            "allow_third_party": app.allow_third_party_downloads, "offline": state.env.offline,
            "hf_token_set": state.env.hf_token is not None}


@router.post("/downloads/inspect")
def inspect(body: SourceBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    src, entry = _resolve_source(body)
    info = _inspect(state, src)
    app = state.settings()
    policy: dict[str, Any] = {"allowed": True, "reason": None,
                              "needs_third_party_ack": info["tier"] in ("community", "third_party")}
    if src.get("type") != "mock":
        try:
            check_allowed(app, state.env, tier=info["tier"], acknowledged_third_party=True,
                          url=(info["files"][0]["url"] if info.get("files") else None))
        except DownloadError as exc:
            policy.update(allowed=False, reason=exc.message)
    total = sum((f.get("size_bytes") or 0) for f in info.get("files", [])) or info.get("size_bytes")
    return {"source": src, "entry": entry, **info, "total_bytes": total, "policy": policy,
            "destinations": _destinations(state, (entry or {}).get("dest_hint")) if src.get("type") != "ollama" else []}


@router.post("/downloads")
def create(body: CreateBody, state: AppState = Depends(get_state)) -> dict[str, Any]:
    if not body.approve:
        raise ValidationFailed("Downloads must be explicitly approved (approve: true).")
    src, entry = _resolve_source(body)
    info = _inspect(state, src)  # re-inspect server-side: never trust client-supplied sizes/hashes
    app = state.settings()
    if src.get("type") != "mock":
        check_allowed(app, state.env, tier=info["tier"], acknowledged_third_party=body.acknowledge_third_party,
                      url=(info["files"][0]["url"] if info.get("files") else None))
        if info.get("needs_token"):
            raise DownloadError("This repository is gated: accept its license on huggingface.co and add HF_TOKEN to .env.",
                                code="download_blocked")
    title = (entry or {}).get("title") or (src.get("model") or src.get("file") or src.get("url") or "download")
    created = []
    if src.get("type") == "ollama":
        created.append(state.downloads.create(kind="ollama", title=title, url=info.get("page_url"), dest=None,
                                              size=info.get("size_bytes"), sha256=None, tier=info["tier"],
                                              license_=info["license"], extra={"ollama_model": info["ollama_model"]}))
    else:
        if not body.dest_folder:
            raise ValidationFailed("Choose a destination folder.")
        for f in info["files"]:
            dest = state.downloads.resolve_dest(body.dest_folder, f["file"])
            created.append(state.downloads.create(
                kind="http", title=f"{title} - {f['file']}" if len(info["files"]) > 1 else title, url=f["url"],
                dest=dest, size=f.get("size_bytes"), sha256=f.get("sha256"), tier=info["tier"],
                license_=info["license"], extra={"local_test": bool(info.get("local_test")), "source": src}))
    return {"downloads": created}


@router.get("/downloads")
def list_downloads(state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return state.downloads.list()


@router.post("/downloads/{did}/{action}")
def action(did: str, action: str, body: dict[str, Any] = Body(default={}),
           state: AppState = Depends(get_state)) -> dict[str, Any]:
    if action == "pause":
        state.downloads.pause(did)
    elif action == "resume":
        state.downloads.resume(did)
    elif action == "cancel":
        state.downloads.cancel(did, delete_partial=bool(body.get("delete_partial", True)))
    elif action == "verify":
        return state.downloads.verify(did)
    else:
        raise NotFound(f"Unknown action '{action}'.")
    return {"ok": True}


@router.delete("/downloads/{did}")
def remove(did: str, state: AppState = Depends(get_state)) -> dict[str, bool]:
    state.downloads.remove(did)
    return {"ok": True}


@router.get("/downloads/_mock_blob")
def mock_blob(request: Request, size: int = 32 * 1024 * 1024) -> Response:
    """Local test file (deterministic bytes) with HTTP Range support."""
    size = max(1, min(size, 256 * 1024 * 1024))
    start, end = 0, size - 1
    status = 200
    rng = request.headers.get("range")
    if rng and rng.startswith("bytes="):
        a, _, b = rng[6:].partition("-")
        start = int(a or 0)
        end = int(b) if b else size - 1
        if start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        status = 206
    block = _mock_block()

    def gen():
        import time as _t

        pos = start
        while pos <= end:
            off = pos % MOCK_BLOCK
            n = min(MOCK_BLOCK - off, end - pos + 1, 256 * 1024)
            yield block[off:off + n]
            pos += n
            _t.sleep(0.02)  # throttle so pause/resume can be tried in the UI

    headers = {"Content-Length": str(end - start + 1), "Accept-Ranges": "bytes"}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(gen(), status_code=status, headers=headers, media_type="application/octet-stream")
