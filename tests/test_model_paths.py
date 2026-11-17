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
    assert bad.status_code == 422 and "mounted" in bad.json()["error"]["message"]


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
