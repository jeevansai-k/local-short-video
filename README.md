<div align="center">

```
 ██████╗ ███████╗███████╗██╗     ███████╗ ██████╗ ██████╗  ██████╗ ███████╗
 ██╔══██╗██╔════╝██╔════╝██║     ██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝
 ██████╔╝█████╗  █████╗  ██║     █████╗  ██║   ██║██████╔╝██║  ███╗█████╗
 ██╔══██╗██╔══╝  ██╔══╝  ██║     ██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝
 ██║  ██║███████╗███████╗███████╗██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗
 ╚═╝  ╚═╝╚══════╝╚══════╝╚══════╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝
```

### 🎬 One idea in. One finished vertical reel out. Zero cloud.

**A fully local AI studio that writes, narrates, illustrates, animates, captions and edits
short-form videos — tuned to run safely on a 6 GB laptop GPU.**

![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React_19-Vite_%2B_Tailwind-61DAFB?logo=react&logoColor=black)
![FFmpeg](https://img.shields.io/badge/FFmpeg-assembly-007808?logo=ffmpeg&logoColor=white)
![VRAM](https://img.shields.io/badge/VRAM-6_GB_friendly-8B5CF6)
![Privacy](https://img.shields.io/badge/cloud-none-EC4899)
![Tests](https://img.shields.io/badge/tests-177_passing-22C55E)

[🌐 Website](https://jeevansai-k.github.io/local-short-video/) ·
[Quick start](#-quick-start) ·
[How it works](#-how-a-reel-is-born) ·
[Safety on 6 GB](#-built-for-a-6-gb-gpu) ·
[Real models](#-plug-in-real-models) ·
[Docs](#-documentation)

</div>

---

## ✨ What it makes

```
                    ┌────────────────────────┐
   "A night guard   │  1080 × 1920  ·  9:16  │   🎙  local AI voiceover
    notices the     │                        │   🖼  AI keyframes per scene
    statues move    │   THE NIGHT GUARD      │   🎥  Ken Burns or AI motion
    every morning"  │                        │   💬  word-by-word captions
          │         │    ▶  0:00 / 0:42      │   🎵  music that ducks under the voice
          └────────►│                        │   📦  MP4 + SRT + thumbnail + post text
                    └────────────────────────┘
```

Ready for **Instagram Reels**, **YouTube Shorts** and **TikTok** — loudness-normalised to −14 LUFS,
`+faststart`, H.264/AAC, with the title, description and hashtags written for you.

## 🎛 Real models, one per stage — no simulation

ReelForge always runs the real thing: your local LLM writes the script, your TTS model speaks it, your diffusion model paints
every keyframe and FFmpeg renders the MP4. A stage without a model stops with a clear message instead of faking output.

In **Models → Workflow models** you bind **one model to each stage** — *Script writer · Voice · Keyframes · AI motion ·
Caption alignment* — from everything detected on your computer (with format, quantisation, size, VRAM estimate and a fit
badge). Incompatible models are greyed out with the reason, bindings can be saved as **presets**, overridden per project or
per run, and the models are loaded **one at a time** with VRAM released in between.

**GPU-first encoding:** the final video is encoded with NVENC (or VAAPI / VideoToolbox) when the GPU has enough free VRAM,
and falls back to `libx264` / `libx265` on the CPU when a model is still occupying it — the job log and Pipeline page say
which one ran (`GPU [NVENC]` or `CPU Fallback [VRAM Occupied by qwen3:4b]`).

**Download anywhere:** the Downloads page saves to any folder you choose (it is created if missing, write access and free space
are checked) and registers the new model automatically.

## 🚀 Quick start

**Windows** — install Python 3.12 (tick *Add to PATH*) and FFmpeg:

```bat
winget install Gyan.FFmpeg
```

then double-click **`start.bat`**. New here? Follow the **[step-by-step guide](docs/GETTING_STARTED.md)**. It creates a virtual environment, installs dependencies and opens
**http://127.0.0.1:8000**.

**Linux / macOS**

```bash
./start.sh
```

**Want everything at once?** One script installs every library ReelForge can use — core, the
local voice/caption engines, test tools and UI packages — then checks FFmpeg, Ollama and your GPU:

```bat
install_all.bat                      :: Windows   (Linux/macOS: ./install_all.sh)
```

Add `--gpu` to run Kokoro on CUDA, `--install-system` to let it install FFmpeg/Ollama, or
`--comfyui C:\AI\ComfyUI` to set up ComfyUI + ComfyUI-GGUF with CUDA PyTorch. It never downloads models.

No Node.js needed — the web UI ships prebuilt. Check your setup any time:

```bash
python scripts/doctor.py
```

## 🎞 How a reel is born

```mermaid
flowchart LR
    A[💡 Brief] --> B[✍️ Script<br/>local LLM]
    B --> C{🧑 You approve}
    C --> D[🎙 Voiceover<br/>TTS]
    D --> E[⏱ Timing]
    E --> F[🖼 Keyframes<br/>image model]
    F --> G[🎥 Motion<br/>optional]
    G --> H[💬 Captions]
    H --> I[🎬 FFmpeg assembly]
    I --> J[✅ Quality check]
    J --> K{🧑 You approve}
    K --> L[📦 Export]
```

Every stage saves its work. Edit one sentence and only that scene is re-spoken; tweak one image
prompt and only that keyframe is re-drawn. Pause, cancel, retry from the failed step, or resume after
a crash — nothing finished is ever redone.

## 🛡 Built for a 6 GB GPU

> *One heavy model at a time. Always.*

| Guardrail | What it does |
|---|---|
| 🔒 **Single worker** | One job runs at a time, behind a GPU lock — two models can never share the card. |
| 🧹 **Unload first** | Ollama and ComfyUI are told to free their memory before the next heavy stage starts. |
| 📏 **Preflight** | Free VRAM and RAM are measured against each model's needs: *fits*, *offload (slower)* or *blocked*. |
| ✋ **Confirm first** | Before any heavy run you see which model loads, whether it fits, and how long it may take. |
| 🧯 **OOM recovery** | Out of memory? The scene is retried one size smaller and the change is noted. |
| 🐢 **Polite priority** | Worker and FFmpeg run below normal priority so your laptop stays usable. |
| 🌡 **Watchful** | Live VRAM, RAM, disk and GPU-temperature meters on every page. |

## 🗂 One folder per series

```
projects/
├── horror_stories/
│   ├── config.json          ← defaults: tone, voice, style, captions, music
│   ├── prompts/             ← script & image prompt templates you can tune
│   ├── assets/              ← music, fonts, logo
│   ├── models/              ← series-specific workflows, voices, LoRAs
│   ├── stories/
│   │   └── story_001/       ← brief · script · audio · images · clips · subtitles · final · logs
│   └── output/              ← finished reels, ready to upload
├── motivation_stories/
├── history_stories/
└── ai_facts/
```

## 🔌 Plug in real models

| Stage | Recommended for RTX 3050 6 GB | Runs on |
|---|---|---|
| ✍️ Script | `qwen3:4b` · `llama3.2:3b` | Ollama |
| 🎙 Voice | Kokoro v1.0 (ONNX) · Piper | CPU — 0 GB VRAM |
| 🖼 Keyframes | FLUX.1 schnell **GGUF Q4** · SDXL-Lightning · SD 1.5 | ComfyUI |
| 🎥 Motion | Wan 2.2 TI2V 5B **GGUF Q4** (opt-in, per scene) | ComfyUI |
| 💬 Caption timing | faster-whisper base/small (optional) | CPU |
| 🎬 Assembly | FFmpeg | CPU |

The **Models** page finds what's already on your disk — GGUF, safetensors, diffusers, Ollama,
ComfyUI folders, voices — and shows size, VRAM estimate, a *fits in 6 GB* badge and any missing
companion files. Click **Use** and it's wired to the right stage.

Nothing downloads on its own: downloads are **off by default**, and every file shows its source,
license, size and checksum for your approval. Full guide → [docs/MODELS.md](docs/MODELS.md)

## 🖥 The studio

| Page | Highlights |
|---|---|
| **Dashboard** | active project, running jobs, recent stories, finished reels, system check |
| **Story Studio** | idea / topic / full-script input, scene-by-scene editor, reusable brief templates |
| **Pipeline** | overall + step progress, ETA, stage timeline, current model, live log, pause / cancel / retry |
| **Review & Export** | player, per-scene regenerate, QC report, copy-ready title, description & hashtags |
| **Models** | folder scanning, **per-stage model selectors + presets**, stage parameters (steps, CFG, beam size…), engine status |
| **Downloads** | approval dialog, official vs community badges, **any destination folder**, pause / resume / verify |
| **Settings** | memory safety, engines, managed ComfyUI, **GPU-first encoder** (codec, backend, VRAM threshold, CRF, loudness) |

## 🔐 Private by design

Listens on `127.0.0.1` only · blocks DNS-rebinding and cross-site requests · engines must live on
your machine or network · no telemetry · no cloud calls · model files are read, never touched.

## 📚 Documentation

| | |
|---|---|
| 🚦 [Getting started](docs/GETTING_STARTED.md) | step-by-step: install, download models, make your first reel |
| 🏗 [Architecture](docs/ARCHITECTURE.md) | processes, folders, state, pipeline, VRAM safety, downloads |
| 🪟 [Windows setup](docs/WINDOWS_SETUP.md) | install, Ollama, ComfyUI, GPU tips |
| 🎛 [Workflow & encoding](docs/WORKFLOW_AND_ENCODING.md) | per-stage models, presets, GPU-first encoder, download folders, parameter reference |
| 🧠 [Models](docs/MODELS.md) | real models + recommended RTX 3050 settings |
| 🔌 [API](docs/API.md) · 🎨 [Frontend](docs/FRONTEND.md) | endpoints, pages, components |
| ✅ [Testing](docs/TESTING.md) · 🩺 [Troubleshooting](docs/TROUBLESHOOTING.md) · 🗺 [Roadmap](docs/ROADMAP.md) | |
| 📄 [Examples](examples/) | brief, script, FFmpeg commands, ComfyUI templates |

## 🛠 For tinkerers

```bash
python -m reelforge                        # server + worker
```
```bash
python -m pytest                           # 178 tests
```
```bash
cd frontend && npm install && npm run dev  # UI hot-reload (set RF_DEV=true)
```

---

<div align="center">

**Made for storytellers with a laptop, an idea, and no patience for upload queues.**

*Check each model's license before publishing monetised videos.*

</div>
