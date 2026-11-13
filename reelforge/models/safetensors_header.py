"""Read-only safetensors header parsing and tensor-name based classification."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_HEADER = 100 * 1024 * 1024
DTYPE_BYTES = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8, "I32": 4, "I16": 2, "I8": 1, "U8": 1,
               "BOOL": 1, "F8_E4M3": 1, "F8_E5M2": 1, "F8_E4M3FN": 1, "U16": 2, "U32": 4, "U64": 8}


class SafetensorsError(ValueError):
    pass


@dataclass
class SafetensorsInfo:
    tensors: dict[str, dict[str, Any]] = field(default_factory=dict)
    metadata: dict[str, str] = field(default_factory=dict)
    header_size: int = 0
    params: int = 0
    data_end: int = 0
    dtypes: dict[str, int] = field(default_factory=dict)

    @property
    def expected_size(self) -> int:
        return 8 + self.header_size + self.data_end

    def shape(self, name: str) -> list[int] | None:
        t = self.tensors.get(name)
        return t.get("shape") if t else None

    def main_dtype(self) -> str:
        return max(self.dtypes, key=self.dtypes.get) if self.dtypes else ""


def read_safetensors_header(path: Path) -> SafetensorsInfo:
    size = Path(path).stat().st_size
    with open(path, "rb") as f:
        raw = f.read(8)
        if len(raw) != 8:
            raise SafetensorsError("File too small")
        (n,) = struct.unpack("<Q", raw)
        if n <= 1 or n > MAX_HEADER or n > size - 8:
            raise SafetensorsError("Invalid safetensors header length")
        try:
            header = json.loads(f.read(n).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise SafetensorsError("Corrupt safetensors header")
    if not isinstance(header, dict):
        raise SafetensorsError("Corrupt safetensors header")
    info = SafetensorsInfo(header_size=n)
    meta = header.pop("__metadata__", None)
    if isinstance(meta, dict):
        info.metadata = {str(k): str(v) for k, v in meta.items()}
    for name, t in header.items():
        if not isinstance(t, dict):
            continue
        shape = t.get("shape") or []
        count = 1
        for d in shape:
            count *= int(d)
        info.params += count
        dt = str(t.get("dtype", ""))
        info.dtypes[dt] = info.dtypes.get(dt, 0) + count
        offs = t.get("data_offsets") or [0, 0]
        info.data_end = max(info.data_end, int(offs[1]) if len(offs) == 2 else 0)
        info.tensors[name] = {"dtype": dt, "shape": shape}
    return info


def _has(names: set[str], *needles: str) -> bool:
    return any(any(n in name for name in names) for n in needles)


def _shape_of(info_shapes: dict[str, list[int]], suffix: str) -> list[int] | None:
    for k, v in info_shapes.items():
        if k.endswith(suffix):
            return v
    return None


def classify_tensors(shapes: dict[str, list[int]], arch_hint: str = "") -> dict[str, Any]:
    """Classify a weights file from tensor names/shapes (works for safetensors and GGUF)."""
    names = set(shapes)
    arch = arch_hint.lower()
    if not names and not arch:
        return {"kind": "unknown", "family": ""}
    if _has(names, "lora_up", "lora_down", "lora_A", "lora_B", "lora.down", "lora.up"):
        return {"kind": "lora", "family": ""}
    # --- text / language models --------------------------------------------------------
    if arch and arch not in ("flux", "sd1", "sdxl", "sd3", "wan", "ltxv", "hyvid", "aura", "hidream", "lumina2",
                             "cosmos", "t5", "t5encoder", "clip"):
        return {"kind": "llm", "family": arch}
    if _has(names, "model.layers.0.self_attn.q_proj", "model.layers.0.mlp") and _has(names, "lm_head", "embed_tokens"):
        return {"kind": "llm", "family": "transformers"}
    # --- diffusion transformers / unets --------------------------------------------------
    if _has(names, "txt_in.individual_token_refiner") and _has(names, "double_blocks"):
        return {"kind": "video", "family": "hunyuan_video"}
    if arch == "flux" or _has(names, "double_blocks.0.img_attn", "single_transformer_blocks.0"):
        ckpt = _has(names, "text_encoders.", "conditioner.", "vae.decoder", "first_stage_model.")
        return {"kind": "image", "family": "flux", "role": "checkpoint" if ckpt else "diffusion_model"}
    if arch == "wan" or (_has(names, "patch_embedding.weight") and _has(names, "blocks.0.self_attn", "blocks.0.cross_attn")):
        pe = _shape_of(shapes, "patch_embedding.weight") or []
        q = _shape_of(shapes, "blocks.0.self_attn.q.weight") or []
        dim = q[0] if q else (pe[0] if pe else 0)
        in_ch = pe[1] if len(pe) > 1 else 0
        fam = "wan"
        if dim == 3072 or in_ch == 48:
            fam = "wan22_5b"
        elif dim == 5120:
            fam = "wan_14b"
        elif dim == 1536:
            fam = "wan_1_3b"
        return {"kind": "video", "family": fam, "role": "diffusion_model", "dim": dim, "in_channels": in_ch}
    if arch == "ltxv" or (_has(names, "adaln_single") and _has(names, "transformer_blocks.0.attn1")):
        return {"kind": "video", "family": "ltxv", "role": "diffusion_model"}
    if arch == "sd3" or _has(names, "joint_blocks.0"):
        return {"kind": "image", "family": "sd3", "role": "diffusion_model"}
    if _has(names, "conditioner.embedders.1") or arch == "sdxl" or (
            _has(names, "add_embedding.linear_1") and _has(names, "down_blocks")):
        ckpt = _has(names, "conditioner.embedders", "first_stage_model.")
        return {"kind": "image", "family": "sdxl", "role": "checkpoint" if ckpt else "unet"}
    if _has(names, "cond_stage_model.transformer", "cond_stage_model.model") or arch == "sd1":
        fam = "sd2" if _has(names, "cond_stage_model.model.transformer") else "sd15"
        return {"kind": "image", "family": fam, "role": "checkpoint"}
    if _has(names, "control_model.", "input_hint_block", "controlnet_"):
        return {"kind": "controlnet", "family": ""}
    if _has(names, "model.diffusion_model.input_blocks"):
        return {"kind": "image", "family": "sd", "role": "checkpoint"}
    # --- VAEs --------------------------------------------------------------------------------
    if all(n.startswith(("encoder.", "decoder.", "quant_conv", "post_quant_conv", "first_stage_model.", "vae.")) or
           n.startswith(("conv1", "conv2", "head.")) for n in list(names)[:200]) or _has(names, "decoder.conv_in"):
        ci = _shape_of(shapes, "decoder.conv_in.weight")
        if ci and len(ci) == 4:
            ch = ci[1]
            return {"kind": "vae", "family": "flux_vae" if ch == 16 else ("sd_vae" if ch == 4 else f"vae_{ch}ch")}
        c1 = _shape_of(shapes, "decoder.conv1.weight") or _shape_of(shapes, "conv1.weight")
        if c1 and len(c1) == 5:
            z = c1[1]
            return {"kind": "vae", "family": "wan22_vae" if z == 48 else ("wan21_vae" if z == 16 else "wan_vae")}
        return {"kind": "vae", "family": "vae"}
    # --- text encoders ---------------------------------------------------------------------
    if _has(names, "encoder.block.0.layer.0.SelfAttention") or arch in ("t5", "t5encoder"):
        shared = _shape_of(shapes, "shared.weight") or _shape_of(shapes, "token_embd.weight")
        vocab = max(shared) if shared else 0
        per_layer_bias = _has(names, "encoder.block.1.layer.0.SelfAttention.relative_attention_bias")
        fam = "umt5" if (vocab >= 250000 or per_layer_bias) else "t5xxl"
        return {"kind": "text_encoder", "family": fam}
    if _has(names, "text_model.encoder.layers.0") or arch == "clip":
        q = _shape_of(shapes, "text_model.encoder.layers.0.self_attn.q_proj.weight") or []
        hidden = q[0] if q else 0
        return {"kind": "text_encoder", "family": "clip_g" if hidden >= 1280 else "clip_l"}
    if _has(names, "conv_first.weight", "RRDB", "model.0.weight"):
        return {"kind": "upscaler", "family": ""}
    return {"kind": "unknown", "family": ""}
