# Workflow models, GPU-first encoding and download folders

ReelForge has no simulated mode. Every stage runs a real model or a real tool; if a stage has no model, the job stops
at that stage with an error that says what to configure (and nothing is written to the story folder).

## 1. One model per stage

**Models → Workflow models** binds a model from your registry (everything the scanner found, plus the tags the local
Ollama daemon reports) to each stage:

| Key | Stage | Accepts | How it runs |
|---|---|---|---|
| `script_model` | Script writer | Ollama tag, or a GGUF served by llama.cpp / LM Studio | Ollama `/api/chat` or OpenAI-compatible `/v1/chat/completions` |
| `voice_model` | Voice | Kokoro v1.0 `.onnx` (+ `voices-v1.0.bin`), Piper `.onnx` voice | ONNX Runtime in-process (CPU by default) / Piper CLI |
| `keyframes_model` | Keyframes | FLUX GGUF, SDXL / SD 1.5 checkpoint inside `ComfyUI/models/…` | ComfyUI workflow template |
| `motion_model` | AI motion | Wan 2.2 TI2V 5B (GGUF or safetensors) inside `ComfyUI/models/…`, or `none` | ComfyUI workflow template; `none` = FFmpeg Ken Burns |
| `caption_model` | Caption alignment | faster-whisper (CTranslate2) folder, or `none` | faster-whisper word timestamps; `none` = TTS / script timing |

**Compatibility is checked twice** — when you save (the API answers `422` with the reason) and every time a job starts
(a model that was deleted, moved or is an incomplete download fails the job before anything loads). Checks: model kind,
architecture family (e.g. a Wan model cannot be a keyframe model, FLUX must be a GGUF for the built-in workflow),
ComfyUI folder placement, incomplete files, and memory fit (`ok` / `offload` / `too_large`, shown as warnings).
VAE and text-encoder companions of FLUX and Wan are filled in from the registry automatically.

**Where it is stored**

| Scope | Location | Precedence |
|---|---|---|
| All projects | app settings (`model_map`), SQLite | lowest |
| One project | `projects/<slug>/config.json` → `model_map` | overrides all-projects |
| One run | `model_map` in the `run` / `preflight` request body | overrides both |

**Workflow presets** (`workflow_presets` in the settings table) store a named model map and, optionally, the stage
parameters (steps, CFG, sampler, context size, beam size …). Loading a preset applies both to the chosen scope.

**VRAM lifecycle.** Stages run strictly in sequence. Before a heavy stage the runtime manager (1) asks every other engine
to release memory — Ollama `keep_alive: 0`, ComfyUI `POST /free`, in-process models are dropped and
`torch.cuda.empty_cache()` is called — (2) waits for VRAM to drop, (3) compares free VRAM with the model's estimate
(`ok` / `offload` / `blocked`), (4) loads, runs and unloads. A `models.plan` event at the start of every job lists the
bindings that run.

## 2. GPU-first encoding with a VRAM-aware CPU fallback

Every FFmpeg video encode — per-scene segments, the final mux and the clips produced from ComfyUI frames — goes through
one planner (`reelforge/media/encoders.py`).

1. **Candidates** (Settings → *Encoder backend*, default *Auto*): NVENC on Windows; NVENC then VAAPI on Linux;
   VideoToolbox on macOS. Codec H.264 (`h264_*`) or H.265 (`hevc_*`).
2. **VRAM pre-flight (NVENC).** Free VRAM is read from NVML / `nvidia-smi` immediately before the encode. If a model is
   still resident and less than *NVENC needs ≥ N MB free VRAM* (default 1024, range 256–8192) is free, no NVENC
   session is started. The CPU encoder is used and the job says why, naming the occupant.
3. **Probe.** A candidate is only chosen after a real 3-frame test encode succeeds (an encoder that exists in the
   FFmpeg build may still have no GPU, driver or render node). Failures show the root cause, e.g. `Cannot load libcuda.so.1`.
4. **CPU.** `libx264` / `libx265` with the configured preset, CRF and threads.

