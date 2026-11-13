"""VRAM estimates and 6 GB compatibility status for detected models."""

from __future__ import annotations

from typing import Any

import psutil

from ..runtime.resources import gpu_info

DEFAULT_TARGET_VRAM_GB = 6.0  # the reference laptop (RTX 3050 6 GB) when no GPU is detected


def hardware_budget(reserve_gb: float = 0.8) -> dict[str, Any]:
    gpu = gpu_info()
    total = gpu.total_gb if gpu.available else DEFAULT_TARGET_VRAM_GB
    ram_total = psutil.virtual_memory().total / 1024**3
    return {
        "gpu_detected": gpu.available,
        "gpu_name": gpu.name or "(assuming 6 GB GPU)",
        "vram_total_gb": round(total, 2),
        "vram_budget_gb": round(max(0.5, total - reserve_gb), 2),
        "ram_total_gb": round(ram_total, 1),
        "offload_ram_gb": round(max(0.0, ram_total - 4.0), 1),
    }


def llm_kv_cache_gb(meta: dict[str, Any], arch: str, ctx: int = 4096) -> float:
    def g(k: str) -> Any:
        return meta.get(f"{arch}.{k}")
    layers = g("block_count") or 0
    heads = g("attention.head_count") or 0
    kv_heads = g("attention.head_count_kv") or heads
    emb = g("embedding_length") or 0
    if isinstance(heads, list):
        heads = max(heads) if heads else 0
    if isinstance(kv_heads, list):
        kv_heads = max(kv_heads) if kv_heads else 0
    if not (layers and heads and emb):
        return 0.5
    head_dim = g("attention.key_length") or (emb // heads)
    return round(2 * layers * ctx * kv_heads * head_dim * 2 / 1024**3, 2)


def estimate(kind: str, family: str, weights_gb: float, *, kv_gb: float = 0.0, role: str = "") -> float:
    if kind == "llm":
        return round(weights_gb * 1.03 + kv_gb + 0.35, 2)
    if kind == "image":
        act = 1.0 if family in ("flux", "sd3") else 0.7
        return round(weights_gb + act, 2)
    if kind == "video":
        return round(weights_gb + 1.8, 2)
    if kind in ("vae",):
        return round(weights_gb + 0.6, 2)
    if kind == "text_encoder":
        return round(weights_gb + 0.2, 2)
    if kind in ("tts", "stt"):
        return round(weights_gb * 1.5 + 0.2, 2)
    return round(weights_gb, 2)


def compat_status(kind: str, need_gb: float, weights_gb: float, budget: dict[str, Any], *,
                  cpu_ok: bool = False) -> dict[str, Any]:
    vb = budget["vram_budget_gb"]
    ram = budget["offload_ram_gb"]
    notes: list[str] = []
    if kind in ("lora", "embedding", "upscaler", "controlnet", "clip_vision"):
        return {"status": "ok", "label": "Add-on", "notes": ["Small add-on model; loaded together with a base model."]}
    if cpu_ok:
        notes.append("Runs on the CPU by default (0 GB VRAM).")
        return {"status": "ok", "label": "Fits (CPU)", "notes": notes}
    if need_gb <= vb:
        return {"status": "ok", "label": f"Fits in {budget['vram_total_gb']:.0f} GB", "notes": notes}
    if weights_gb <= ram:
        if kind == "llm":
            notes.append("Ollama will keep some layers on the CPU: works, but generation is slower.")
        elif kind == "text_encoder":
            notes.append("Text encoders run once per prompt; ComfyUI can run them from system RAM.")
        else:
            notes.append("ComfyUI will offload part of the model to system RAM: works, but slower.")
        return {"status": "offload", "label": "Works with offload", "notes": notes}
    notes.append(f"Needs ~{weights_gb:.1f} GB of weights; only ~{ram:.0f} GB of RAM is available for offloading.")
    return {"status": "too_large", "label": "Too large", "notes": notes}
