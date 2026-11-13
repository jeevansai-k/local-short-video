"""Fetch download metadata (size, sha256, license, gated) before asking the user
to approve. Only runs when the user opens a download dialog."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from ..errors import DownloadError
from .policy import tier_for_hf, tier_for_url

UA = {"User-Agent": "ReelForge-local/0.1 (model download inspector)"}


def _client(token: str | None = None) -> httpx.Client:
    headers = dict(UA)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(timeout=httpx.Timeout(10.0, read=30.0), headers=headers, follow_redirects=True)


def hf_file_url(repo: str, file: str, revision: str = "main") -> str:
    return f"https://huggingface.co/{repo}/resolve/{quote(revision)}/{quote(file)}"


def inspect_hf(repo: str, file: str, revision: str = "main", token: str | None = None) -> dict[str, Any]:
    try:
        with _client(token) as c:
            r = c.get(f"https://huggingface.co/api/models/{repo}", params={"blobs": "true"})
    except httpx.HTTPError as exc:
        raise DownloadError(f"Could not reach huggingface.co: {exc}")
    if r.status_code == 404:
        raise DownloadError(f"Repository {repo} was not found on Hugging Face.")
    if r.status_code >= 400:
        raise DownloadError(f"Hugging Face answered {r.status_code} for {repo}.")
    data = r.json()
    card = data.get("cardData") or {}
    license_ = card.get("license") or next((t.split(":", 1)[1] for t in data.get("tags", []) if t.startswith("license:")), None)
    sib = next((s for s in data.get("siblings", []) if s.get("rfilename") == file), None)
    if sib is None:
        raise DownloadError(f"{file} is not in {repo}.")
    lfs = sib.get("lfs") or {}
    gated = data.get("gated") or False
    return {
        "url": hf_file_url(data.get("id") or repo, file, revision),
        "repo": data.get("id") or repo,
        "repo_url": f"https://huggingface.co/{data.get('id') or repo}",
        "file": file,
        "publisher": (data.get("id") or repo).split("/", 1)[0],
        "size_bytes": sib.get("size") or lfs.get("size"),
        "sha256": lfs.get("sha256") or (lfs.get("oid") if len(str(lfs.get("oid", ""))) == 64 else None),
        "license": license_ or "unknown (check the model card)",
        "gated": gated,
        "needs_token": bool(gated) and not token,
        "tier": tier_for_hf(data.get("id") or repo),
    }


def inspect_url(url: str) -> dict[str, Any]:
    if not url.startswith("https://"):
        raise DownloadError("Only HTTPS URLs can be downloaded.")
    size = None
    try:
        with _client() as c:
            r = c.head(url)
            if r.status_code < 400:
                size = int(r.headers.get("content-length") or 0) or None
    except httpx.HTTPError as exc:
        raise DownloadError(f"Could not reach {url}: {exc}")
    return {"url": url, "size_bytes": size, "sha256": None, "license": "unknown (check the source)",
            "gated": False, "needs_token": False, "tier": tier_for_url(url), "publisher": httpx.URL(url).host}


def inspect_ollama(model: str) -> dict[str, Any]:
    name, _, tag = model.partition(":")
    tag = tag or "latest"
    ns_name = name if "/" in name else f"library/{name}"
    url = f"https://registry.ollama.ai/v2/{ns_name}/manifests/{tag}"
    try:
        with _client() as c:
            r = c.get(url, headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"})
    except httpx.HTTPError as exc:
        raise DownloadError(f"Could not reach the Ollama registry: {exc}")
    if r.status_code >= 400:
        raise DownloadError(f"The Ollama registry does not know '{model}'.")
    layers = r.json().get("layers", [])
    size = sum(int(ly.get("size") or 0) for ly in layers)
    return {"url": f"https://ollama.com/library/{name}:{tag}", "size_bytes": size, "sha256": None,
            "license": "see the model page on ollama.com", "gated": False, "needs_token": False,
            "tier": "official" if "/" not in name else "community", "publisher": "Ollama library",
            "ollama_model": f"{name}:{tag}", "note": "Downloaded by your local Ollama (it verifies every layer's sha256)."}
