"""Self-healing System Doctor: start offline services (detached), verify health, surface errors, path fallback."""

from __future__ import annotations

import os
import signal
import socket
import stat
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.runtime import services as svc

pytestmark = pytest.mark.skipif(sys.platform.startswith("win"), reason="uses POSIX shebang scripts")

SERVER = """\
#!{py}
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = json.dumps({{"version": "fake", "data": []}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
print("fake service listening on {port}", flush=True)
http.server.ThreadingHTTPServer(("127.0.0.1", {port}), H).serve_forever()
"""
CRASH = "#!{py}\nimport sys\nprint('error: address already in use / bind failed', file=sys.stderr, flush=True)\nsys.exit(3)\n"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def script(tmp: Path, name: str, body: str) -> Path:
    p = tmp / name
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


@pytest.fixture()
def pids():
    spawned: list[int] = []
    yield spawned
    for pid in spawned:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


@pytest.fixture()
def client(env):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        yield c


def by_id(client) -> dict[str, dict]:
    return {s["id"]: s for s in client.get("/api/system/services").json()["services"]}


def test_start_ollama_detached_and_verify_health(client, tmp_path, pids) -> None:
    port = free_port()
    exe = script(tmp_path, "ollama", SERVER.format(py=sys.executable, port=port))
    client.put("/api/settings", json={"ollama_url": f"http://127.0.0.1:{port}", "service_paths": {"ollama": str(exe)}})
    before = by_id(client)["ollama"]
    assert before["status"] == "offline" and before["can_start"] and before["binary"] == str(exe)

    r = client.post("/api/system/services/ollama/start").json()
    pids.append(r["pid"])
    assert r["started"] and r["healthy"] and r["pid"] and r["status"]["status"] == "ok"
    assert any("fake service listening" in ln for ln in r["log_tail"])           # stdout captured to the log file
    assert by_id(client)["ollama"]["status"] == "ok"
    again = client.post("/api/system/services/ollama/start").json()               # idempotent: nothing is spawned twice
    assert again["healthy"] and again["pid"] is None and not again["started"]
    os.kill(r["pid"], 0)                                                          # the child is still alive


def test_a_crashing_service_reports_its_exit_code_and_stderr(client, tmp_path) -> None:
    port = free_port()
    exe = script(tmp_path, "ollama", CRASH.format(py=sys.executable))
    client.put("/api/settings", json={"ollama_url": f"http://127.0.0.1:{port}", "service_paths": {"ollama": str(exe)}})
    r = client.post("/api/system/services/ollama/start").json()
    assert r["started"] and not r["healthy"] and r["exit_code"] == 3
    assert "exited with code 3" in r["detail"] and "bind failed" in r["detail"]
    assert any("bind failed" in ln for ln in r["log_tail"]) and r["seconds"] < 10      # gave up early, did not wait 20 s
    assert any("bind failed" in ln for ln in by_id(client)["ollama"]["log_tail"])     # still visible on the next check


def test_missing_binary_asks_for_a_path_and_accepts_a_file_or_folder(client, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(svc, "find_binary", lambda service, app: (app.service_paths or {}).get(service))
    assert by_id(client)["ollama"]["status"] == "missing" and by_id(client)["ollama"]["needs_path"]
    r = client.post("/api/system/services/ollama/start").json()
    assert not r["started"] and r["needs_path"] and "not found" in r["detail"].lower()
    assert client.put("/api/system/services/ollama/path", json={"path": str(tmp_path / "nope")}).status_code == 422
    assert client.put("/api/system/services/ffmpeg/path", json={"path": str(tmp_path)}).status_code == 422
    (tmp_path / "opt" / "bin").mkdir(parents=True)
    exe = script(tmp_path / "opt" / "bin", "ollama", "#!/bin/sh\nexit 0\n")
    saved = client.put("/api/system/services/ollama/path", json={"path": str(tmp_path / "opt")}).json()   # a folder
    assert saved["path"] == str(exe.resolve()) and saved["status"]["can_start"] and not saved["status"]["needs_path"]
    assert client.rf.settings().service_paths["ollama"] == str(exe.resolve())                          # persisted


def test_fix_all_starts_only_what_the_settings_use(client, tmp_path, pids) -> None:
    ollama_port, comfy_port = free_port(), free_port()
    ollama = script(tmp_path, "ollama", SERVER.format(py=sys.executable, port=ollama_port))
    comfy = script(tmp_path, "comfy.sh", SERVER.format(py=sys.executable, port=comfy_port))
    client.put("/api/settings", json={
        "ollama_url": f"http://127.0.0.1:{ollama_port}", "service_paths": {"ollama": str(ollama)},
        "stage_models": {"llm": {"backend": "ollama"}},
        "comfyui": {"url": f"http://127.0.0.1:{comfy_port}", "command": str(comfy), "cwd": str(tmp_path)}})
    before = by_id(client)
    assert before["ollama"]["status"] == "offline" and before["comfyui"]["status"] == "offline"
    assert before["lmstudio"]["used"] is False and before["ollama"]["used"] is True

    r = client.post("/api/system/services/fix-all").json()
    for res in r["results"]:
        if res.get("pid"):
            pids.append(res["pid"])
    started = {x["service"]: x for x in r["results"]}
    assert set(started) == {"ollama", "comfyui"} and all(x["healthy"] for x in started.values())
    assert {s["service"] for s in r["skipped"]} >= {"lmstudio"}
    assert next(s for s in r["skipped"] if s["service"] == "lmstudio")["reason"] == "not used by your current settings"
    after = {s["id"]: s for s in r["services"]}
    assert after["ollama"]["status"] == "ok" and after["comfyui"]["status"] == "ok"
    assert after["lmstudio"]["status"] != "ok"                                     # deliberately left alone


def test_comfyui_is_found_automatically_in_the_default_install_folder(monkeypatch, tmp_path) -> None:
    from reelforge.schemas.settings import AppSettings

    home = tmp_path / "home"
    (home / "AI" / "ComfyUI" / "venv" / "bin").mkdir(parents=True)
    (home / "AI" / "ComfyUI" / "main.py").write_text("print('x')")
    py = home / "AI" / "ComfyUI" / "venv" / "bin" / "python"
    py.write_text("")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    argv, cwd = svc.comfy_command(AppSettings())
    assert argv[:2] == [str(py), "main.py"] and "--listen" in argv and "127.0.0.1" in argv and cwd == str(home / "AI" / "ComfyUI")
    configured = AppSettings(comfyui={"command": "python3 run.py --port 9", "cwd": str(tmp_path)})
    assert svc.comfy_command(configured)[0] == ["python3", "run.py", "--port", "9"]


def test_non_startable_services_explain_themselves(client) -> None:
    s = by_id(client)
    assert s["ffmpeg"]["status"] in ("ok", "warn", "missing") and not s["ffmpeg"]["can_start"]
    assert s["worker"]["can_start"] is False and "auto-start" in s["worker"]["detail"].lower()       # disabled in tests
    r = client.post("/api/system/services/ffmpeg/start").json()
    assert r["started"] is False
    assert client.post("/api/system/services/nonsense/start").status_code == 422
    assert 15 <= sum(svc.POLL_DELAYS) <= 21                                                   # ~20 s of backoff


def test_commands_never_go_through_a_shell(tmp_path) -> None:
    out = tmp_path / "log.txt"
    marker = tmp_path / "pwned"
    proc = svc._spawn([sys.executable, "-c", "import sys; print(sys.argv[1:])", f"; touch {marker}"], None, out)
    proc.wait(timeout=10)
    assert not marker.exists() and "touch" in textwrap.dedent(out.read_text())               # passed as plain data
