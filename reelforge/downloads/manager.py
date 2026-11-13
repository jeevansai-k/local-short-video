"""Resumable, verifiable downloads that run only after explicit user approval.

* HTTP(S) files: written to ``<dest>.part`` (+ ``.part.json``), resumed with Range
  requests, sha256-verified when a checksum is known, then atomically renamed.
  Existing files are never overwritten.
* Ollama models: pulled by the local Ollama daemon (``/api/pull``), which verifies
  every layer itself.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from ..db import Database, dumps, loads
from ..errors import Conflict, DownloadError, NotFound, ValidationFailed
from ..security import check_engine_url, is_within, sanitize_filename
from ..util.ids import new_id
from .policy import redirect_allowed

log = logging.getLogger(__name__)
CHUNK = 1024 * 1024
STREAM_CHUNK = 256 * 1024  # small enough for responsive pause/progress
MAX_PARALLEL = 2


class DownloadManager:
    def __init__(self, db: Database, env: Settings, *, settings_loader: Callable[[], Any],
                 publish: Callable[[dict[str, Any]], None] | None = None,
                 allowed_roots: Callable[[], list[Path]] | None = None,
                 on_complete: Callable[[dict[str, Any]], None] | None = None,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.db = db
        self.env = env
        self.settings_loader = settings_loader
        self.publish = publish or (lambda m: None)
        self.allowed_roots = allowed_roots or (lambda: [env.models_path])
        self.on_complete = on_complete
        self.transport = transport
        self._flags: dict[str, str] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------- records
    def _row(self, did: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM downloads WHERE id=?", (did,))
        if not row:
            raise NotFound("Download not found.")
        row["data"] = loads(row["data"], {})
        return row

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM downloads ORDER BY created_at DESC LIMIT 200")
        for r in rows:
            r["data"] = loads(r["data"], {})
        return rows

    def _update(self, did: str, **fields: Any) -> None:
        if "data" in fields:
            fields["data"] = dumps(fields["data"])
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE downloads SET {cols} WHERE id=?", (*fields.values(), did))
        try:
            row = self._row(did)
            self.publish({"type": "download", **{k: row[k] for k in ("id", "status", "downloaded", "total", "error")},
                          "title": row["data"].get("title"), "speed": row["data"].get("speed")})
        except NotFound:
            pass

    def recover(self) -> None:
        for r in self.db.query("SELECT id FROM downloads WHERE status IN ('downloading','queued','verifying')"):
            self.db.execute("UPDATE downloads SET status='paused', updated_at=? WHERE id=?", (time.time(), r["id"]))

    # ------------------------------------------------------------- create
    def resolve_dest(self, folder: str, filename: str) -> Path:
        name = sanitize_filename(filename, default="model")
        base = Path(os.path.expandvars(folder)).expanduser()
        if not base.is_absolute():
            base = self.env.models_path / base
        base = base.resolve()
        roots = [Path(r).resolve() for r in self.allowed_roots()]
        if not any(is_within(base, r) for r in roots):
            raise ValidationFailed("Downloads can only be saved inside a registered model folder or the ReelForge "
                                   "models folder.", details={"allowed": [str(r) for r in roots]})
        return base / name

    def create(self, *, kind: str, title: str, url: str | None, dest: Path | None, size: int | None,
               sha256: str | None, tier: str, license_: str | None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        if dest is not None:
            if dest.exists():
                raise Conflict(f"{dest} already exists. Remove or rename it first (existing files are never overwritten).")
            busy = self.db.query_one("SELECT id FROM downloads WHERE dest=? AND status IN "
                                     "('queued','downloading','paused','verifying')", (str(dest),))
            if busy:
                raise Conflict("A download to the same file is already in progress.")
            free = _disk_free(dest.parent)
            if size and free is not None and free < size * 1.05 + 1024**3:
                raise DownloadError(f"Not enough disk space: {size / 1024**3:.1f} GB needed, {free / 1024**3:.1f} GB free.",
                                    code="disk_full")
        did = new_id("dl_")
        now = time.time()
        data = {"title": title, "tier": tier, "license": license_, **(extra or {})}
        self.db.execute(
            "INSERT INTO downloads(id, kind, status, url, dest, total, downloaded, sha256, data, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (did, kind, "queued", url, str(dest) if dest else None, size, 0, sha256, dumps(data), now, now))
        self._schedule()
        return self._row(did)

    # ------------------------------------------------------------- control
    def pause(self, did: str) -> None:
        row = self._row(did)
        if row["status"] in ("downloading", "queued"):
            self._flags[did] = "pause"
            if row["status"] == "queued":
                self._update(did, status="paused")

    def resume(self, did: str) -> None:
        row = self._row(did)
        if row["status"] not in ("paused", "failed"):
            raise Conflict(f"Download is {row['status']}.")
        self._flags.pop(did, None)
        self._update(did, status="queued", error=None)
        self._schedule()

    def cancel(self, did: str, delete_partial: bool = True) -> None:
        row = self._row(did)
        if row["status"] in ("downloading",):
            self._flags[did] = "cancel_delete" if delete_partial else "cancel"
        else:
            self._update(did, status="cancelled")
            if delete_partial and row["dest"]:
                _remove_partial(Path(row["dest"]))

    def remove(self, did: str) -> None:
        row = self._row(did)
        if row["status"] in ("downloading", "verifying"):
            raise Conflict("Cancel the download first.")
        self.db.execute("DELETE FROM downloads WHERE id=?", (did,))

    def verify(self, did: str) -> dict[str, Any]:
        row = self._row(did)
        dest = Path(row["dest"] or "")
        if not dest.is_file():
            raise NotFound("The downloaded file does not exist.")
        if not row["sha256"]:
            return {"ok": None, "message": "No checksum is published for this file; size check only.",
                    "size": dest.stat().st_size}
        self._update(did, status="verifying")
        digest = _sha256(dest)
        ok = digest.lower() == row["sha256"].lower()
        self._update(did, status="completed" if ok else "failed",
                     error=None if ok else f"Checksum mismatch: {digest[:12]}… ≠ {row['sha256'][:12]}…")
        return {"ok": ok, "sha256": digest}

    # ----------------------------------------------------------- scheduler
    def _schedule(self) -> None:
        with self._lock:
            for did, t in list(self._threads.items()):
                if not t.is_alive():
                    self._threads.pop(did)
            slots = MAX_PARALLEL - len(self._threads)
            if slots <= 0:
                return
            for r in self.db.query("SELECT id FROM downloads WHERE status='queued' ORDER BY created_at LIMIT ?",
                                   (slots,)):
                t = threading.Thread(target=self._run, args=(r["id"],), name=f"download-{r['id']}", daemon=True)
                self._threads[r["id"]] = t
                self._update(r["id"], status="downloading")
                t.start()

    def _run(self, did: str) -> None:
        try:
            row = self._row(did)
            if row["kind"] == "ollama":
                self._run_ollama(row)
            else:
                self._run_http(row)
        except DownloadError as exc:
            self._update(did, status="failed", error=exc.message)
        except Exception as exc:  # pragma: no cover
            log.exception("download %s failed", did)
            self._update(did, status="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            self._flags.pop(did, None)
            self._schedule()

    def _client(self) -> httpx.Client:
        token = self.env.hf_token.get_secret_value() if self.env.hf_token else None
        headers = {"User-Agent": "ReelForge-local/0.1"}
        return httpx.Client(timeout=httpx.Timeout(15.0, read=60.0), follow_redirects=False, headers=headers,
                            transport=self.transport), token

    def _run_http(self, row: dict[str, Any]) -> None:
        did = row["id"]
        dest = Path(row["dest"])
        part = dest.with_name(dest.name + ".part")
        meta_file = dest.with_name(dest.name + ".part.json")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tier = row["data"].get("tier", "third_party")
        url = row["url"]
        have = part.stat().st_size if part.exists() else 0
        meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
        if meta.get("url") and meta.get("url") != url:
            part.unlink(missing_ok=True)
            have = 0
        meta_file.write_text(json.dumps({"url": url, "sha256": row["sha256"], "total": row["total"]}))
        client, token = self._client()
        with client:
            current = url
            for _hop in range(8):
                headers = {}
                if have:
                    headers["Range"] = f"bytes={have}-"
                host = httpx.URL(current).host
                if token and (host == "huggingface.co" or host.endswith(".huggingface.co")):
                    headers["Authorization"] = f"Bearer {token}"
                with client.stream("GET", current, headers=headers) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        nxt = str(httpx.URL(current).join(r.headers.get("location", "")))
                        if not redirect_allowed(nxt, tier) and not row["data"].get("local_test"):
                            raise DownloadError(f"Redirect to an unexpected host was blocked: {httpx.URL(nxt).host}")
                        current = nxt
                        continue
                    if r.status_code == 401 or r.status_code == 403:
                        raise DownloadError("Access denied. This repository may be gated: accept its license on "
                                            "huggingface.co and put your HF_TOKEN in .env.", code="download_blocked")
                    if r.status_code == 416:  # already complete
                        break
                    if r.status_code >= 400:
                        raise DownloadError(f"Server answered {r.status_code}.")
                    if have and r.status_code == 200:
                        have = 0  # server ignored Range: restart
                        part.unlink(missing_ok=True)
                    total = row["total"]
                    if r.status_code == 206:
                        cr = r.headers.get("content-range", "")
                        if "/" in cr and cr.rsplit("/", 1)[1].isdigit():
                            total = int(cr.rsplit("/", 1)[1])
                    elif r.headers.get("content-length"):
                        total = int(r.headers["content-length"])
                    self._update(did, total=total, downloaded=have, status="downloading")
                    last = time.monotonic()
                    last_bytes = have
                    with open(part, "ab" if have else "wb") as f:
                        for chunk in r.iter_bytes(STREAM_CHUNK):
                            flag = self._flags.get(did)
                            if flag:
                                f.close()
                                if flag == "pause":
                                    self._update(did, status="paused", downloaded=have)
                                else:
                                    if flag == "cancel_delete":
                                        _remove_partial(dest)
                                    self._update(did, status="cancelled", downloaded=have)
                                return
                            f.write(chunk)
                            have += len(chunk)
                            now = time.monotonic()
                            if now - last > 0.5:
                                speed = (have - last_bytes) / (now - last)
                                data = {**row["data"], "speed": speed}
                                self._update(did, downloaded=have, data=data)
                                last, last_bytes = now, have
                break
            else:
                raise DownloadError("Too many redirects.")
        total = self._row(did)["total"]
        if total and have != total:
            raise DownloadError(f"Download incomplete ({have} of {total} bytes). Press Resume to continue.")
        if row["sha256"]:
            self._update(did, status="verifying", downloaded=have)
            digest = _sha256(part)
            if digest.lower() != row["sha256"].lower():
                part.unlink(missing_ok=True)
                raise DownloadError("Checksum mismatch: the file was corrupted or changed. The partial file was "
                                    "deleted; try again.")
        if dest.exists():
            raise DownloadError(f"{dest.name} appeared while downloading; not overwriting it.")
        os.replace(part, dest)
        meta_file.unlink(missing_ok=True)
        self._update(did, status="completed", downloaded=have, error=None)
        if self.on_complete:
            self.on_complete(self._row(did))

    def _run_ollama(self, row: dict[str, Any]) -> None:
        did = row["id"]
        app = self.settings_loader()
        base = check_engine_url(app.ollama_url, allow_remote=self.env.allow_remote_backends, what="Ollama")
        model = row["data"].get("ollama_model")
        try:
            with httpx.Client(base_url=base, timeout=httpx.Timeout(10.0, read=600.0), trust_env=False,
                              transport=self.transport) as c, \
                    c.stream("POST", "/api/pull", json={"model": model, "stream": True}) as r:
                if r.status_code >= 400:
                    raise DownloadError(f"Ollama refused the pull ({r.status_code}).")
                layers: dict[str, tuple[int, int]] = {}
                for line in r.iter_lines():
                    flag = self._flags.get(did)
                    if flag:
                        self._update(did, status="paused" if flag == "pause" else "cancelled")
                        return  # closing the stream stops the pull; Ollama keeps partial layers
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if msg.get("error"):
                        raise DownloadError(f"Ollama: {msg['error']}")
                    if msg.get("digest") and msg.get("total"):
                        layers[msg["digest"]] = (int(msg.get("completed") or 0), int(msg["total"]))
                        done = sum(c for c, _ in layers.values())
                        tot = sum(t for _, t in layers.values())
                        self._update(did, downloaded=done, total=tot, data={**row["data"], "phase": msg.get("status")})
                    elif msg.get("status"):
                        self._update(did, data={**row["data"], "phase": msg["status"]})
                    if msg.get("status") == "success":
                        self._update(did, status="completed", error=None)
                        if self.on_complete:
                            self.on_complete(self._row(did))
                        return
        except httpx.TransportError as exc:
            raise DownloadError(f"Cannot reach Ollama at {base}: {exc}. Start Ollama and press Resume.")
        raise DownloadError("Ollama ended the pull without success.")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK * 4)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _remove_partial(dest: Path) -> None:
    for p in (dest.with_name(dest.name + ".part"), dest.with_name(dest.name + ".part.json")):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _disk_free(p: Path) -> int | None:
    import shutil

    try:
        while not p.exists() and p.parent != p:
            p = p.parent
        return shutil.disk_usage(p).free
    except OSError:
        return None
