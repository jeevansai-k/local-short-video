# Testing

## Automated tests

```bash
pip install -r requirements-dev.txt
```
```bash
python -m pytest
```

The suite (`tests/`) covers path safety, project/story storage, schemas, LLM output parsing and repair, the
script parsing, caption timing/chunking/SRT/VTT/ASS, Ken Burns expressions, FFmpeg command builders, a real
FFmpeg render (skipped automatically when FFmpeg is missing), the full pipeline with fake model backends (fingerprints,
regenerating one scene, gates, pause/cancel), the job queue, the runtime manager (exclusivity, unload order,
preflight, OOM), GGUF/safetensors parsing and the read-only scanner, download policy and the resumable
download manager against a local HTTP server, the Ollama/OpenAI-compatible/ComfyUI clients against fake
transports, the Kokoro/Piper adapters with stubs, and the API (Host/Origin/content-type guards, CRUD, SSE).

Frontend:

```bash
cd frontend && npm install && npm run build      # includes a TypeScript type-check
```

## Manual checklist

Tick these after installing on the target laptop. Items marked **(real)** need the models from
[MODELS.md](MODELS.md).

### Installation
- [ ] `start.bat` creates `.venv`, installs requirements, opens http://127.0.0.1:8000
- [ ] `python scripts/doctor.py` shows OK for Python, FFmpeg (libx264 + libass), Web UI build
- [ ] Settings → System check: worker running, network exposure = 127.0.0.1
- [ ] Opening http://<your-LAN-IP>:8000 from another device does **not** work

### Projects and folders
- [ ] Create a project from each preset; folders appear under `projects/` with config, prompts, assets, models, stories, output
- [ ] Switch the active project in the top bar; the folder path updates
- [ ] Edit a prompt template, save, reset to default
- [ ] Upload a music file and a logo; enable the logo; it appears in the next render
- [ ] Save a brief template and load it for a new story

### Story creation and script
- [ ] Idea, topic and full-script modes all produce a script (full script keeps your words)
- [ ] Edit, add, delete and reorder scenes; Save; reload the page — edits persist
- [ ] Brief changes after the script show the "brief changed" notice
- [ ] Regenerate script asks for confirmation before overwriting

### Pipeline
- [ ] Approve & produce → Pipeline shows overall and step progress, ETA, elapsed, stage list, scene grid, live log
- [ ] Current-model card shows loading → loaded → unloading for each heavy stage
- [ ] Pause → stops after the current step; Resume continues; finished scenes are not regenerated
- [ ] Cancel → job cancelled quickly; Run pipeline again reuses finished work
- [ ] Stop the server (Ctrl+C) during a run, start it again → job shows *interrupted*; Resume completes it
- [ ] Kill the worker process in Task Manager → it is restarted; the job becomes resumable
- [ ] Errors show a clear message with "How to fix" advice and a Retry button

### Review and export
- [ ] Video plays (1080×1920), captions are in sync with the voice, music ducks under speech
- [ ] QC report: all checks pass (resolution, codecs, fps, duration, faststart, loudness ≈ −14 LUFS)
- [ ] Edit a scene's image prompt → New image regenerates only that scene; the video re-renders
- [ ] Re-speak one scene; captions still match
- [ ] Approve & export writes MP4, SRT, VTT, thumbnail, metadata.json, publish.txt; copies appear in `output/`
- [ ] Copy buttons for title, description, hashtags work
- [ ] The exported MP4 uploads/plays on your phone

### Models
- [ ] Add folders by typing a path and with the folder browser; suggestions are offered
- [ ] Rescan shows progress; file modification times of model files are unchanged afterwards
- [ ] Models page with your real model folders: types, sizes, VRAM estimates, fit badges and missing companions look right
- [ ] Workflow models: each stage lists only fitting models, an incompatible one is disabled with a reason, Save → "What the next run will use" shows all five bindings, a preset round-trips
- [ ] Download to a brand-new folder outside `models/` (e.g. `D:\AI\x`): folder created, file appears in Detected models and the stage selector without a manual rescan
- [ ] With Ollama's model still loaded and < 1 GB free VRAM the final video reports `CPU Fallback [VRAM Occupied by …]`; with VRAM free it reports `GPU [NVENC]` (needs an NVIDIA GPU)
- [ ] **(real)** ComfyUI running → template slot drop-downs list ComfyUI's files; missing nodes/files are reported
- [ ] **(real)** Engines tab shows Ollama installed/loaded models with VRAM; *Unload all models* frees VRAM

### Downloads
- [ ] With downloads disabled, every download is refused with a clear message
- [ ] Test download: pause, resume (continues from the same byte), cancel (partial file deleted), verify checksum
- [ ] **(real)** Official entry shows URL, license, size, sha256; community entry requires the third-party setting and the checkbox
- [ ] Existing destination files are never overwritten

### Real models and VRAM safety (real)
- [ ] Preflight dialog lists each heavy stage with model, fit and time; *Start safely* needs the checkbox
- [ ] Only one model is in VRAM at a time (watch Task Manager → GPU → Dedicated memory): Ollama unloads before ComfyUI starts
- [ ] Script with Ollama `qwen3:4b` is valid JSON on the first or second try
- [ ] Kokoro voices list appears in the brief; narration sounds right
- [ ] FLUX Q4 keyframes at Safe profile complete without out-of-memory errors
- [ ] Forcing a large size (Quality profile) triggers the automatic resolution step-down note on scenes
- [ ] Opening a game during a run → next heavy stage stops as *blocked* with advice instead of crashing
- [ ] Wan 2.2 clip for one scene completes; the scene plays the clip in the final video
- [ ] faster-whisper alignment (optional) produces word-accurate captions

### Robustness
- [ ] Very long idea text, emoji and non-English text (e.g. Hindi with Kokoro `hf_alpha`) render captions correctly
- [ ] 4:5, 1:1 and 16:9 aspect ratios render at the right size
- [ ] Disk nearly full → clear "not enough disk space" errors
- [ ] Two browser tabs open on the same story stay in sync
