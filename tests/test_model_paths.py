"""Models in any folder: file-path registration, saved-path auto-registration, Kokoro naming, ComfyUI linking."""

from __future__ import annotations

import json
import sys

import pytest
from fastapi.testclient import TestClient

from reelforge.api.app import create_app
from reelforge.db import Database
from reelforge.models.detectors import detect_onnx
from reelforge.schemas.settings import AppSettings
from reelforge.settings_store import save_app_settings
from tests.support.fake_models import write_gguf, write_safetensors

FLUX = ({"general.architecture": "flux", "general.name": "FLUX", "general.file_type": 14},
        {"double_blocks.0.img_attn.qkv.weight": [9216, 3072], "img_in.weight": [3072, 64]})


@pytest.fixture()
def client(env):
    app = create_app(env, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        c.rf = app.state.rf  # type: ignore[attr-defined]
        yield c


def stage(client, key):
    return next(s for s in client.get("/api/models/workflow").json()["stages"] if s["key"] == key)


def test_a_model_file_path_registers_its_folder_and_shows_up_in_voice(client, tmp_path) -> None:
    reels = tmp_path / "mnt" / "windows" / "AI-source" / "LMmodels" / "reelsmodels"
    reels.mkdir(parents=True)
    onnx = reels / "kokoro-v1.0.onnx"                                  # the user's layout: just the model file
    onnx.write_bytes(b"\x08\x07fake-onnx")
    assert stage(client, "voice_model")["options"] == []                # nothing is registered yet: empty, as reported

    r = client.post("/api/models/folders", json={"path": str(onnx), "scan": False})   # they typed the FILE path
    assert r.status_code == 200 and r.json()["path"] == str(reels)
    client.rf.scanner.scan()
    opt = next(o for o in stage(client, "voice_model")["options"])
    assert opt["name"] == "kokoro-v1.0" and opt["compatible"]
    assert any("voices" in w for w in opt["warnings"])                  # honest: the voices file is still needed
    saved = client.put("/api/models/workflow", json={"model_map": {"voice_model": opt["id"]}})
    assert saved.status_code == 200 and saved.json()["resolved"]["ok"]

    bad = client.post("/api/models/folders", json={"path": str(tmp_path / "nope" / "x.onnx")})
    assert bad.status_code == 422 and "Nothing exists at" in bad.json()["error"]["message"]


def test_kokoro_is_recognised_by_folder_name_or_voices_file(tmp_path) -> None:
    budget = {"vram_budget_gb": 5, "ram_total_gb": 16, "offload_ram_gb": 10, "gpu_detected": True,
              "gpu_name": "x", "vram_total_gb": 6}
    (tmp_path / "kokoro").mkdir()
    a = tmp_path / "kokoro" / "model.onnx"
    a.write_bytes(b"x")
    assert detect_onnx(a, budget, {"model.onnx"})["family"] == "kokoro"            # folder is called kokoro
    (tmp_path / "tts").mkdir()
    b = tmp_path / "tts" / "model.onnx"
    b.write_bytes(b"x")
    rec = detect_onnx(b, budget, {"model.onnx", "voices-v1.0.bin"})                 # kokoro-onnx ships a voices file
    assert rec["family"] == "kokoro" and rec["details"]["voices_file"].endswith("voices-v1.0.bin") and not rec["missing"]
    assert detect_onnx(b, budget, {"model.onnx"}) is None                           # an unrelated .onnx stays ignored


def test_paths_saved_in_settings_are_registered_at_startup(env, tmp_path) -> None:
    folder = tmp_path / "somewhere" / "tts"
    folder.mkdir(parents=True)
    onnx = folder / "kokoro-v1.0.onnx"
    onnx.write_bytes(b"\x08\x07fake")
    whisper = tmp_path / "elsewhere" / "faster-whisper-base"
    whisper.mkdir(parents=True)
    (whisper / "model.bin").write_bytes(b"x")
    (whisper / "config.json").write_text(json.dumps({"alignment_heads": [[1, 2]]}))
    (whisper / "vocabulary.txt").write_text("a")
    app = AppSettings()
    app.stage_models.tts.model_path = str(onnx)
    app.stage_models.align.model_path = str(whisper)
    save_app_settings(Database(env.db_path), app)
    with TestClient(create_app(env, start_worker=False), base_url="http://127.0.0.1:8000") as c:
        names = {m["name"] for m in c.get("/api/models").json()["models"]}
        assert {"kokoro-v1.0", "faster-whisper-base"} <= names                       # visible without any manual step
        assert {o["name"] for o in stage(c, "voice_model")["options"]} == {"kokoro-v1.0"}
        assert {o["name"] for o in stage(c, "caption_model")["options"]} == {"faster-whisper-base"}


def test_all_five_stages_list_models_once_their_folder_is_registered(client, tmp_path) -> None:
    root = tmp_path / "reelsmodels"
    root.mkdir()
    (root / "kokoro-v1.0.onnx").write_bytes(b"\x08\x07fake")
    write_gguf(root / "flux1-schnell-Q4_K_S.gguf", *FLUX)
    write_gguf(root / "Wan2.2-TI2V-5B-Q4_K_M.gguf", {"general.architecture": "wan", "general.file_type": 15},
               {"patch_embedding.weight": [3072, 48, 1, 2, 2], "blocks.0.self_attn.q.weight": [3072, 3072]})
    w = root / "faster-whisper-base"
    w.mkdir()
    (w / "model.bin").write_bytes(b"x")
    (w / "config.json").write_text(json.dumps({"alignment_heads": [[1, 2]]}))
    (w / "vocabulary.txt").write_text("a")
    client.post("/api/models/folders", json={"path": str(root), "scan": False})
    client.rf.scanner.scan()
    got = {k: [o["name"] for o in stage(client, k)["options"]] for k in
           ("voice_model", "keyframes_model", "motion_model", "caption_model")}
    assert got["voice_model"] == ["kokoro-v1.0"] and got["caption_model"] == ["faster-whisper-base"]
    assert got["keyframes_model"] == ["FLUX"]            # named from the file's own metadata
    assert got["motion_model"] and got["motion_model"][0].startswith("Wan2.2")


@pytest.mark.skipif(sys.platform.startswith("win"), reason="symlinks need privileges on Windows")
def test_image_models_outside_comfyui_can_be_linked_in_one_click(client, tmp_path) -> None:
    comfy = tmp_path / "ComfyUI" / "models"
    for sub in ("unet", "vae", "text_encoders", "checkpoints"):
        (comfy / sub).mkdir(parents=True)
    other = tmp_path / "reelsmodels"
    other.mkdir()
    flux = write_gguf(other / "flux1-schnell-Q4_K_S.gguf", *FLUX)
    ae = write_safetensors(other / "ae.safetensors", {"decoder.conv_in.weight": ("F32", [512, 16, 3, 3]),
                                                       "encoder.conv_out.weight": ("F32", [32, 512, 3, 3])})
    client.post("/api/models/folders", json={"path": str(other), "scan": False})
    sc = client.rf.scanner
    sc.scan()

    opt = next(o for o in stage(client, "keyframes_model")["options"] if o["name"] == "FLUX")
    assert not opt["compatible"] and opt["fixable"] == "link_comfyui" and "ComfyUI" in opt["errors"][0]
    # ComfyUI's folder is not registered yet: a clear, actionable refusal
    r = client.post(f"/api/models/{opt['id']}/link-comfyui")
    assert r.status_code == 422 and "ComfyUI's models folder" in r.json()["error"]["message"]

    client.post("/api/models/folders", json={"path": str(comfy), "scan": False})
    sc.scan()
    r = client.post(f"/api/models/{opt['id']}/link-comfyui")
    assert r.status_code == 200, r.text
    link = comfy / "unet" / flux.name
    assert link.is_symlink() and link.resolve() == flux.resolve() and r.json()["subfolder"] == "unet"
    opts = stage(client, "keyframes_model")["options"]
    ok = next(o for o in opts if o["compatible"])
    assert ok["name"] == "FLUX" and "ComfyUI" in ok["provider"]                  # now selectable
    assert client.put("/api/models/workflow", json={"model_map": {"keyframes_model": ok["id"]}}).status_code == 200

    # the same one-click link works for companions (VAE -> models/vae)
    vae = next(m for m in client.get("/api/models").json()["models"] if m["kind"] == "vae" and not m["comfy"])
    assert client.post(f"/api/models/{vae['id']}/link-comfyui").json()["subfolder"] == "vae"
    assert (comfy / "vae" / ae.name).is_symlink()
    assert client.post(f"/api/models/{ok['id']}/link-comfyui").status_code == 422          # already inside ComfyUI
    assert ae.exists() and flux.exists()                                                    # originals untouched


def test_the_exact_file_is_indexed_immediately_without_waiting_for_a_folder_scan(client, tmp_path) -> None:
    """The reported failure: the voice model stayed invisible. A file path must work at once, scan or no scan."""
    reels = tmp_path / "reelsmodels"
    reels.mkdir()
    (reels / "kokoro-v1.0.onnx").write_bytes(b"\x08\x07fake")
    r = client.post("/api/models/folders", json={"path": str(reels / "kokoro-v1.0.onnx"), "scan": False}).json()
    assert [m["name"] for m in r["indexed"]] == ["kokoro-v1.0"] and r["problems"] == []
    assert any("voices" in x for x in r["indexed"][0]["missing"])                    # still honest about the voices file
    # visible right away - no scanner.scan() call in between
    assert [o["name"] for o in stage(client, "voice_model")["options"]] == ["kokoro-v1.0"]
    # adding the same file again is harmless
    again = client.post("/api/models/folders", json={"path": str(reels / "kokoro-v1.0.onnx"), "scan": False}).json()
    assert [m["name"] for m in again["indexed"]] == ["kokoro-v1.0"]
    assert len(client.get("/api/models").json()["models"]) == 1


def test_a_path_that_yields_nothing_explains_why(client, tmp_path) -> None:
    d = tmp_path / "mystery"
    d.mkdir()
    (d / "model.onnx").write_bytes(b"x")                                              # no kokoro name, no voices, no .json
    r = client.post("/api/models/folders", json={"path": str(d / "model.onnx"), "scan": False}).json()
    assert r["indexed"] == [] and "not recognised as a voice model" in r["problems"][0]
    assert any("voices-v1.0.bin" in t for t in r["problems"])
    (d / "notes.txt").write_text("hi")
    t = client.post("/api/models/folders", json={"path": str(d / "notes.txt"), "scan": False}).json()
    assert "not a model file type" in t["problems"][0]
    empty = tmp_path / "empty"
    empty.mkdir()
    e = client.post("/api/models/folders", json={"path": str(empty), "scan": False}).json()
    assert "No model was recognised" in e["problems"][0] and "empty" in e["problems"][0]
    # a typo in the file name lists what IS in the folder so the right name can be spotted
    typo = client.post("/api/models/folders", json={"path": str(d / "kokoro-v1.0.onx")}).json()["error"]
    assert "Nothing exists" in typo["message"] and any("model.onnx" in a for a in typo["advice"])
    # an unmounted drive gets a mount hint
    gone = client.post("/api/models/folders", json={"path": "/mnt/definitely-not-mounted/models/kokoro-v1.0.onnx"}).json()["error"]
    assert any("mounted" in a for a in gone["advice"])


def test_unreadable_files_are_reported_not_ignored(client, tmp_path) -> None:
    import os

    if not hasattr(os, "geteuid") or os.geteuid() == 0:
        pytest.skip("root ignores permission bits")
    f = tmp_path / "locked" / "kokoro-v1.0.onnx"
    f.parent.mkdir()
    f.write_bytes(b"x")
    f.chmod(0)
    try:
        r = client.post("/api/models/folders", json={"path": str(f), "scan": False}).json()
        text = str(r)
        assert "permission" in text.lower() or "cannot read" in text.lower()
    finally:
        f.chmod(0o600)


def test_the_scan_is_breadth_first_so_shallow_folders_are_never_starved(env, db, tmp_path, monkeypatch) -> None:
    from reelforge.models import scanner as scanner_mod
    from reelforge.models.scanner import ModelScanner

    root = tmp_path / "LMmodels"
    deep = root / "unsloth" / "Qwen" / "GGUF" / "x" / "y"
    deep.mkdir(parents=True)
    (root / "reelsmodels").mkdir()
    (root / "reelsmodels" / "kokoro-v1.0.onnx").write_bytes(b"x")
    order: list[str] = []
    real = scanner_mod.os.scandir

    def spy(path):
        order.append(os.path.relpath(str(path), str(root)))
        return real(path)
    import os

    monkeypatch.setattr(scanner_mod.os, "scandir", spy)
    sc = ModelScanner(db)
    sc.add_folder(str(root))
    sc.scan()
    assert order.index("reelsmodels") < order.index(os.path.join("unsloth", "Qwen", "GGUF"))   # shallow before deep
    assert [m["name"] for m in sc.list()] == ["kokoro-v1.0"]
