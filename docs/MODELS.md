# Adding real models (and RTX 3050 6 GB settings)

ReelForge runs real models only. Add the models for the stages you want, then bind **one model per stage** in
**Models → Workflow models** (see [WORKFLOW_AND_ENCODING.md](WORKFLOW_AND_ENCODING.md)). Nothing is downloaded
automatically: either put the files on disk yourself, or approve each file in the **Downloads** page (off by default;
see Settings) — it can save to any folder and registers the finished file for you.

| Stage | Engine | Recommended for 6 GB | Where the files go |
|---|---|---|---|
| Script | Ollama | `qwen3:4b` (2.5 GB) · `llama3.2:3b` (2.0 GB) · `qwen2.5:7b` (4.7 GB, partial CPU) | Ollama's own store |
| Voice | Kokoro ONNX (CPU) | `kokoro-v1.0.onnx` + `voices-v1.0.bin` | e.g. `models/tts/kokoro/` |
| Voice (alt.) | Piper (CPU) | `en_US-lessac-medium.onnx` + `.onnx.json` | e.g. `models/tts/piper/` |
| Keyframes | ComfyUI + ComfyUI-GGUF | `flux1-schnell-Q4_K_S.gguf` (6.8 GB) | `ComfyUI/models/unet/` |
| | | `t5-v1_1-xxl-encoder-Q4_K_M.gguf` (2.9 GB) **or** `t5xxl_fp8_e4m3fn.safetensors` (4.9 GB) + `clip_l.safetensors` | `ComfyUI/models/text_encoders/` |
| | | `ae.safetensors` (FLUX VAE) | `ComfyUI/models/vae/` |
| Keyframes (lighter) | ComfyUI | `sdxl_lightning_4step.safetensors` (6.9 GB) or SD 1.5 `v1-5-pruned-emaonly.safetensors` | `ComfyUI/models/checkpoints/` |
| AI motion (optional) | ComfyUI + ComfyUI-GGUF | `Wan2.2-TI2V-5B-Q4_K_M.gguf` (3.4 GB) | `ComfyUI/models/unet/` |
| | | `wan2.2_vae.safetensors` (1.4 GB) | `ComfyUI/models/vae/` |
| | | `umt5-xxl-encoder-Q4_K_M.gguf` **or** `umt5_xxl_fp8_e4m3fn_scaled.safetensors` (6.7 GB) | `ComfyUI/models/text_encoders/` |
| Caption timing (optional) | faster-whisper (CPU) | `Systran/faster-whisper-base` folder (145 MB) | e.g. `models/whisper/faster-whisper-base/` |

Sources (all shown again, with license and checksum, in the download dialog):

* Ollama library: `qwen3:4b`, `llama3.2:3b`, `qwen2.5:7b`.
* Kokoro ONNX files: GitHub release of `thewh1teagle/kokoro-onnx` (`model-files-v1.1`). Model license Apache-2.0.
* Piper voices: Hugging Face `rhasspy/piper-voices`.
* FLUX.1 schnell GGUF: `city96/FLUX.1-schnell-gguf` (community quantization of the Apache-2.0 model).
  T5 GGUF: `city96/t5-v1_1-xxl-encoder-gguf`; fp8 T5 and CLIP-L: `comfyanonymous/flux_text_encoders`;
  VAE: `Comfy-Org/Lumina_Image_2.0_Repackaged` → `split_files/vae/ae.safetensors` (the same FLUX VAE, not gated)
  or the gated official `black-forest-labs/FLUX.1-schnell`.
* SDXL-Lightning: `ByteDance/SDXL-Lightning` (openrail++). SD 1.5: `stable-diffusion-v1-5/stable-diffusion-v1-5`
  (CreativeML OpenRAIL-M).
* Wan 2.2 TI2V 5B: GGUF `QuantStack/Wan2.2-TI2V-5B-GGUF` (community) or the official ComfyUI repackaging
  `Comfy-Org/Wan_2.2_ComfyUI_Repackaged` (now `Comfy-Org/Wan-2.2`), files under `split_files/`. Apache-2.0.
  UMT5 GGUF: `city96/umt5-xxl-encoder-gguf`.
* faster-whisper: `Systran/faster-whisper-base` / `-small` (MIT).

> Check each model's license before publishing monetised videos. FLUX.1 **schnell**, Wan 2.2, Kokoro and
> Qwen3 are Apache-2.0; Llama 3.2 uses the Llama Community License; SD models use OpenRAIL licenses.

