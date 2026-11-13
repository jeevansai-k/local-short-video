from __future__ import annotations

import hashlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from reelforge.downloads.manager import DownloadManager
from reelforge.downloads.policy import check_allowed, redirect_allowed, tier_for_hf, tier_for_url
from reelforge.errors import Conflict, DownloadError, ValidationFailed
from reelforge.schemas.settings import AppSettings

PAYLOAD = bytes(range(256)) * 4096  # 1 MiB


class Handler(BaseHTTPRequestHandler):
    slow = False

    def log_message(self, *a):  # silence
        pass

    def do_GET(self):  # noqa: N802
        start, end = 0, len(PAYLOAD) - 1
        rng = self.headers.get("Range")
        if rng:
            a, _, b = rng.split("=", 1)[1].partition("-")
            start = int(a)
            end = int(b) if b else end
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(PAYLOAD)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        pos = start
        while pos <= end:
            chunk = PAYLOAD[pos:min(end + 1, pos + 64 * 1024)]
            try:
                self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return
            pos += len(chunk)
            if Handler.slow:
                time.sleep(0.03)


@pytest.fixture()
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}/file.bin"
    srv.shutdown()


def wait_status(dm: DownloadManager, did: str, wanted: set[str], timeout: float = 20) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        row = dm._row(did)
        if row["status"] in wanted:
            return row
        time.sleep(0.05)
    raise AssertionError(f"timeout; status={dm._row(did)['status']}")


def make_dm(env, db) -> DownloadManager:
    return DownloadManager(db, env, settings_loader=AppSettings, allowed_roots=lambda: [env.models_path])


def test_policy() -> None:
    assert tier_for_hf("black-forest-labs/FLUX.1-schnell") == "official"
    assert tier_for_hf("city96/FLUX.1-schnell-gguf") == "community"
    assert tier_for_url("https://huggingface.co/Comfy-Org/Wan-2.2/resolve/main/x") == "official"
    assert tier_for_url("https://github.com/thewh1teagle/kokoro-onnx/releases/download/v1/x.onnx") == "official"
    assert tier_for_url("https://example.com/model.bin") == "third_party"
    assert redirect_allowed("https://cas-bridge.xethub.hf.co/x", "official")
    assert not redirect_allowed("https://evil.example/x", "official")
    assert not redirect_allowed("http://huggingface.co/x", "official")


def test_check_allowed_rules(env) -> None:
    app = AppSettings()
    with pytest.raises(DownloadError, match="turned off"):
        check_allowed(app, env, tier="official")
    app.allow_downloads = True
    check_allowed(app, env, tier="official", url="https://huggingface.co/x")
    with pytest.raises(DownloadError, match="HTTPS"):
        check_allowed(app, env, tier="official", url="http://huggingface.co/x")
    with pytest.raises(DownloadError, match="third-party"):
        check_allowed(app, env, tier="community")
    app.allow_third_party_downloads = True
    with pytest.raises(DownloadError, match="confirm"):
        check_allowed(app, env, tier="community")
    check_allowed(app, env, tier="community", acknowledged_third_party=True)
    env.offline = True
    with pytest.raises(DownloadError, match="offline"):
        check_allowed(app, env, tier="official")


def test_download_verify_and_no_overwrite(env, db, server) -> None:
    Handler.slow = False
    dm = make_dm(env, db)
    dest = dm.resolve_dest(str(env.models_path / "test"), "file.bin")
    sha = hashlib.sha256(PAYLOAD).hexdigest()
    row = dm.create(kind="http", title="t", url=server, dest=dest, size=len(PAYLOAD), sha256=sha, tier="official",
                    license_="x", extra={"local_test": True})
    done = wait_status(dm, row["id"], {"completed", "failed"})
    assert done["status"] == "completed", done["error"]
    assert dest.read_bytes() == PAYLOAD and not dest.with_name("file.bin.part").exists()
    assert dm.verify(row["id"])["ok"] is True
    with pytest.raises(Conflict):
        dm.create(kind="http", title="t", url=server, dest=dest, size=None, sha256=None, tier="official", license_=None)


def test_pause_resume_continues_from_partial(env, db, server) -> None:
    Handler.slow = True
    dm = make_dm(env, db)
    dest = dm.resolve_dest(str(env.models_path), "slow.bin")
    row = dm.create(kind="http", title="t", url=server, dest=dest, size=len(PAYLOAD),
                    sha256=hashlib.sha256(PAYLOAD).hexdigest(), tier="official", license_=None,
                    extra={"local_test": True})
    time.sleep(0.25)
    dm.pause(row["id"])
    paused = wait_status(dm, row["id"], {"paused"})
    part = dest.with_name("slow.bin.part")
    assert part.exists() and 0 < part.stat().st_size < len(PAYLOAD)
    assert paused["downloaded"] > 0
    Handler.slow = False
    dm.resume(row["id"])
    done = wait_status(dm, row["id"], {"completed", "failed"})
    assert done["status"] == "completed", done["error"]
    assert dest.read_bytes() == PAYLOAD


def test_checksum_mismatch_and_cancel(env, db, server) -> None:
    Handler.slow = False
    dm = make_dm(env, db)
    dest = dm.resolve_dest(str(env.models_path), "bad.bin")
    row = dm.create(kind="http", title="t", url=server, dest=dest, size=len(PAYLOAD), sha256="0" * 64,
                    tier="official", license_=None, extra={"local_test": True})
    failed = wait_status(dm, row["id"], {"failed", "completed"})
    assert failed["status"] == "failed" and "Checksum" in failed["error"]
    assert not dest.exists() and not dest.with_name("bad.bin.part").exists()
    Handler.slow = True
    dest2 = dm.resolve_dest(str(env.models_path), "c.bin")
    r2 = dm.create(kind="http", title="t", url=server, dest=dest2, size=len(PAYLOAD), sha256=None, tier="official",
                   license_=None, extra={"local_test": True})
    time.sleep(0.2)
    dm.cancel(r2["id"], delete_partial=True)
    wait_status(dm, r2["id"], {"cancelled"})
    time.sleep(0.1)
    assert not dest2.with_name("c.bin.part").exists()
    Handler.slow = False


def test_destination_must_be_inside_model_folders(env, db) -> None:
    dm = make_dm(env, db)
    with pytest.raises(ValidationFailed):
        dm.resolve_dest(str(Path(env.home).parent), "x.bin")
    assert dm.resolve_dest("sub/dir", "../../evil.bin").name == "evil.bin"
