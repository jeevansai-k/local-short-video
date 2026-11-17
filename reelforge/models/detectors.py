"""Model detectors. Everything here only *reads* files (headers/JSON); nothing is
ever written, moved or unpickled."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any

from .compat import compat_status, estimate, llm_kv_cache_gb
from .gguf import GGUFError, read_gguf
from .safetensors_header import SafetensorsError, classify_tensors, read_safetensors_header

log = logging.getLogger(__name__)

WEIGHT_EXT = {".gguf", ".safetensors", ".sft", ".ckpt", ".pt", ".pth", ".bin", ".onnx"}
PICKLE_EXT = {".ckpt", ".pt", ".pth", ".bin"}
COMFY_FOLDERS = {
    "checkpoints": "checkpoint", "diffusion_models": "diffusion", "unet": "diffusion", "vae": "vae",
    "text_encoders": "text_encoder", "clip": "text_encoder", "loras": "lora", "upscale_models": "upscaler",
    "controlnet": "controlnet", "clip_vision": "clip_vision", "embeddings": "embedding", "vae_approx": "vae",
}
DIFFUSERS_CLASSES = {
    "FluxPipeline": ("image", "flux"), "StableDiffusionXLPipeline": ("image", "sdxl"),
    "StableDiffusionPipeline": ("image", "sd15"), "StableDiffusion3Pipeline": ("image", "sd3"),
    "WanPipeline": ("video", "wan"), "WanImageToVideoPipeline": ("video", "wan"), "LTXPipeline": ("video", "ltxv"),
    "LTXImageToVideoPipeline": ("video", "ltxv"), "StableVideoDiffusionPipeline": ("video", "svd"),
    "CogVideoXPipeline": ("video", "cogvideox"), "HunyuanVideoPipeline": ("video", "hunyuan_video"),
}
STAGES_BY_KIND = {"llm": ["script"], "tts": ["voiceover"], "image": ["keyframes"], "video": ["motion"],
                  "stt": ["captions"]}


def model_id(path: Path) -> str:
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16]


def _gb(n: int | float) -> float:
    return round(float(n) / 1024**3, 2)


def comfy_location(path: Path) -> dict[str, str] | None:
    parts = path.parts
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] in COMFY_FOLDERS:
            rel = "/".join(parts[i + 1:])
            return {"folder": parts[i], "name": rel, "role": COMFY_FOLDERS[parts[i]]}
    return None


def _record(path: Path, *, name: str, kind: str, family: str, fmt: str, size: int, budget: dict[str, Any],
            quant: str = "", params: int | None = None, details: dict[str, Any] | None = None,
            need_gb: float | None = None, cpu_ok: bool = False, usable_with: list[str] | None = None,
            warnings: list[str] | None = None, incomplete: bool = False, demo: bool = False) -> dict[str, Any]:
    weights_gb = _gb(size)
    if need_gb is None:
        need_gb = estimate(kind, family, weights_gb)
    comfy = comfy_location(path)
    rec = {
        "id": model_id(path), "name": name, "path": str(path), "kind": kind, "family": family, "format": fmt,
        "quant": quant, "size_bytes": int(size), "weights_gb": weights_gb, "params": params,
        "vram_gb": need_gb, "compat": compat_status(kind, need_gb, weights_gb, budget, cpu_ok=cpu_ok),
        "usable_with": usable_with or [], "stages": STAGES_BY_KIND.get(kind, []), "comfy": comfy,
        "incomplete": incomplete, "warnings": warnings or [], "missing": [], "details": details or {}, "demo": demo,
    }
    if incomplete:
        rec["warnings"].append("The file looks incomplete (smaller than its header says). Re-download it.")
        rec["compat"] = {"status": "unknown", "label": "Incomplete file", "notes": rec["warnings"]}
    if kind in ("image", "video", "vae", "text_encoder", "lora", "upscaler", "controlnet") and not comfy \
            and fmt in ("safetensors", "gguf"):
        rec["warnings"].append("Not inside a ComfyUI models/ sub-folder: put it in ComfyUI/models/<type>/ "
                               "(or add the folder to ComfyUI's extra_model_paths.yaml) to use it.")
    if comfy and kind in ("image", "video"):
        rec["usable_with"] = sorted(set(rec["usable_with"]) | {"comfyui"})
    return rec


# ------------------------------------------------------------------- files
def gguf_shapes(info) -> dict[str, list[int]]:
    """GGUF stores dims fastest-first; convert to PyTorch order, honouring
    ComfyUI-GGUF's original-shape metadata for >4D tensors."""
    shapes = {name: list(reversed(dims)) for name, dims in info.tensors.items()}
    for k, v in info.metadata.items():
        if k.startswith("comfy.gguf.orig_shape.") and isinstance(v, list):
            shapes[k[len("comfy.gguf.orig_shape."):]] = [int(x) for x in v]
    return shapes


