"""Tiny *fake* model files with valid headers, for testing the scanner and the
Models page without downloading anything. Fake files carry a demo flag so the
scanner shows realistic sizes (from their headers) instead of "incomplete"."""

from __future__ import annotations

import io
import json
import struct
import zipfile
from pathlib import Path
from typing import Any

import numpy as np


def _gguf_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<Q", len(b)) + b


def _gguf_value(v: Any) -> bytes:
    if isinstance(v, bool):
        return struct.pack("<I", 7) + struct.pack("<?", v)
    if isinstance(v, int):
        return struct.pack("<I", 4) + struct.pack("<I", v) if v >= 0 else struct.pack("<I", 5) + struct.pack("<i", v)
    if isinstance(v, float):
        return struct.pack("<I", 6) + struct.pack("<f", v)
    if isinstance(v, str):
        return struct.pack("<I", 8) + _gguf_str(v)
    if isinstance(v, list):
        if all(isinstance(x, str) for x in v):
            return struct.pack("<I", 9) + struct.pack("<I", 8) + struct.pack("<Q", len(v)) + b"".join(_gguf_str(x) for x in v)
        return struct.pack("<I", 9) + struct.pack("<I", 4) + struct.pack("<Q", len(v)) + b"".join(
            struct.pack("<I", int(x)) for x in v)
    raise TypeError(type(v))


def write_gguf(path: Path, metadata: dict[str, Any], tensors: dict[str, list[int]], demo: bool = True) -> Path:
    """tensors: name -> shape in PyTorch order (stored reversed, like real GGUF files)."""
    meta = dict(metadata)
    if demo:
        meta["reelforge.demo"] = True
    out = bytearray(b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", len(tensors)) + struct.pack("<Q", len(meta)))
    for k, v in meta.items():
        out += _gguf_str(k) + _gguf_value(v)
    offset = 0
    for name, shape in tensors.items():
        dims = list(reversed(shape))
        out += _gguf_str(name) + struct.pack("<I", len(dims)) + b"".join(struct.pack("<Q", d) for d in dims)
        out += struct.pack("<I", 12) + struct.pack("<Q", offset)
        offset += 32
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out) + b"\x00" * 64)
    return path


def write_safetensors(path: Path, tensors: dict[str, tuple[str, list[int]]], demo: bool = True,
                      metadata: dict[str, str] | None = None) -> Path:
    header: dict[str, Any] = {}
    offset = 0
    for name, (dtype, shape) in tensors.items():
        n = 1
        for d in shape:
            n *= d
        nbytes = n * {"F32": 4, "F16": 2, "BF16": 2, "F8_E4M3": 1}.get(dtype, 2)
        header[name] = {"dtype": dtype, "shape": shape, "data_offsets": [offset, offset + nbytes]}
        offset += nbytes
    meta = dict(metadata or {})
    if demo:
        meta["reelforge_demo"] = "1"
    if meta:
        header["__metadata__"] = meta
    raw = json.dumps(header).encode("utf-8")
    raw += b" " * ((8 - len(raw) % 8) % 8)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(raw)) + raw + (b"" if demo else b"\x00" * offset))
    return path


