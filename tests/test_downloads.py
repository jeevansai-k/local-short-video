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
    return DownloadManager(db, env, settings_loader=AppSettings)


def test_queued_download_starts_when_one_slot_frees(env, db, monkeypatch) -> None:
    dm = make_dm(env, db)
    started = [threading.Event() for _ in range(3)]
    release = [threading.Event() for _ in range(2)]

    def run(row):
        i = int(row["data"]["title"])
        started[i].set()
        if i < 2:
            assert release[i].wait(10)
        dm._update(row["id"], status="completed")

    monkeypatch.setattr(dm, "_run_http", run)
    try:
        jobs = [dm.create(kind="http", title=str(i), url="http://localhost", dest=None, size=None,
                          sha256=None, tier="official", license_=None) for i in range(3)]
        assert started[0].wait(2) and started[1].wait(2)
        assert not started[2].is_set()
        release[0].set()
        assert started[2].wait(3)
        assert dm._row(jobs[1]["id"])["status"] == "downloading"
    finally:
        for event in release:
            event.set()
        for thread in list(dm._threads.values()):
            thread.join(timeout=5)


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
                    license_="x")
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
                    sha256=hashlib.sha256(PAYLOAD).hexdigest(), tier="official", license_=None)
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
                    tier="official", license_=None)
    failed = wait_status(dm, row["id"], {"failed", "completed"})
    assert failed["status"] == "failed" and "Checksum" in failed["error"]
    assert not dest.exists() and not dest.with_name("bad.bin.part").exists()
    Handler.slow = True
    dest2 = dm.resolve_dest(str(env.models_path), "c.bin")
    r2 = dm.create(kind="http", title="t", url=server, dest=dest2, size=len(PAYLOAD), sha256=None, tier="official",
                   license_=None)
    time.sleep(0.2)
    dm.cancel(r2["id"], delete_partial=True)
    wait_status(dm, r2["id"], {"cancelled"})
    time.sleep(0.1)
    assert not dest2.with_name("c.bin.part").exists()
    Handler.slow = False


def test_destination_can_be_any_writable_folder_and_is_created(env, db, tmp_path) -> None:
    dm = make_dm(env, db)
    outside = tmp_path / "elsewhere" / "deep" / "er"          # not a registered folder, does not exist yet
    dest = dm.resolve_dest(str(outside), "model.gguf")
    assert dest == outside.resolve() / "model.gguf" and outside.is_dir()   # mkdir -p happened
    assert not list(outside.glob(".reelforge_write_test_*"))                # probe file cleaned up
    assert dm.resolve_dest("sub/dir", "../../evil.bin").name == "evil.bin"   # file names are still sanitised
    assert (env.models_path / "sub" / "dir").is_dir()                         # relative = under models/


def test_destination_rejections(env, db, tmp_path) -> None:
    dm = make_dm(env, db)
    f = tmp_path / "a_file"
    f.write_text("x")
    with pytest.raises(ValidationFailed):
        dm.resolve_dest(str(f), "x.bin")                 # a file, not a folder
    with pytest.raises(ValidationFailed):
        dm.resolve_dest(str(Path(tmp_path.anchor)), "x.bin")   # filesystem / drive root
    with pytest.raises(ValidationFailed):
        dm.resolve_dest("   ", "x.bin")
    import os

    if hasattr(os, "geteuid") and os.geteuid() != 0:     # root ignores permission bits
        ro = tmp_path / "readonly"
        ro.mkdir()
        ro.chmod(0o500)
        try:
            with pytest.raises(ValidationFailed, match="(?i)permission|cannot"):
                dm.resolve_dest(str(ro / "child"), "x.bin")
        finally:
            ro.chmod(0o700)


def test_completed_download_is_registered_indexed_and_selectable(env, tmp_path, monkeypatch) -> None:
    """Download into a folder that was never registered (and does not exist yet): it is created, registered,
    indexed and offered by the Keyframes selector without any manual step."""
    from fastapi.testclient import TestClient

    from reelforge.api.app import create_app
    from reelforge.api.routes.workflow import build_workflow
    from tests.support.fake_models import write_gguf

    sample = write_gguf(tmp_path / "src" / "flux.gguf",
                        {"general.architecture": "flux", "general.name": "My FLUX", "general.file_type": 14},
                        {"double_blocks.0.img_attn.qkv.weight": [9216, 3072], "img_in.weight": [3072, 64]})
    data = sample.read_bytes()
    monkeypatch.setattr("tests.test_downloads.PAYLOAD", data)
    Handler.slow = False
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        app = create_app(env, start_worker=False)
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            st = app.state.rf
            target = tmp_path / "my drive" / "ai stuff" / "ComfyUI" / "models" / "unet"
            check = client.post("/api/downloads/check-destination",
                                json={"path": str(target), "size_bytes": len(data)}).json()
            assert check["ok"] and check["will_create"] and check["writable"] and check["registered"] is False
            dest = st.downloads.resolve_dest(str(target), "my-flux-Q4.gguf", len(data))
            row = st.downloads.create(kind="http", title="My FLUX", url=f"http://127.0.0.1:{srv.server_port}/f.gguf",
                                      dest=dest, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                                      tier="official", license_=None)
            done = wait_status(st.downloads, row["id"], {"completed", "failed"})
            assert done["status"] == "completed", done["error"]
            end = time.time() + 10
            while time.time() < end and not st.scanner.list(kind="image"):
                time.sleep(0.05)
            assert any(Path(f["path"]) == target.resolve() for f in st.scanner.folders())      # registered
            rec = next(m for m in st.scanner.list() if m["path"] == str(dest))                  # indexed
            assert rec["kind"] == "image" and rec["comfy"]["folder"] == "unet"
            keyframes = next(s for s in build_workflow(st, None)["stages"] if s["key"] == "keyframes_model")
            assert rec["id"] in {o["id"] for o in keyframes["options"]}                         # selectable at once
    finally:
        srv.shutdown()


def test_destination_disk_space_check(env, db, monkeypatch) -> None:
    from reelforge.downloads import destination
    from reelforge.errors import DiskFull

    monkeypatch.setattr(destination.shutil, "disk_usage", lambda p: type("U", (), {"free": 2 * 1024**3})())
    dm = make_dm(env, db)
    dm.resolve_dest(str(env.models_path / "ok"), "small.bin", 1024**3 // 2)        # 0.5 GB needs ~1.5 GB: fits
    with pytest.raises(DiskFull):
        dm.resolve_dest(str(env.models_path / "full"), "big.bin", 5 * 1024**3)