def detect_gguf(path: Path, budget: dict[str, Any]) -> dict[str, Any] | None:
    size = path.stat().st_size
    try:
        info = read_gguf(path)
    except (GGUFError, OSError) as exc:
        return _record(path, name=path.name, kind="unknown", family="", fmt="gguf", size=size, budget=budget,
                       warnings=[f"Could not read GGUF header: {exc}"])
    arch = info.architecture
    cls = classify_tensors(gguf_shapes(info), arch_hint=arch)
    kind = cls["kind"]
    demo = bool(info.metadata.get("reelforge.demo"))
    quant = info.quant(path.name)
    name = info.name or path.stem
    details = {"architecture": arch, **{k: v for k, v in cls.items() if k not in ("kind", "family")}}
    if kind == "llm":
        kv = llm_kv_cache_gb(info.metadata, arch, 4096)
        ctx_len = info.arch_value("context_length")
        details.update({"context_length": ctx_len, "kv_cache_gb_at_4k": kv})
        weights = info.params * 0.6 if demo else size  # demo files are tiny
        need = estimate("llm", arch, _gb(weights), kv_gb=kv)
        return _record(path, name=name, kind="llm", family=arch, fmt="gguf", size=int(weights), budget=budget,
                       quant=quant, params=info.params, details=details, need_gb=need,
                       usable_with=["openai_compat"], demo=demo,
                       warnings=["Use it with LM Studio / llama.cpp server (OpenAI-compatible), or import it into "
                                 "Ollama with a Modelfile (FROM ./file.gguf)."])
    weights = info.params * 0.56 if demo else size
    return _record(path, name=name, kind=kind, family=cls.get("family", ""), fmt="gguf", size=int(weights),
                   budget=budget, quant=quant, params=info.params, details=details, demo=demo)


def detect_safetensors(path: Path, budget: dict[str, Any]) -> dict[str, Any] | None:
    size = path.stat().st_size
    try:
        info = read_safetensors_header(path)
    except (SafetensorsError, OSError) as exc:
        return _record(path, name=path.name, kind="unknown", family="", fmt="safetensors", size=size,
                       budget=budget, warnings=[f"Could not read safetensors header: {exc}"])
    shapes = {k: v["shape"] for k, v in info.tensors.items()}
    cls = classify_tensors(shapes)
    demo = info.metadata.get("reelforge_demo") == "1"
    incomplete = (not demo) and info.expected_size > size + 1024
    comfy = comfy_location(path)
    kind = cls["kind"]
    if kind == "unknown" and comfy:
        kind = {"checkpoint": "image", "diffusion": "image", "vae": "vae", "text_encoder": "text_encoder",
                "lora": "lora", "upscaler": "upscaler", "controlnet": "controlnet"}.get(comfy["role"], "unknown")
    dtype = info.main_dtype()
    weights = info.expected_size if demo else size
    details = {"dtype": dtype, "tensors": len(info.tensors),
               **{k: v for k, v in cls.items() if k not in ("kind", "family")}}
    return _record(path, name=path.stem, kind=kind, family=cls.get("family", ""), fmt="safetensors",
                   size=int(weights), budget=budget, quant=dtype, params=info.params, details=details,
                   incomplete=incomplete, demo=demo)