The decision is shown as the stage backend and in the job log / Pipeline page:

| Label | Meaning |
|---|---|
| `GPU [NVENC]` · `GPU [VAAPI]` · `GPU [VideoToolbox]` | hardware encoder used |
| `CPU Fallback [VRAM Occupied by <model>]` | not enough free VRAM for NVENC |
| `CPU [libx264]` / `CPU [libx265]` | no usable hardware encoder, or CPU chosen in Settings |

Quality knob (Settings → *Quality: CRF / CQ / QP*): `libx264 -crf N` · `libx265 -crf N+4` · NVENC `-rc vbr -cq N+1`
(H.264) / `N+5` (HEVC) · VAAPI `-qp N+2` · VideoToolbox fixed 14 Mbit/s. Audio is always AAC-LC (96–320 kbit/s, 48 kHz
stereo) on the CPU, normalised to the loudness target (default −14 LUFS, −1.5 dBTP).
Per-scene segments get their own encoder name in the cache file name, so GPU and CPU segments are never concatenated.

## 3. Download folders

Downloads can be saved to **any folder you can write to**. The destination is validated before the first byte:

* relative paths are placed under `models/`; `~` and environment variables are expanded;
* a drive / filesystem root, an existing file or an unwritable location is rejected with the reason;
* missing folders are created (`mkdir -p`); a temporary file proves write access;
* free space must cover the size of **all files in the request** + 5 % + 1 GiB;
* existing files are never overwritten; resume and checksum verification are unchanged.

`POST /api/downloads/check-destination` gives the live report used by the folder picker. When a download completes, its
folder is added to your model folders (unless a registered folder already contains it), that directory is re-indexed
and companion links are refreshed, so the model is usable in Workflow models immediately.

## 4. Parameter reference (UI → effect)

| Where | Setting | Range / values | Effect |
|---|---|---|---|
| Stage parameters → LLM | Context window `num_ctx` | 2048–16384 tokens | KV-cache VRAM grows linearly with it |
| | Temperature | 0.0–2.0 | softmax temperature; > 1.2 often breaks the JSON |
| | Max new tokens `num_predict` | 256–8192 | hard cap on the script length |
| Stage parameters → TTS | ONNX provider | CPU / CUDA | `CPUExecutionProvider` (0 GB) or `CUDAExecutionProvider` |
| Stage parameters → Keyframes | Steps / CFG / sampler / scheduler | 1–150 / 0–30 | empty = template default (FLUX schnell 4 / 1.0 euler simple; SDXL-Lightning 4 / 1.5 euler sgm_uniform; SD 1.5 25 / 7.0 dpmpp_2m karras) |
| Stage parameters → Motion | Steps / CFG / fps / max AI scenes | 1–100 / 0–20 / 8–30 / 0–10 | Wan 2.2 defaults 20 / 5.0 / 24 fps, 33 frames, 480×832 |
| Stage parameters → Alignment | device / compute type / beam size / VAD | cpu·cuda / int8·int8_float16·float16·float32 / 1–10 / on·off | faster-whisper decoding |
| Settings → Encoding | codec / backend / min free VRAM / CRF / preset / threads / AAC kbit/s / LUFS | see §2 | see §2 |
| Story brief | length, speaking rate, caption words, music gain, ducking | 15–90 s, 0.70–1.30×, 1–8, −40…−6 dB, on/off | see the hints in the form |

## 5. Stale text-model protection

A text-model name can be remembered in four places: global settings, the global model map, per-project overrides and the plan of a
queued job. ReelForge never sends a name the local server does not offer:

* **Startup sanitizer** (and `POST /api/llm/sanitize`): if LM Studio / Ollama is reachable and does not list a saved model, the
  reference is replaced by the best lightweight model that *is* installed (already loaded first, then the largest one rated
  safe for your VRAM) or cleared when the server has none. Every change is recorded and shown on **Models → Workflow models**.
  A server that cannot be reached is left alone (unknown is not dead).