## 0. Point ReelForge at your models

1. **Models → Detected models → Model folders**: add each folder that holds models (ComfyUI `models/`,
   `%USERPROFILE%\.ollama\models`, your `models/tts` folder…). Suggested folders found on your PC appear as
   buttons. Scanning only reads file headers.
2. Check the table: type, size, *VRAM est.*, the **6 GB fit** badge, and red *Missing:* lines (e.g. a FLUX
   model without its VAE).
3. Open **Models → Workflow models** and choose a model for each stage (or click **Use** on a model in the table).
   **Save workflow**; the "What the next run will use" card confirms the bindings or lists what is missing.
   Steps, CFG, context size, beam size … live in **Models → Stage parameters**.
4. Start a story. The confirmation dialog shows, per stage, which model loads, whether it fits in memory,
   and how long it may take.

## 1. Script writer — Ollama

1. Install Ollama from <https://ollama.com/download> (it runs in the background and listens on
   `127.0.0.1:11434`).
2. Recommended Ollama settings for 6 GB (Windows: *System → Environment variables*, then restart Ollama;
   Linux: `systemctl edit ollama` → `Environment=`):

   | Variable | Value | Why |
   |---|---|---|
   | `OLLAMA_FLASH_ATTENTION` | `1` | less VRAM for the context |
   | `OLLAMA_KV_CACHE_TYPE` | `q8_0` | halves KV-cache memory |
   | `OLLAMA_MAX_LOADED_MODELS` | `1` | never two models at once |
   | `OLLAMA_NUM_PARALLEL` | `1` | one request at a time |

3. Get a model — in a terminal:
   ```bash
   ollama pull qwen3:4b
   ```
   or approve it in **Downloads** (Ollama pulls it and verifies every layer).
4. **Models → Workflow models → Script writer**: choose `qwen3:4b`; **Stage parameters → 1**: context 4096.

ReelForge sends a JSON schema so the model returns valid JSON, disables "thinking" for models that
support it, unloads the model right after the script (`keep_alive: 0`), and repairs/re-asks up to twice.

**Alternative — GGUF files without Ollama:** run LM Studio's server or `llama-server -m model.gguf
--port 1234`, set *OpenAI-compatible server URL* (`http://127.0.0.1:1234/v1`) and choose Backend
*OpenAI-compatible*. These servers keep the model in VRAM: unload it before images are generated
(ReelForge warns you in the preflight dialog).

## 2. Voice — Kokoro (recommended) or Piper

```bash
pip install -r requirements-optional.txt     # kokoro-onnx, piper-tts, faster-whisper (or run install_optional.bat)
```

**Kokoro**: put `kokoro-v1.0.onnx` and `voices-v1.0.bin` in one folder (for example `models/tts/kokoro/`),
scan it, click **Use** on *kokoro-v1.0*. Voices include `af_heart`, `af_sarah`, `am_michael`, `bf_emma`,
`bm_george` (first letter = language: a/b English US/UK, e Spanish, f French, h Hindi, i Italian, j Japanese,
p Portuguese, z Mandarin; second letter f/m = female/male). Choose the voice per story in the brief.
Kokoro runs on the **CPU** by default (0 VRAM, several times faster than real time on a laptop i7).

**Piper**: put `en_US-lessac-medium.onnx` **and** `en_US-lessac-medium.onnx.json` in one folder, scan, **Use**.

## 3. Keyframes — ComfyUI

1. Install ComfyUI: Windows portable build from the ComfyUI GitHub releases, or `git clone` + `pip install -r
   requirements.txt` with a CUDA build of PyTorch.
2. Install **ComfyUI-Manager**, then install the custom node pack **ComfyUI-GGUF** (city96) and restart.
3. Put the files from the table above into `ComfyUI/models/unet`, `text_encoders` and `vae`.
4. Start ComfyUI for 6 GB:
   ```bat
   python main.py --listen 127.0.0.1 --port 8188 --reserve-vram 0.8 --disable-smart-memory --preview-method none
   ```
   (portable: `python_embeded\python.exe -s ComfyUI\main.py --windows-standalone-build --listen 127.0.0.1
   --reserve-vram 0.8 --disable-smart-memory`). Add `--lowvram` if you still hit out-of-memory errors.
   Or enable **Settings → Managed ComfyUI** with that command so ReelForge starts it for image/video
   stages and stops it afterwards (guaranteed VRAM release).
