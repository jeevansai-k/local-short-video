from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

from reelforge.models.gguf import GGUFError, read_gguf
from reelforge.models.safetensors_header import SafetensorsError, classify_tensors, read_safetensors_header
from reelforge.models.scanner import ModelScanner
from tests.support.fake_models import build_fake_library, write_gguf, write_safetensors


def snapshot(root: Path) -> dict[str, tuple[int, int]]:
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            p = Path(dirpath) / f
            st = p.stat()
            out[str(p)] = (st.st_size, st.st_mtime_ns)
    return out


def test_gguf_reader(tmp_path: Path) -> None:
    p = write_gguf(tmp_path / "m.gguf", {"general.architecture": "llama", "general.name": "Tiny", "general.file_type": 15,
                                          "llama.block_count": 2, "tokenizer.ggml.tokens": [f"t{i}" for i in range(100)]},
                   {"blk.0.attn_q.weight": [64, 32]})
    info = read_gguf(p)
    assert info.architecture == "llama" and info.name == "Tiny" and info.quant() == "Q4_K_M"
    assert info.params == 64 * 32 and info.tensors["blk.0.attn_q.weight"] == [32, 64]  # stored reversed
    assert info.metadata["tokenizer.ggml.tokens"]["count"] == 100  # large arrays skipped, not loaded
    bad = tmp_path / "bad.gguf"
    bad.write_bytes(b"GGUF" + struct.pack("<I", 3) + b"\x01")
    with pytest.raises(GGUFError):
        read_gguf(bad)
    (tmp_path / "x.gguf").write_bytes(b"NOPE")
    with pytest.raises(GGUFError):
        read_gguf(tmp_path / "x.gguf")


def test_safetensors_reader_and_incomplete(tmp_path: Path) -> None:
    p = write_safetensors(tmp_path / "v.safetensors", {"decoder.conv_in.weight": ("F32", [512, 16, 3, 3])}, demo=False)
    info = read_safetensors_header(p)
    assert info.params == 512 * 16 * 9 and info.expected_size == p.stat().st_size
    huge = tmp_path / "huge.safetensors"
    huge.write_bytes(struct.pack("<Q", 10**12) + b"{}")
    with pytest.raises(SafetensorsError):
        read_safetensors_header(huge)


@pytest.mark.parametrize("names,kind,family", [
    ({"double_blocks.0.img_attn.qkv.weight": [9216, 3072]}, "image", "flux"),
    ({"conditioner.embedders.1.model.x": [1, 1], "model.diffusion_model.a": [1]}, "image", "sdxl"),
    ({"cond_stage_model.transformer.x": [1], "model.diffusion_model.input_blocks.0": [1]}, "image", "sd15"),
    ({"patch_embedding.weight": [3072, 48, 1, 2, 2], "blocks.0.self_attn.q.weight": [3072, 3072]}, "video", "wan22_5b"),
    ({"patch_embedding.weight": [5120, 16, 1, 2, 2], "blocks.0.self_attn.q.weight": [5120, 5120]}, "video", "wan_14b"),
    ({"decoder.conv_in.weight": [512, 4, 3, 3], "encoder.conv_in.weight": [128, 3, 3, 3]}, "vae", "sd_vae"),
    ({"decoder.conv1.weight": [1024, 48, 3, 3, 3]}, "vae", "wan22_vae"),
    ({"shared.weight": [256384, 4096], "encoder.block.0.layer.0.SelfAttention.q.weight": [4096, 4096]}, "text_encoder", "umt5"),
    ({"shared.weight": [32128, 4096], "encoder.block.0.layer.0.SelfAttention.q.weight": [4096, 4096]}, "text_encoder", "t5xxl"),
    ({"text_model.encoder.layers.0.self_attn.q_proj.weight": [768, 768]}, "text_encoder", "clip_l"),
    ({"lora_unet_x.lora_down.weight": [4, 4]}, "lora", ""),
])
def test_classification(names, kind, family) -> None:
    c = classify_tensors(names)
    assert (c["kind"], c["family"]) == (kind, family)


def test_scanner_detects_fake_library_read_only(tmp_path: Path, db) -> None:
    lib = tmp_path / "lib"
    build_fake_library(lib)
    before = snapshot(lib)
    sc = ModelScanner(db)
    folder = sc.add_folder(str(lib))
    res = sc.scan()
    assert not res["running"] and res["models_found"] >= 14
    assert snapshot(lib) == before, "scanner must never modify, create or delete files"
    models = {m["name"]: m for m in sc.list()}
    flux = models["FLUX.1 schnell (demo)"]
    assert flux["kind"] == "image" and flux["family"] == "flux" and flux["comfy"]["folder"] == "unet"
    assert flux["quant"] == "Q4_K_S" and "comfyui" in flux["usable_with"]
    assert models["qwen3:4b"]["format"] == "ollama" and models["qwen3:4b"]["usable_with"] == ["ollama"]
    assert models["kokoro-v1.0"]["family"] == "kokoro" and not models["kokoro-v1.0"]["missing"]
    assert models["en_US-lessac-medium"]["family"] == "piper"
    assert models["faster-whisper-base"]["kind"] == "stt"
    wan = models["Wan2.2-TI2V-5B-Q4_K_M"]
    assert wan["family"] == "wan22_5b" and wan["missing"] == []  # wan2.2 VAE + UMT5 are present
    diff = models["FLUX.1-schnell"]
    assert diff["format"] == "diffusers" and any("transformer" in m for m in diff["missing"])
    assert folder["path"] == str(lib.resolve())


def test_missing_companions_reported(tmp_path: Path, db) -> None:
    lib = tmp_path / "ComfyUI" / "models"
    write_gguf(lib / "unet" / "flux.gguf", {"general.architecture": "flux"}, {"double_blocks.0.img_attn.qkv.weight": [9216, 3072]})
    sc = ModelScanner(db)
    sc.add_folder(str(tmp_path))
    sc.scan()
    flux = sc.list("image")[0]
    joined = " ".join(flux["missing"])
    assert "VAE" in joined and "T5" in joined and "CLIP-L" in joined


def test_add_folder_validation(tmp_path: Path, db) -> None:
    from reelforge.errors import ValidationFailed

    sc = ModelScanner(db)
    with pytest.raises(ValidationFailed):
        sc.add_folder("relative/path")
    with pytest.raises(ValidationFailed):
        sc.add_folder(str(tmp_path / "missing"))
    with pytest.raises(ValidationFailed):
        sc.add_folder(Path(tmp_path.anchor).as_posix())
