"""Out-of-memory detection and advice."""

from __future__ import annotations

from ..errors import OutOfMemory

OOM_TEXT = (
    "out of memory", "outofmemoryerror", "cuda error: out of memory", "allocation on device", "cudamalloc",
    "not enough memory", "requires more system memory", "failed to allocate", "std::bad_alloc",
)


def is_oom(exc: BaseException | str) -> bool:
    if isinstance(exc, OutOfMemory):
        return True
    text = str(exc).lower() if not isinstance(exc, str) else exc.lower()
    name = type(exc).__name__.lower() if not isinstance(exc, str) else ""
    return "outofmemory" in name or any(t in text for t in OOM_TEXT)


def oom_advice(stage: str, *, width: int | None = None, height: int | None = None,
               frames: int | None = None) -> list[str]:
    tips = ["Close other programs that use the GPU (games, browsers with hardware acceleration, other AI apps)."]
    if stage == "keyframes":
        if width and height:
            tips.append(f"Lower the image size (currently {width}x{height}): use the Safe profile.")
        tips += ["Use a smaller quantization (FLUX Q3_K_S instead of Q4_K_S) or the SD 1.5 / SDXL-Lightning template.",
                 "Start ComfyUI with --lowvram (or --novram as a last resort)."]
    elif stage == "motion":
        if frames:
            tips.append(f"Use fewer frames (currently {frames}; try 17 or 33).")
        tips += ["Use a smaller clip size (384x672) and the Wan 2.2 5B GGUF Q4 template.",
                 "Or switch motion to Ken Burns (no model needed)."]
    elif stage == "script":
        tips += ["Use a smaller LLM (llama3.2:3b, qwen3:4b) or reduce the context size.",
                 "Set OLLAMA_FLASH_ATTENTION=1 and OLLAMA_KV_CACHE_TYPE=q8_0 for Ollama."]
    elif stage == "voiceover":
        tips += ["Run Kokoro on the CPU (turn off 'Use GPU' for TTS)."]
    elif stage == "captions":
        tips += ["Run faster-whisper on the CPU with compute type int8, or use script timing."]
    return tips