* **Read at execution time:** every model stage (script, voice, keyframes, motion, captions) re-reads the saved configuration
  right before it runs, so a change made while a job waited is used - never the snapshot taken when the job was claimed.
* **Live discovery** (`GET /api/llm/models`): LM Studio via its native `/api/v0/models` (load state, quantisation; falls back to
  `/v1/models`) and Ollama via `/api/tags` + `/api/ps`. Each model gets an estimated size (`parameters × bytes-per-weight + 0.8 GB`)
  and a label such as `4B • ~3.2 GB VRAM — Safe for RTX 3050` or `27B • ~17.0 GB VRAM — High OOM Risk`.
* **Test Model** (`POST /api/llm/test`) sends a 1-token request; `200 OK` proves the server can really load the model.
* **Use for All Text Stages** (`POST /api/llm/use-for-all`) makes one model the text model everywhere and removes the older overrides.
* **Load failures** (LM Studio `400 invalid_request_error` / `SIGSEGV` / "Failed to load model", Ollama out-of-memory) fail the
  stage as `llm_load_failed` without a pointless second attempt. The Pipeline page then shows a banner: pick a smaller model and
  **Use this model & retry** continues from the failed stage with earlier progress kept.

## 6. Full-script fast track

Choose **I already have a full script**, or just paste your script into **New story**: scene markers, timestamps, three or more
paragraphs or 90+ words switch the form to the fast track by itself (with an *Undo* for a long idea that is not a script).
For a story created as an idea, **Use my text as the script (skip AI)** on the story page does the same afterwards
(`POST …/stories/{id}/use-text-as-script`). Your words are never rewritten and no model is called for the script:

1. the text is split locally: `[Scene 2]` markers, then line-start timestamps (they also set each scene's duration hint), then
   blank-line paragraphs (tiny ones merged, long ones split at sentence ends, at most 24 scenes), else balanced sentence groups;
2. `script.json` is written when the story is created and the approval is stamped (`by: user_script`);
3. **Script & Scene Plan** and **Script Approval** are recorded as `Skipped (User Script Provided)`;
4. the run starts at the **Voiceover** (`POST …/run {from_stage: "voiceover"}`); a run from the start also skips both stages.

## 7. Deleting stories

`DELETE /api/projects/{project}/stories/{story}?delete_exports=true` works in any state. A running job is told to stop and the
call waits until the worker has stopped; then the job rows and events are removed and the story folder (script, audio, keyframes,
clips, temp renders, final video, logs) is deleted, plus its exported copies in `output/` when `delete_exports` is on. Only paths
inside that story's own folder (and `output/` files carrying its id) are touched; symlinks are never followed.

## 8. Self-healing services

**Settings → Local services** (and the Dashboard's *Fix & Re-Check All*) can start what is offline:

| Service | Started with | Health check |
|---|---|---|
| LM Studio | `lms server start` | `GET /api/v0/models` or `/v1/models` |
| Ollama | `ollama serve` | `GET /api/version` |
| ComfyUI | Settings → Managed ComfyUI command, else an install found in `~/AI/ComfyUI` | `GET /system_stats` |
| Background worker | supervisor restart | worker heartbeat |
| FFmpeg, TTS, Whisper | not startable (checked only; the message says how to install) | binary / Python package |

Start commands are argument lists (never a shell), the child is detached (`start_new_session` / `DETACHED_PROCESS`) so it survives
ReelForge, and output goes to `data/logs/service_<id>.log`. Health is polled with backoff for about 20 s; a process that exits early
is reported at once with its exit code and last output. If `lms` / `ollama` cannot be found, give the file or its folder
(`PUT /api/system/services/{id}/path`). *Fix & Re-Check All* only starts services your current settings use.

## 9. Dashboard resources hub

`GET /api/system/resources/detail` feeds the hub (GPU / RAM / CPU also stream live every 2 s): VRAM used / total / free,
utilisation, temperature, RAM and CPU, worker state, free space on the models and output drives, bytes used by AI models,
generated stories, exports and temp cache, what is loaded in LM Studio / Ollama right now, and the active model per stage.
**Clear Temp Cache** (`POST /api/system/cache/clear`) removes story `temp/` folders and `data/cache`, skipping stories with a running job;
audio, images, clips, final videos and exports are never touched.

## 10. Models in any folder

A stage list is fed by the model registry, so a model is invisible until its folder is registered. On **Models → Workflow models**,
**Where are your models?** takes the path of a model *file* or *folder* (e.g. `/mnt/data/models/kokoro-v1.0.onnx`), registers the
folder and scans it read-only. Paths already saved in Settings (Kokoro model, Whisper folder) are registered automatically at
start-up. Kokoro is recognised by `kokoro` in the file or folder name, or by the `voices-*.bin` file next to the `.onnx`
(the voices file itself is still required to speak).

**Automatic discovery.** At start-up, and with **Find my models automatically** / **Refresh Models**
(`POST /api/models/auto-discover`), ReelForge registers LM Studio's downloads folder (read from LM Studio's own `settings.json`,
e.g. `/mnt/windows/AI-source/LMmodels`, so a sub-folder such as `reelsmodels/` is covered) and ComfyUI's `models/` folder (from
Settings → Managed ComfyUI or a standard install). A scan never stops at one odd file: the file is skipped with a note.

