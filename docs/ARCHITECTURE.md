# ReelForge architecture

This document covers the architecture plan, folder structure, state storage, the pipeline, the
model-runtime/VRAM-safety design, model detection and the download policy.

## 1. Goals and constraints

* Fully local: no cloud service is needed for any core feature; nothing leaves the machine.
* Target hardware: RTX 3050 Laptop 6 GB, 16 GB RAM, mobile i7, Windows or Linux.
* **Never more than one heavy model loaded at a time.** Check memory before loading, unload after use,
  prefer quantized models and CPU offload, warn before heavy jobs.
* Every stage saves its output so work can resume; a single scene can be regenerated.
* Everything for one story type lives in one project folder.
* Runs real models only; a stage without a model stops with an actionable error. One model per stage is chosen in the model map (see [WORKFLOW_AND_ENCODING.md](WORKFLOW_AND_ENCODING.md)).
* Video encoding is GPU-first (NVENC / VAAPI / VideoToolbox) with a VRAM-aware CPU fallback.

## 2. Processes

```
Browser (React SPA) ──REST /api/*──►  FastAPI server  (127.0.0.1:8000, uvicorn)
       ▲  SSE /api/events, /api/jobs/{id}/stream     │  serves frontend/dist
       └─────────────────────────────────────────────┤
                                                     ├─ event pump      (polls job_events → SSE)
                                                     ├─ resource sampler (NVML / nvidia-smi / psutil, every 2 s)
                                                     ├─ model scanner    (thread, read-only)
                                                     ├─ download manager (threads, Range resume, sha256)
                                                     └─ worker supervisor (spawn / heartbeat / restart)
                                                                │
                              SQLite data/reelforge.db (WAL) ◄──┼──► jobs, job_events, worker_status,
                                                                │    model_folders, models, downloads,
                                                                │    perf_stats, settings
   Worker process  python -m reelforge.worker  (below-normal priority, holds data/locks/gpu.lock)
     claim job → PipelineRunner → stage functions → ModelRuntimeManager.exclusive(...)
       → backends: ollama | openai_compat | kokoro_onnx | piper | comfyui | faster_whisper | ffmpeg
     writes projects/<p>/stories/<s>/{state.json, outputs, logs/} and job_events rows
```

* **One worker** claims one job at a time from the SQLite queue, so at most one heavy model is ever
  loaded. A cross-process file lock (`data/locks/gpu.lock`) stops a second worker from starting by mistake.
* The **supervisor** (inside the server) starts the worker, restarts it after a crash (with back-off,
  max 5 crashes per 5 min), kills it if its heartbeat is stale for 45 s, and marks its running job
  `interrupted` (resumable). The worker exits if the server process dies (no orphans).
* **Worker recycling** (default in real mode): the worker exits after each job and a fresh one is
  started, which guarantees that all in-process memory (CUDA context, ONNX sessions) is returned.
* External engines (Ollama, ComfyUI, LM Studio) are separate processes; ReelForge controls their memory
  through their APIs (see §6). ComfyUI can optionally be *managed*: started for a stage and stopped after.

Settings are layered: `.env` (bootstrap: host, port, folders, offline) → database settings (UI) →
project `config.json` overrides → per-story `brief.json`.

## 3. Repository layout

```
reelforge/
  __main__.py            python -m reelforge  (bind guard, uvicorn, browser)
  config.py              RF_* settings from env/.env
  errors.py              error hierarchy with code + message + advice[]
  security.py            safe_join, slug/relpath validation, Windows reserved names, local-URL guard
  db.py                  SQLite (WAL, migrations via PRAGMA user_version)
  settings_store.py      UI settings (AppSettings) persistence
  logging_setup.py       console + rotating logs with secret redaction
  util/                  atomic JSON writes, file locks, retry, text, time helpers
  schemas/               Pydantic models: brief, script, state/timeline, project, settings
  projects/              project folders, presets, story storage
  llm/                   prompt templates, JSON parsing/repair, splitter
  media/                 ffmpeg runner, probe, audio, captions, Ken Burns, encoders (GPU-first planner), assembly, thumbnail
  backends/              base interfaces, Ollama, OpenAI-compatible, Kokoro-ONNX, Piper, faster-whisper,
                         comfyui/ (client, templates, workflows/*.json, managed process), registry
  runtime/               ModelRuntimeManager, resources, engine control, OOM, profiles, estimates
  pipeline/              stages, runner, context, gates, stage_*.py
  jobs/                  queue, events, supervisor
  worker/                worker loop
  models/                scanner, GGUF/safetensors readers, detectors, compatibility, catalog
  downloads/             policy, inspection, manager
  api/                   app factory, middleware, SSE hub, preflight, routes/*
frontend/                React UI (src/ + prebuilt dist/)
docs/ examples/ scripts/ tests/
```