def build_fake_library(root: Path) -> list[Path]:
    root = Path(root)
    made: list[Path] = []
    comfy = root / "ComfyUI" / "models"
    made.append(write_gguf(comfy / "unet" / "flux1-schnell-Q4_K_S.gguf",
                           {"general.architecture": "flux", "general.name": "FLUX.1 schnell (demo)",
                            "general.file_type": 14},
                           {"double_blocks.0.img_attn.qkv.weight": [9216, 3072], "img_in.weight": [3072, 64],
                            "single_blocks.0.linear1.weight": [21504, 3072]} |
                           {f"double_blocks.{i}.img_mlp.0.weight": [12288, 3072] for i in range(19)} |
                           {f"single_blocks.{i}.linear2.weight": [3072, 15360] for i in range(38)}))
    made.append(write_safetensors(comfy / "text_encoders" / "t5xxl_fp8_e4m3fn.safetensors",
                                  {"shared.weight": ("F8_E4M3", [32128, 4096]),
                                   "encoder.block.0.layer.0.SelfAttention.q.weight": ("F8_E4M3", [4096, 4096]),
                                   "encoder.block.0.layer.1.DenseReluDense.wi_0.weight": ("F8_E4M3", [10240, 4096])} |
                                  {f"encoder.block.{i}.layer.1.DenseReluDense.wo.weight": ("F8_E4M3", [4096, 10240])
                                   for i in range(24)}))
    made.append(write_safetensors(comfy / "text_encoders" / "clip_l.safetensors",
                                  {"text_model.encoder.layers.0.self_attn.q_proj.weight": ("F16", [768, 768]),
                                   "text_model.embeddings.token_embedding.weight": ("F16", [49408, 768])} |
                                  {f"text_model.encoder.layers.{i}.mlp.fc1.weight": ("F16", [3072, 768]) for i in range(12)}))
    made.append(write_safetensors(comfy / "vae" / "ae.safetensors",
                                  {"decoder.conv_in.weight": ("F32", [512, 16, 3, 3]),
                                   "encoder.conv_out.weight": ("F32", [32, 512, 3, 3]),
                                   "decoder.up.0.block.0.conv1.weight": ("F32", [128, 256, 3, 3])}))
    made.append(write_safetensors(comfy / "checkpoints" / "sdxl_lightning_4step.safetensors",
                                  {"conditioner.embedders.1.model.transformer.resblocks.0.attn.in_proj_weight": ("F16", [3840, 1280]),
                                   "conditioner.embedders.0.transformer.text_model.encoder.layers.0.self_attn.q_proj.weight": ("F16", [768, 768]),
                                   "model.diffusion_model.input_blocks.0.0.weight": ("F16", [320, 4, 3, 3]),
                                   "first_stage_model.decoder.conv_in.weight": ("F16", [512, 4, 3, 3])} |
                                  {f"model.diffusion_model.middle_block.{i}.weight": ("F16", [1280, 1280, 3, 3]) for i in range(170)}))
    made.append(write_gguf(comfy / "unet" / "Wan2.2-TI2V-5B-Q4_K_M.gguf",
                           {"general.architecture": "wan", "general.file_type": 15,
                            "comfy.gguf.orig_shape.patch_embedding.weight": [3072, 48, 1, 2, 2]},
                           {"patch_embedding.weight": [3072, 192], "blocks.0.self_attn.q.weight": [3072, 3072],
                            "blocks.0.cross_attn.k.weight": [3072, 3072]} |
                           {f"blocks.{i}.ffn.0.weight": [14336, 3072] for i in range(30)} |
                           {f"blocks.{i}.ffn.2.weight": [3072, 14336] for i in range(30)}))
    made.append(write_safetensors(comfy / "vae" / "wan2.2_vae.safetensors",
                                  {"decoder.conv1.weight": ("F32", [1024, 48, 3, 3, 3]),
                                   "encoder.conv1.weight": ("F32", [160, 12, 3, 3, 3])} |
                                  {f"decoder.upsamples.{i}.residual.2.weight": ("F32", [1024, 1024, 3, 3, 3]) for i in range(8)}))
    made.append(write_gguf(comfy / "text_encoders" / "umt5-xxl-encoder-Q4_K_M.gguf",
                           {"general.architecture": "t5encoder", "general.file_type": 15},
                           {"token_embd.weight": [256384, 4096], "encoder.block.0.layer.0.SelfAttention.q.weight": [4096, 4096],
                            "encoder.block.1.layer.0.SelfAttention.relative_attention_bias.weight": [32, 64]} |
                           {f"encoder.block.{i}.layer.1.DenseReluDense.wo.weight": [4096, 10240] for i in range(24)}))
    made.append(write_safetensors(comfy / "loras" / "film_grain_style.safetensors",
                                  {"lora_unet_down_blocks_0.lora_down.weight": ("F16", [16, 320]),
                                   "lora_unet_down_blocks_0.lora_up.weight": ("F16", [320, 16])}))
    # LLM GGUF (for LM Studio / llama.cpp server)
    made.append(write_gguf(root / "llm" / "qwen2.5-7b-instruct-Q4_K_M.gguf",
                           {"general.architecture": "qwen2", "general.name": "Qwen2.5 7B Instruct (demo)",
                            "general.file_type": 15, "qwen2.block_count": 28, "qwen2.context_length": 32768,
                            "qwen2.embedding_length": 3584, "qwen2.attention.head_count": 28,
                            "qwen2.attention.head_count_kv": 4},
                           {f"blk.{i}.ffn_down.weight": [3584, 18944] for i in range(28)} |
                           {f"blk.{i}.ffn_up.weight": [18944, 3584] for i in range(28)} |
                           {f"blk.{i}.ffn_gate.weight": [18944, 3584] for i in range(28)} |
                           {"token_embd.weight": [152064, 3584]}))
    # Ollama store
    store = root / "ollama"
    blob_digest = "sha256:" + "ab" * 32
    blob = write_gguf(store / "blobs" / blob_digest.replace(":", "-"),
                      {"general.architecture": "qwen3", "general.name": "Qwen3 4B (demo)", "general.file_type": 15,
                       "qwen3.block_count": 36, "qwen3.embedding_length": 2560, "qwen3.attention.head_count": 32,
                       "qwen3.attention.head_count_kv": 8, "qwen3.context_length": 40960},
                      {f"blk.{i}.ffn_down.weight": [2560, 9728] for i in range(36)} |
                      {f"blk.{i}.ffn_up.weight": [9728, 2560] for i in range(36)} |
                      {f"blk.{i}.attn_q.weight": [4096, 2560] for i in range(36)} |
                      {"token_embd.weight": [151936, 2560]})
    manifest = store / "manifests" / "registry.ollama.ai" / "library" / "qwen3" / "4b"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"schemaVersion": 2, "layers": [
        {"mediaType": "application/vnd.ollama.image.model", "digest": blob_digest, "size": 2497293444}]}))
    made += [blob, manifest]
    # Kokoro ONNX + voices (a real .npz so the voice list works)
    kdir = root / "tts" / "kokoro"
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "kokoro-v1.0.onnx").write_bytes(b"\x08\x07fake-onnx-demo")
    buf = io.BytesIO()
    np.savez(buf, **{v: np.zeros((2, 1, 4), dtype=np.float32) for v in
                     ("af_heart", "af_sarah", "am_michael", "bm_george", "bf_emma", "hf_alpha")})
    (kdir / "voices-v1.0.bin").write_bytes(buf.getvalue())
    made += [kdir / "kokoro-v1.0.onnx", kdir / "voices-v1.0.bin"]
    # Piper voice
    pdir = root / "tts" / "piper"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "en_US-lessac-medium.onnx").write_bytes(b"\x08\x07fake-onnx-demo")
    (pdir / "en_US-lessac-medium.onnx.json").write_text(json.dumps(
        {"audio": {"sample_rate": 22050}, "espeak": {"voice": "en-us"}, "language": {"code": "en_US"}}))
    made.append(pdir / "en_US-lessac-medium.onnx")
    # faster-whisper
    wdir = root / "whisper" / "faster-whisper-base"
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "model.bin").write_bytes(b"fake")
    (wdir / "config.json").write_text(json.dumps({"alignment_heads": [[3, 1]], "suppress_ids": [1]}))
    (wdir / "vocabulary.txt").write_text("a\nb\n")
    made.append(wdir)
    # diffusers folder with a missing component (to demo "missing files")
    ddir = root / "diffusers" / "FLUX.1-schnell"
    (ddir / "vae").mkdir(parents=True, exist_ok=True)
    (ddir / "model_index.json").write_text(json.dumps({"_class_name": "FluxPipeline", "transformer": [
        "diffusers", "FluxTransformer2DModel"], "vae": ["diffusers", "AutoencoderKL"]}))
    write_safetensors(ddir / "vae" / "diffusion_pytorch_model.safetensors", {"decoder.conv_in.weight": ("F32", [512, 16, 3, 3])})
    made.append(ddir)
    # zip is never a model: make sure scanning ignores unrelated files
    with zipfile.ZipFile(root / "notes.zip", "w") as z:
        z.writestr("readme.txt", "not a model")
    return made