**Models outside ComfyUI are linked when you save.** An image or video model stored outside ComfyUI is selectable; when the workflow
is saved it is symlinked into the right ComfyUI sub-folder together with the companions its workflow needs (FLUX: `ae` VAE, CLIP-L,
T5-XXL; Wan 2.2: `wan2.2_vae`, UMT5), and the save message lists what was linked. If ComfyUI's models folder is unknown, the
manual **Link into ComfyUI** button is shown instead (`POST /api/models/{id}/link-comfyui`): it creates a symbolic link in `unet/`, `checkpoints/`,
`diffusion_models/`, `vae/`, `text_encoders/` or `loras/` (never copies or moves your file). It needs ComfyUI's models folder
to be registered first. On Windows, symbolic links need Developer Mode; otherwise copy the file or use `extra_model_paths.yaml`.

### If a model still does not show up

Adding a path indexes **that exact file or folder immediately** (it does not wait for a folder walk), and the page tells you what was
recognised or exactly why not: a path that does not exist (with a "drive not mounted?" hint for `/mnt` and `/media`, or the list of
files that *are* in the folder so a typo is easy to spot), no permission to read, a file type that is not a model, or an `.onnx` that is
neither Kokoro-style (name / folder / `voices-*.bin`) nor Piper (`.onnx.json`). Folder scans walk breadth-first, so a model in a
shallow folder is found even when a registered parent also holds a very large, deep tree.

## 11. No script model chosen?

LM Studio and Ollama are equal citizens for the Script writer. If no model is assigned (and none is set in the stage settings), a run
and the preflight look at **both** servers and use the best lightweight installed model: one that is already loaded first, then the
largest one rated safe for your VRAM - never one that would not fit. The choice is for that run only (nothing is saved), shows as
`auto` in the `models.plan` event and as a warning in the log. An explicit choice is never overridden. If neither server has a usable
model the stage stops with a message naming both and how to fix it.

## 12. GGUF files as the Script writer

A `.gguf` LLM file found in a model folder can be chosen for **Script writer (LLM)**. When the script is actually written:

1. if LM Studio serves that file (matched by file name with or without the quant suffix, or the GGUF's own name), LM Studio's model id
   is used;
2. else, if Ollama already has it as `rf-<file name>`, that tag is used;
3. else, if Ollama is running, the file is imported **once** (`POST /api/blobs/sha256:…` + `POST /api/create`; Ollama keeps its own
   copy, your file is only read) and used from there;
4. else the stage stops and says to start LM Studio or Ollama.

Preflight and the start of a run only *plan* this (nothing is copied); the import happens at the Script stage, and never for a pasted
full script or an already-approved script.