## 4. Storage and state

### Project folder

```
projects/<slug>/
  config.json                     name, preset, defaults for new briefs, stage model overrides, brand (logo)
  prompts/                        script_system.md, script_user.md, repair.md, image_style.txt,
                                  negative.txt, motion_style.txt, brief_templates/*.json
  assets/music/  assets/fonts/  assets/logo.png
  models/workflows/  models/voices/  models/loras/      project-specific model files (scanned)
  stories/story_001/
    brief.json  script.json  state.json  timeline.json
    audio/      scene_01.wav (+ .json word timings) … narration.wav
    images/     scene_01.png (+ .json: prompt, seed, size, fingerprint)
    clips/      scene_03.mp4 (AI motion, only for selected scenes)
    subtitles/  captions.srt  captions.vtt  captions.ass
    final/      reel.mp4  thumbnail.jpg  captions.srt/.vtt  metadata.json  publish.txt  qc_report.json
    logs/       pipeline.log  events.jsonl  ffmpeg_assembly.log
    temp/       segments/ (cached per-scene renders), concat.txt, video_concat.mp4
  output/       20261113_story_001_the_last_train.mp4 (+ .srt .jpg .txt)      exported reels
```

JSON Schemas for every file are in [schemas/](schemas/) (generated by `scripts/export_schemas.py`).
All JSON writes are atomic (temp file + `os.replace`, retried on Windows file locks); `state.json`
updates take a per-story file lock.

* **brief.json** — `input_mode` (idea | topic | full_script), `idea`, `story_type`, `language`, `tone`,
  `target_duration_s`, `voice{voice_id, speed}`, `visual_style`, `aspect_ratio` (9:16, 4:5, 1:1, 16:9),
  `motion_mode` (kenburns | ai_selected | ai_all | static), `captions{…}`, `music{…}`,
  `quality_profile` (safe | balanced | quality), `auto_approve`, `fit_to_duration`, `scene_gap_s`, `seed`.
* **script.json** — `title`, `hook`, `visual_bible`, `scenes[]` (`id`, `narration`, `caption_text`,
  `on_screen_text`, `image_prompt`, `negative_prompt`, `motion_prompt`, `camera_move`, `use_ai_motion`,
  `seed`), `publish{title, description, hashtags, thumbnail_text, thumbnail_scene}`, `generated_by`.
* **state.json** — per stage: `status`, timings, attempts, message, error (with advice), backend, model,
  fingerprint, warnings, and per-scene `items{status, fingerprint, output, seed, notes}`; plus
  `approvals{script, final}` (each with the fingerprint that was approved), `force_regen`, `outputs`.
* **timeline.json** — per scene start/end, audio file and duration, gap, word timings, total duration.

### SQLite (`data/reelforge.db`)