5. Add `ComfyUI/models` in **Models → Model folders**; click **Use** on the FLUX GGUF, the VAE, the T5 and
   CLIP-L files (they are picked automatically; override them in **Stage parameters → Keyframe images**, where the drop-downs list exactly
   the files ComfyUI can load while it is running).
6. Before each run ReelForge validates the workflow against ComfyUI (`/object_info`) and tells you exactly
   which node or file is missing.

Templates: `flux_schnell_gguf_t2i` (default), `sdxl_t2i` (SDXL-Lightning defaults: 4 steps, cfg 1.5, euler,
sgm_uniform), `sd15_t2i`. Your own ComfyUI workflows: see [examples/comfyui/README.md](../examples/comfyui/README.md).

## 4. AI motion (optional) — Wan 2.2 TI2V 5B in ComfyUI

AI motion is slow on 6 GB (minutes per clip). Use it for 1–3 "hero" scenes; all other scenes get smooth
Ken Burns pan & zoom for free.

1. Files: `Wan2.2-TI2V-5B-Q4_K_M.gguf` → `models/unet`, `wan2.2_vae.safetensors` → `models/vae`
   (the Wan **2.1** VAE does not work with the 5B model), UMT5 encoder → `models/text_encoders`.
2. **Workflow models → AI motion**: choose the Wan model; the template `wan22_ti2v_5b_gguf_i2v` and its slots are filled for you.
3. In the brief choose *Motion: AI motion for selected scenes* and switch on *AI motion* for the scenes you
   want (Story Studio). *Max AI scenes per reel* caps it.
4. Clips are generated as PNG frames (33 frames, 24 fps on the Safe/Balanced profiles) and conformed to the
   scene length (slowed slightly or played back and forth).

## 5. Caption timing (optional) — faster-whisper

Captions are timed from the voice audio by default (exact with Kokoro word timings, estimated per
word). For word-accurate timing put a faster-whisper folder (`config.json`, `model.bin`, `tokenizer.json`,
`vocabulary.txt`) somewhere, scan it, click **Use**. It runs on the CPU with int8; captions keep the script's
spelling and only borrow Whisper's timing.

## Recommended low-VRAM settings — RTX 3050 Laptop 6 GB, 16 GB RAM

| Setting | Value |
|---|---|
| Quality profile | **Safe** (keyframes 576×1024 upscaled to 1080×1920); *Balanced* (720×1280) once things work |
| Motion | Ken Burns; AI motion for ≤ 2–3 scenes at 384×672 or 480×832, 33 frames |
| Reserve VRAM | 0.8 GB (raise to 1.0–1.2 if Chrome/Discord with hardware acceleration stay open) |
| Ask before heavy jobs | on |
| Auto-lower resolution on OOM | on |
| Unload other engines | on |
| Restart worker after each job | on (default in real mode) |
| LLM | `qwen3:4b` or `llama3.2:3b`, context 4096, Ollama variables above |
| TTS | Kokoro on CPU |
| Images | FLUX schnell Q4_K_S, 4 steps, cfg 1 (Q3_K_S if memory errors) — or SDXL-Lightning 4-step |
| Video | Wan 2.2 TI2V 5B Q4_K_M, 20 steps, cfg 5, 33 frames |
| ComfyUI flags | `--reserve-vram 0.8 --disable-smart-memory --preview-method none` (+ `--lowvram` if needed) |
| Encoder | libx264 `medium`, CRF 20 (NVENC only if the CPU is the bottleneck; it uses a little VRAM) |

Laptop tips: plug in the charger and use the *Best performance* power mode; make sure the NVIDIA GPU (not
the integrated GPU) runs ComfyUI/Ollama (NVIDIA Control Panel → Manage 3D settings); close games and other
AI tools. In *NVIDIA Control Panel → CUDA – Sysmem Fallback Policy*, the default lets the driver spill into
system RAM (slow but no crash); *Prefer No Sysmem Fallback* gives quicker, clearer out-of-memory errors that
ReelForge then handles by lowering the resolution.

Rough timings on this class of laptop (they improve as ReelForge measures your machine): script 20–60 s,
voice 5–15 s per minute of narration (CPU), FLUX Q4 keyframe 40–90 s each at 576×1024 (first one slower while
models load), SDXL-Lightning 15–30 s each, Wan 5B clip 4–10 min, assembly about 1–2× the reel length.