def detect_pickle(path: Path, budget: dict[str, Any]) -> dict[str, Any]:
    size = path.stat().st_size
    comfy = comfy_location(path)
    kind = "unknown"
    fam = ""
    low = path.name.lower()
    if comfy:
        kind = {"checkpoint": "image", "diffusion": "image", "vae": "vae", "text_encoder": "text_encoder",
                "lora": "lora", "upscaler": "upscaler", "controlnet": "controlnet"}.get(comfy["role"], "unknown")
    if re.match(r"^(tiny|base|small|medium|large)(\.en)?(-v\d)?\.pt$", low):
        kind, fam = "stt", "openai_whisper"
    if "kokoro" in low:
        kind, fam = "tts", "kokoro_torch"
    return _record(path, name=path.stem, kind=kind, family=fam, fmt="pickle", size=size, budget=budget,
                   warnings=["Legacy pickle format: loading it can execute code. Prefer .safetensors files. "
                             "ReelForge only reads its name and size."])


def detect_onnx(path: Path, budget: dict[str, Any], siblings: set[str]) -> dict[str, Any] | None:
    size = path.stat().st_size
    cfg = path.with_name(path.name + ".json")
    if cfg.name in siblings:
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if "audio" in data or "espeak" in data or "phoneme_type" in data:
            lang = (data.get("language") or {}).get("code") or (data.get("espeak") or {}).get("voice", "")
            return _record(path, name=path.stem, kind="tts", family="piper", fmt="onnx", size=size, budget=budget,
                           cpu_ok=True, usable_with=["piper"], details={"language": lang,
                           "sample_rate": (data.get("audio") or {}).get("sample_rate")})
    voices = sorted(s for s in siblings if s.lower().startswith("voices") and s.lower().endswith((".bin", ".npz")))
    if "kokoro" in path.name.lower() or "kokoro" in path.parent.name.lower() or voices:
        # recognised by file name, by its folder name, or by the voices file that kokoro-onnx ships next to it
        rec = _record(path, name=path.stem, kind="tts", family="kokoro", fmt="onnx", size=size, budget=budget,
                      cpu_ok=True, usable_with=["kokoro_onnx"],
                      details={"voices_file": str(path.with_name(voices[0])) if voices else None})
        if not voices:
            rec["missing"].append("voices-v1.0.bin (Kokoro voices file) next to the .onnx model")
        return rec
    return None


# ------------------------------------------------------------- directories
def _dir_size(d: Path, limit: int = 5000) -> int:
    total = 0
    for i, f in enumerate(d.rglob("*")):
        if i > limit:
            break
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            continue
    return total