| Table | Purpose |
|---|---|
| `jobs` | queue: status (queued, running, cancelling, paused, awaiting_approval, blocked, completed, failed, cancelled, interrupted), plan (from/until stage, flags), progress, ETA, control flag (pause/cancel), error |
| `job_events` | append-only events (progress, logs, stage/model/job events); streamed via SSE; pruned after 7 days (the story's `events.jsonl` keeps the permanent copy) |
| `worker_status` | heartbeat, state, current job, loaded model |
| `model_folders`, `models` | registered folders and cached scan results |
| `downloads` | approved downloads with progress and status |
| `perf_stats` | moving averages of measured stage times for better ETAs |
| `settings` | UI settings (`AppSettings`) |

## 5. Pipeline

| # | Stage | Engine | Output |
|---|---|---|---|
| 1 | brief | — | validated brief |
| 2 | script | LLM | script.json — JSON-schema constrained output → validation → up to 2 repair prompts → deterministic fallback for full scripts |
| 3 | script_review | **you** | approval (job waits as `awaiting_approval`) |
| 4 | voiceover | TTS | one WAV per scene (sentence by sentence) + narration.wav; optional fit-to-duration re-speak |
| 5 | timing | — | timeline.json from real audio durations; word timings from TTS or syllable-weighted estimate |
| 6 | keyframes | image model | one PNG per scene at the profile size; retry with new seed; OOM → smaller size |
| 7 | motion | video model (optional) | MP4 clips for scenes marked for AI motion; others use Ken Burns |
| 8 | captions | script timing / faster-whisper | SRT, VTT, ASS (karaoke word highlight) |
| 9 | assembly | FFmpeg | cached segments → concat → captions, logo, ducked music, loudnorm −14 LUFS, H.264/AAC +faststart |
| 10 | quality_check | ffprobe/FFmpeg | resolution, codecs, fps, duration, faststart, loudness, silence, black frames, size |
| 11 | final_review | **you** | approval |
| 12 | export | — | final files + copies in the project's `output/` |

**Resumability.** Each scene artifact stores a fingerprint (sha256 of its inputs: text, prompts, seed,
size, backend, model settings). A run skips anything whose fingerprint still matches, so:

* editing one narration regenerates only that scene's audio (then timing/captions/assembly, which are cheap);
* editing one image prompt regenerates only that keyframe (and its clip);
* "Regenerate scene" marks the scene in `force_regen` (with a new seed) and queues a run;
* a failed job resumes at the failed stage (*Retry*); a paused/blocked/interrupted job continues where it stopped.

**Control.** Pause takes effect after the current scene (models are unloaded while paused). Cancel is
immediate: ComfyUI gets `/interrupt`, the Ollama stream is closed, FFmpeg process trees are killed.

**Progress.** Stage weights come from time estimates, so the overall bar tracks time. The step bar shows
item/sub-step progress (sampler steps from the ComfyUI WebSocket, streamed tokens from Ollama, FFmpeg
`-progress` output time). The ETA is corrected by the speed observed so far in the job; measured
durations are stored (`perf_stats`) and improve future estimates.

## 6. Model runtime and VRAM safety

`ModelRuntimeManager.exclusive(stage, backend)` wraps every heavy stage:

1. **Exclusive**: thread lock inside the worker; the worker also holds the global GPU file lock.
2. **Release other engines** (setting *Unload other engines*): Ollama models are unloaded
   (`keep_alive: 0` for each model in `/api/ps`), ComfyUI gets `POST /free {unload_models, free_memory}`;
   then VRAM is polled until it settles.
3. **Preflight**: estimated need (model size + context/activations) is compared with free VRAM minus a
   reserve (default 0.8 GB for the Windows desktop) and with free RAM:
   * `ok` — fits;
   * `offload` — engine can offload (Ollama, ComfyUI): continue with a "slower" warning;
   * `blocked` — less than ~1 GB VRAM free or RAM far too low: the job stops as `blocked` with advice
     and the list of processes using the GPU; press *Resume* after freeing memory.
4. **Load → run → unload** with `model.loading/loaded/unloading/unloaded` events (VRAM before/after),
   shown in the Pipeline page. Managed ComfyUI is stopped after the stage when configured.
5. **OOM handling**: CUDA OOM text, ComfyUI `execution_error` and Ollama memory errors are detected. With
   *Auto-lower resolution* on, the item is retried one size step down (keyframes ×0.8 per side down to
   640 px; clips first fewer frames, then smaller) and the downgrade is noted on the scene; otherwise the
   stage fails with a ladder of fixes (smaller size → fewer frames → smaller quant → `--lowvram` → CPU).

Other safeguards: heavy-job confirmation dialog with per-stage fit and time estimate; worker and FFmpeg
at below-normal priority; FFmpeg threads = cores − 2; disk-space checks before downloads/assembly;
GPU temperature warning ≥ 85 °C; TTS (Kokoro/Piper) and Whisper run on the CPU by default.

**Profiles** (`brief.quality_profile`): *safe* — keyframes 576×1024, AI clips (if enabled) 384×672 ×
33 frames; *balanced* — 720×1280, clips 480×832 × 33 (max 3); *quality* — 864×1536, clips 704×1280 × 49.
Sizes respect model constraints (FLUX ×16, SDXL ×8, Wan ×32 and 4k+1 frames) and are reshaped for
other aspect ratios with the same pixel budget.

## 7. Model detection (read-only)

The scanner walks registered folders (plus the app `models/` folder) with `os.scandir`, depth ≤ 8,
≤ 200 000 entries, 90 s budget; it skips hidden/system folders, follows file symlinks (Hugging Face cache)
but not folder symlinks, opens files read-only and reads **headers only**. Pickle formats (`.ckpt/.pt/.pth/.bin`)
are never unpickled — only name and size are reported, with a warning.

* **Folder detectors**: Ollama store (manifests → GGUF blob), diffusers (`model_index.json`, checks every
  component's weights), transformers (`config.json` + weights), faster-whisper (CTranslate2), Kokoro, Piper,
  Hugging Face cache (`models--org--name`).
* **File parsers**: GGUF (metadata + tensor directory, quant type, architecture, layer/head counts),
  safetensors (8-byte length + JSON header). Classification by tensor names/shapes: FLUX, SDXL, SD1.5/2, SD3,
  Wan (5B vs 14B by hidden size / 48 input channels), LTX, Hunyuan, VAEs by latent channels (SD 4, FLUX 16,
  Wan 16/48 with 5-D convs), T5 vs UMT5 by vocabulary, CLIP-L/G, LoRA, ControlNet, upscalers, LLMs.
* **ComfyUI** sub-folder names (`checkpoints`, `unet`, `diffusion_models`, `vae`, `text_encoders`, …) give
  the type and the name ComfyUI uses.
* **Result per model**: kind, family, format, quant, size, parameters, VRAM estimate, compatibility
  (`ok` / `offload` / `too_large` / `unknown`), notes, usable backends and stages, incomplete-download flag
  (file smaller than its header), and missing companions (FLUX → VAE + T5 + CLIP-L; Wan 2.2 5B → Wan 2.2 VAE +
  UMT5; Kokoro → voices file; Piper → `.onnx.json`).
* The *Use* button maps a detected model to the right stage setting (e.g. a FLUX GGUF → `flux_schnell_gguf_t2i`
  template, unet slot).

## 8. Download policy

* **Off by default**; `RF_OFFLINE=true` disables all outbound requests. Nothing downloads automatically.
* Every download needs an explicit approval request from the UI (`approve: true`). The server re-inspects
  the source itself and never trusts sizes/checksums from the browser.
* **Trust tiers**: *official* (the model author's own repository, ComfyUI's official repackaging,
  Ollama library, the kokoro-onnx release) · *community* (other Hugging Face uploaders, e.g. GGUF
  quantizations) · *third-party* (other URLs). Community/third-party need the *Allow third-party sources*
  setting **and** a per-download acknowledgement.
* The approval dialog shows URL, publisher, tier, license, gated status (HF token from `.env` if needed),
  size, sha256 (when published) and the destination: **any folder you can write to** (created if missing, write
  access and free space verified up front, then registered and indexed automatically when the download completes).
* HTTPS only; redirects only to the original host's CDNs. Files download to `<name>.part` with resume
  metadata, resume with HTTP Range, are sha256-verified and then atomically renamed. Existing files are
  never overwritten. Pause, resume, cancel (deletes the partial file) and verify are supported.
  Ollama models are pulled by the local Ollama daemon (which verifies every layer).

## 9. Security

* Binds to 127.0.0.1; refuses other addresses unless `RF_ALLOW_LAN=true`.
* Host-header allow-list (DNS-rebinding protection), Origin check on state-changing requests (CSRF
  protection), JSON-only request bodies (uploads only for assets), no CORS (except the Vite dev origin in
  dev mode).
* Path safety: slugs, story/scene id patterns, Windows reserved names, `safe_join` with symlink resolution;
  file serving only from the story/project folders with an extension allow-list; uploads sanitised and
  size-limited.
* Engine URLs must be loopback/private unless `RF_ALLOW_REMOTE_BACKENDS=true` — story text is never sent off
  the machine by accident.
* The worker sets `HF_HUB_OFFLINE=1` and disables telemetry for any library it loads; FastAPI's optional
  OpenTelemetry hooks are switched off; Swagger UI (CDN assets) is disabled.
* Secrets: only an optional `HF_TOKEN` in `.env` (git-ignored); log output is redacted.
* LLM output is treated as data: parsed, validated and length-limited; it never selects files.
