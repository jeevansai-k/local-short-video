"""Models stored in one flat folder (like LM Studio's downloads folder) are found and usable for every stage."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.models.autodiscover import auto_register, lmstudio_models_dirs
from tests.support.fake_models import build_fake_library

FLAT = ["ComfyUI/models/unet/flux1-schnell-Q4_K_S.gguf", "ComfyUI/models/unet/Wan2.2-TI2V-5B-Q4_K_M.gguf",
        "ComfyUI/models/vae/ae.safetensors", "ComfyUI/models/vae/wan2.2_vae.safetensors",
        "ComfyUI/models/text_encoders/clip_l.safetensors", "ComfyUI/models/text_encoders/t5xxl_fp8_e4m3fn.safetensors",
        "ComfyUI/models/text_encoders/umt5-xxl-encoder-Q4_K_M.gguf", "llm/qwen2.5-7b-instruct-Q4_K_M.gguf",
        "tts/kokoro/kokoro-v1.0.onnx", "tts/kokoro/voices-v1.0.bin"]


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A fake home: LM Studio's settings point at <tmp>/LMmodels, whose reelsmodels/ holds everything flat."""
    lib = tmp_path / "lib"
    build_fake_library(lib)
    lm = tmp_path / "LMmodels"
    flat = lm / "reelsmodels"
    flat.mkdir(parents=True)
    for rel in FLAT:
        shutil.copy(lib / rel, flat / Path(rel).name)
    shutil.copytree(lib / "whisper" / "faster-whisper-base", flat / "faster-whisper-base")
    h = tmp_path / "home"
    (h / ".lmstudio").mkdir(parents=True)
    (h / ".lmstudio" / "settings.json").write_text(json.dumps({"downloadsFolder": str(lm)}))
    comfy = tmp_path / "ComfyUI"
    for sub in ("checkpoints", "unet", "vae", "text_encoders"):
        (comfy / "models" / sub).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("APPDATA", str(h))
    return {"lm": lm, "flat": flat, "comfy": comfy}


def idle(scanner) -> None:
    deadline = time.time() + 30
    while scanner.status.running and time.time() < deadline:
        time.sleep(0.05)


@pytest.fixture()
def client(env, home):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        idle(c.rf.scanner)   # the startup scan of auto-discovered folders
        yield c


def test_lmstudio_downloads_folder_is_read_from_its_settings(home) -> None:
    assert Path(home["lm"]).resolve() in lmstudio_models_dirs()


def test_every_stage_finds_models_in_a_flat_folder_and_saving_links_them_into_comfyui(client, home) -> None:
    client.put("/api/settings", json={"comfyui": {"cwd": str(home["comfy"])}})
    r = client.post("/api/models/auto-discover", json={}).json()
    assert r["comfyui_models"] == str(home["comfy"] / "models")
    assert str(home["lm"].resolve()) in {f["path"] for f in r["folders"]}   # registered at startup already
    idle(client.rf.scanner)
    client.rf.scanner.scan()
    stages = {s["key"]: s for s in client.get("/api/models/workflow").json()["stages"]}
    pick = {}
    for key, needle in [("script_model", "qwen2.5"), ("voice_model", "kokoro"), ("keyframes_model", "flux1"),
                        ("motion_model", "Wan2.2"), ("caption_model", "faster-whisper")]:
        opts = [o for o in stages[key]["options"] if needle.lower() in (o.get("path") or "").lower()]
        assert opts, f"{key}: nothing found in the flat folder"
        assert opts[0]["compatible"], (key, opts[0]["errors"])
        pick[key] = opts[0]["id"]
    out = client.put("/api/models/workflow", json={"model_map": pick})
    assert out.status_code == 200, out.text
    linked = " ".join(out.json()["linked"])
    assert "flux1-schnell" in linked and "ae.safetensors" in linked and "wan2.2_vae" in linked
    unet = home["comfy"] / "models" / "unet" / "flux1-schnell-Q4_K_S.gguf"
    assert unet.is_symlink() and unet.resolve() == (home["flat"] / unet.name).resolve()
    assert out.json()["resolved"]["ok"], out.json()["resolved"]


def test_one_unreadable_file_does_not_stop_the_scan(client, home, monkeypatch) -> None:
    from reelforge.models import scanner as scanner_mod

    real = scanner_mod.ModelScanner._detect_file

    def flaky(p, *a, **k):
        if p.name.startswith("ae."):
            raise RuntimeError("weird header")
        return real(p, *a, **k)
    monkeypatch.setattr(scanner_mod.ModelScanner, "_detect_file", staticmethod(flaky))
    auto_register(client.rf.scanner, client.rf.settings())
    idle(client.rf.scanner)
    st = client.rf.scanner.scan()
    names = {m["name"] for m in client.rf.scanner.list()}
    assert any("kokoro" in n.lower() for n in names) and any("ae.safetensors" in e for e in st["errors"])


def test_existing_story_can_use_its_text_as_the_script(client) -> None:
    client.post("/api/projects", json={"name": "Facts", "preset": "ai_facts"})
    text = "The first sentence sets the hook.\n\nThe second paragraph explains.\n\nThe third paragraph ends it."
    sid = client.post("/api/projects/facts/stories", json={"idea": text, "input_mode": "idea"}).json()["summary"]["id"]
    r = client.post(f"/api/projects/facts/stories/{sid}/use-text-as-script", json={"run": False})
    assert r.status_code == 200, r.text
    d = r.json()["detail"]
    assert d["brief"]["input_mode"] == "full_script" and len(d["script"]["scenes"]) >= 2
    assert d["state"]["stages"]["script"]["message"] == "Skipped (User Script Provided)"
    assert d["state"]["stages"]["script_review"]["status"] == "skipped"
    assert d["script"]["scenes"][0]["narration"] == "The first sentence sets the hook."


def test_gguf_name_matching_does_not_confuse_model_sizes() -> None:
    from reelforge.models.gguf_llm import match_lmstudio

    rec = {"path": "/m/Qwen3-4B-Q4_K_M.gguf", "name": "Qwen3-4B"}
    assert match_lmstudio(rec, [{"model": "qwen/qwen3-4b"}, {"model": "qwen3.5-4b"}]) == "qwen/qwen3-4b"
    assert match_lmstudio(rec, [{"model": "qwen3.5-4b"}, {"model": "qwen3-30b-a3b"}]) is None
    assert match_lmstudio({"path": "/m/Qwen3.5-4B-UD-Q4_K_XL.gguf", "name": ""}, [{"model": "unsloth/qwen3.5-4b"}]) \
        == "unsloth/qwen3.5-4b"


def test_saving_links_even_while_a_scan_runs_and_replaces_dangling_links(client, home) -> None:
    import threading

    client.put("/api/settings", json={"comfyui": {"cwd": str(home["comfy"])}})
    client.post("/api/models/auto-discover", json={})
    idle(client.rf.scanner)
    client.rf.scanner.scan()
    unet = home["comfy"] / "models" / "unet" / "flux1-schnell-Q4_K_S.gguf"
    unet.symlink_to(home["comfy"] / "gone.gguf")                      # dangling link from an old install
    flux = next(o for o in client.get("/api/models/workflow").json()["stages"][2]["options"] if "flux1" in o["path"])
    hold = client.rf.scanner._lock
    hold.acquire()                                                       # a scan is "running"
    threading.Timer(0.5, hold.release).start()
    out = client.put("/api/models/workflow", json={"model_map": {"keyframes_model": flux["id"]}})
    assert out.status_code == 200, out.text
    assert unet.resolve() == (home["flat"] / unet.name).resolve()