def detect_diffusers(d: Path, budget: dict[str, Any]) -> dict[str, Any] | None:
    try:
        idx = json.loads((d / "model_index.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    cls = str(idx.get("_class_name", ""))
    kind, fam = DIFFUSERS_CLASSES.get(cls, ("image" if "Pipeline" in cls else "unknown", ""))
    missing = []
    for comp, spec in idx.items():
        if comp.startswith("_") or not isinstance(spec, list) or spec == [None, None]:
            continue
        sub = d / comp
        if not sub.is_dir():
            missing.append(f"{comp}/ folder")
            continue
        if comp in ("transformer", "unet", "vae", "text_encoder", "text_encoder_2", "text_encoder_3", "image_encoder"):
            if not any(sub.glob("*.safetensors")) and not any(sub.glob("*.bin")) and not any(sub.glob("*.gguf")):
                missing.append(f"weights in {comp}/")
    size = _dir_size(d)
    name = _hf_name(d) or d.name
    rec = _record(d, name=name, kind=kind, family=fam, fmt="diffusers", size=size, budget=budget,
                  details={"pipeline": cls},
                  warnings=["Diffusers folders are detected but run through ComfyUI in this version: use the "
                            "single-file (.safetensors/.gguf) release of this model in ComfyUI."])
    rec["missing"] = missing
    rec["stages"] = []
    if missing:
        rec["compat"] = {"status": "unknown", "label": "Incomplete", "notes": [f"Missing: {', '.join(missing)}"]}
    return rec


def detect_transformers(d: Path, budget: dict[str, Any], names: set[str]) -> dict[str, Any] | None:
    try:
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    archs = cfg.get("architectures") or []
    weights = [n for n in names if n.endswith((".safetensors", ".bin")) and not n.startswith("training")]
    if not archs or not weights:
        return None
    arch = archs[0]
    if arch.endswith("ForCausalLM") or arch.endswith("ForConditionalGeneration") and "Whisper" not in arch:
        kind = "llm"
    elif "Whisper" in arch:
        kind = "stt"
    else:
        kind = "unknown"
    size = _dir_size(d)
    return _record(d, name=_hf_name(d) or d.name, kind=kind, family=cfg.get("model_type", ""), fmt="transformers",
                   size=size, budget=budget, details={"architecture": arch},
                   warnings=["Hugging Face transformers folder: convert it to GGUF (or serve it with an "
                             "OpenAI-compatible server) to use it in ReelForge."])


def detect_ct2_whisper(d: Path, budget: dict[str, Any], names: set[str]) -> dict[str, Any] | None:
    if "model.bin" not in names or "config.json" not in names:
        return None
    if not ({"vocabulary.txt", "vocabulary.json", "tokenizer.json"} & names):
        return None
    try:
        cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cfg = {}
    if "alignment_heads" not in cfg and "suppress_ids" not in cfg and "whisper" not in d.name.lower():
        return None
    size = _dir_size(d)
    return _record(d, name=_hf_name(d) or d.name, kind="stt", family="faster_whisper", fmt="ctranslate2",
                   size=size, budget=budget, cpu_ok=True, usable_with=["faster_whisper"])


def detect_ollama_store(d: Path, budget: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    manifests = d / "manifests"
    blobs = d / "blobs"
    for mf in manifests.rglob("*"):
        if not mf.is_file():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        layers = data.get("layers") or []
        model_layer = next((ly for ly in layers if str(ly.get("mediaType", "")).endswith("image.model")), None)
        if not model_layer:
            continue
        rel = mf.relative_to(manifests).parts  # registry/namespace/model/tag
        if len(rel) >= 4:
            registry, *ns, model, tag = rel
            ns_s = "/".join(ns)
            name = f"{model}:{tag}" if (registry == "registry.ollama.ai" and ns_s == "library") else \
                f"{'' if registry == 'registry.ollama.ai' else registry + '/'}{ns_s}/{model}:{tag}"
        else:
            name = ":".join(rel)
        blob = blobs / str(model_layer.get("digest", "")).replace(":", "-")
        size = int(model_layer.get("size") or 0)
        rec = None
        if blob.is_file():
            rec = detect_gguf(blob, budget)
        if rec is None or rec["kind"] in ("unknown",):
            rec = _record(blob, name=name, kind="llm", family="", fmt="ollama", size=size, budget=budget)
        rec.update({"name": name, "format": "ollama", "usable_with": ["ollama"], "stages": ["script"],
                    "warnings": [w for w in rec["warnings"] if "LM Studio" not in w],
                    "details": {**rec["details"], "manifest": str(mf), "ollama_model": name}})
        rec["id"] = model_id(mf)
        rec["path"] = str(mf)
        if not blob.is_file():
            rec["missing"].append("model blob file (Ollama store incomplete)")
        out.append(rec)
    return out


def _hf_name(d: Path) -> str | None:
    for p in [d, *d.parents][:4]:
        m = re.match(r"^models--([^-].*?)--(.+)$", p.name)
        if m:
            return f"{m.group(1)}/{m.group(2)}"
    return None
