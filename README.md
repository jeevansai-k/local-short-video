# ReelForge — local AI reel studio

Turn one story idea into a finished **vertical 1080×1920 MP4** — script, AI voiceover, AI keyframes,
optional AI motion, synced captions and background music — **entirely on your own computer**.
Built for a laptop with an **RTX 3050 6 GB / 16 GB RAM**: it loads **one heavy model at a time**,
checks free memory before every heavy step, unloads models between stages, and can resume any job.

> **Start in mock mode.** No models are needed to try everything: a template script writer, tone
> "speech", placeholder images and real FFmpeg rendering produce a real MP4 so you can test the UI,
> folders, progress bars and export. Plug in real models later.

```
idea ─► script (LLM) ─► you approve ─► voiceover (TTS) ─► timing ─► keyframes (image model)
     ─► optional AI motion (video model) ─► captions ─► FFmpeg assembly ─► quality check
     ─► you approve ─► export (MP4 + SRT + thumbnail + title/description/hashtags)
```

## Highlights

- **Web UI** at <http://127.0.0.1:8000>: dashboard, project folders, story studio with a scene editor,
  live pipeline monitor (overall + step progress, ETA, VRAM/RAM/disk, current model, live log),
  review & export, model manager, approval-based downloads, settings.
- **One folder per story type** (`projects/horror_stories/`, `projects/ai_facts/`…) holding its prompts,
  assets, stories (`story_001/…`), and exported reels.
- **VRAM safety**: single worker process (one job → one model at a time), GPU lock, preflight
  fit check, automatic unloading of Ollama/ComfyUI models, OOM detection with automatic
  resolution step-down, heavy-job confirmation dialog, below-normal process priority.
- **Resumable**: every scene artifact is fingerprinted; re-runs skip unchanged work, a single scene
  can be regenerated, failed steps can be retried, interrupted jobs resume.
- **Model detection** (read-only): GGUF, safetensors, diffusers, Hugging Face cache, Ollama store,
  ComfyUI folders, Kokoro/Piper voices, faster-whisper — with type, size, VRAM estimate,
  "fits in 6 GB" badge and missing-companion warnings.
- **Downloads only with approval**: off by default; source, license, size and sha256 shown first;
  official vs community sources; pause/resume/cancel/verify.
- **Private by default**: binds to 127.0.0.1, blocks DNS-rebinding and cross-site requests,
  no telemetry, no cloud services.

## Quick start (Windows)

1. Install **Python 3.12** (python.org, tick *Add python.exe to PATH*) and **FFmpeg**:
   ```bat
   winget install Gyan.FFmpeg
   ```
2. Double-click **`start.bat`** (or run it from a terminal). The first start creates `.venv`, installs the
   dependencies and opens <http://127.0.0.1:8000>.
3. Create a project (e.g. *Horror Stories*), write an idea, click **Create & write script**, approve the
   script, watch the pipeline, then review and export.

Full guide: [docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md).

## Quick start (Linux / macOS)

```bash
sudo apt install ffmpeg python3.12 python3.12-venv   # or your distro's equivalents
```
```bash
./start.sh
```

Node.js is **not** needed: the compiled web UI is included in `frontend/dist`. Rebuild it only if you
change the UI ([docs/FRONTEND.md](docs/FRONTEND.md)).

## Adding real models (later)

| Stage | Recommended for RTX 3050 6 GB | Engine |
|---|---|---|
| Script | `qwen3:4b` (or `llama3.2:3b`) | Ollama |
| Voice | Kokoro v1.0 ONNX (runs on CPU) | built in (`pip install kokoro-onnx`) |
| Keyframes | FLUX.1 schnell **GGUF Q4_K_S** (+ T5, CLIP-L, VAE) | ComfyUI + ComfyUI-GGUF |
| AI motion (optional) | Wan 2.2 TI2V 5B **GGUF Q4_K_M** | ComfyUI + ComfyUI-GGUF |
| Caption timing (optional) | faster-whisper base/small (CPU) | built in (`pip install faster-whisper`) |
| Assembly | FFmpeg | built in |

Step by step, including exact file names, folders and low-VRAM settings: [docs/MODELS.md](docs/MODELS.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture, folder layout, state schema, pipeline, VRAM safety, detection & download policy |
| [docs/API.md](docs/API.md) | All REST/SSE endpoints |
| [docs/FRONTEND.md](docs/FRONTEND.md) | Pages, components, how to develop the UI |
| [docs/MODELS.md](docs/MODELS.md) | Adding real models, recommended RTX 3050 6 GB settings |
| [docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md) | Windows installation, Ollama/ComfyUI setup, GPU tips |
| [docs/MOCK_MODE.md](docs/MOCK_MODE.md) | Testing everything before downloading models |
| [docs/TESTING.md](docs/TESTING.md) | Automated tests + manual testing checklist |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common errors and fixes |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Future improvements |
| [examples/](examples/) | Example brief, script, FFmpeg commands, ComfyUI template format |

## Project layout

```
reelforge/         Python backend (FastAPI server, worker, pipeline, model runtime, scanner, downloads)
frontend/          React + Vite + Tailwind UI (source + prebuilt dist/)
projects/          your story-type folders (not in git)
models/            default destination for approved downloads (not in git)
data/              database, logs, caches (not in git)
docs/ examples/ scripts/ tests/
start.bat start.ps1 start.sh      launchers
```

## Commands

```bash
python -m reelforge                     # server + background worker (http://127.0.0.1:8000)
```
```bash
python -m reelforge.worker              # run a worker manually (with RF_AUTOSTART_WORKER=false)
```
```bash
python scripts/doctor.py                # environment check
```
```bash
python scripts/make_fake_model_library.py   # tiny fake models to try the Models page
```
```bash
python -m pytest                        # test suite
```

## License

No license file is included yet; add one before sharing the code. Model licenses are shown in the
download dialog and listed in [docs/MODELS.md](docs/MODELS.md) — check them before publishing
monetised content.
