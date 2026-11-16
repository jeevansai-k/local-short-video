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
