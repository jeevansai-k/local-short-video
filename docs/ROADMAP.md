# Roadmap

Ideas for future versions, roughly in order of value for a 6 GB laptop.

## Models and engines
- In-process **diffusers** backend (SD 1.5 / SDXL / FLUX with GGUF transformer) with every heavy stage in its
  own subprocess for guaranteed VRAM release.
- Kokoro on PyTorch, **llama-cpp-python** for GGUF files without a server, Windows system voices (SAPI) as a
  zero-download fallback.
- One-click "register this GGUF with Ollama" (Modelfile + `ollama create`).
- LTX-Video templates (fast image-to-video), Wan 2.2 turbo/distill LoRAs (fewer steps), AnimateDiff for SD 1.5.
- Character consistency: IP-Adapter / reference-image workflows, per-project LoRAs selectable in the brief.
- Upscaler stage (Real-ESRGAN / 4x-UltraSharp) for sharper keyframes from small generations.
- Voice cloning (only with clear consent/license checks), multi-voice dialogue scenes.

## Pipeline
- Content-addressed artifact cache so reordering scenes never regenerates identical images.
- Cross-fade/xfade and whip transitions; beat-synced cuts to music.
- Animated captions presets (bounce, typewriter), emoji and keyword highlighting, font picker with previews.
- Automatic B-roll suggestions and stock-free generated overlays (particles, light leaks).
- Background-music generation with a small local music model; sound effects per scene.
- Smarter fit-to-duration (rewrite lines instead of changing speed).
- Two-pass loudness normalisation; per-platform export presets (bitrate caps, safe zones).

## Product
- Batch mode: a list of topics → a queue of stories for a series; scheduling at night.
- A/B thumbnails and titles; hook scoring with the local LLM.
- Story templates per series (recurring intro/outro, episode numbers, end cards).
- Platform upload helpers (opt-in, off by default, never automatic).
- Project export/import as a zip; per-project disk-usage view and cleanup.
- Optional password for LAN access; multi-language UI.

## Packaging
- Windows installer / embedded-Python bundle with FFmpeg included.
- Docker image for Linux machines with NVIDIA Container Toolkit.
- Auto-update check (opt-in).
