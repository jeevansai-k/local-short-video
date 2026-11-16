# Troubleshooting

Every error in the UI shows a **How to fix** list. Logs: `data/logs/app.log`, `data/logs/worker.log`,
and per story `logs/pipeline.log` + `logs/ffmpeg_assembly.log`.

| Problem | Fix |
|---|---|
| **FFmpeg was not found** | `winget install Gyan.FFmpeg`, reopen the terminal; or set `RF_FFMPEG_PATH` / `RF_FFPROBE_PATH` in `.env`. |
| Captions are not burned in | Your FFmpeg has no libass (Doctor shows it). Install a "full" build. SRT is still exported. |
| **Worker stopped** / jobs stay *queued* | Settings → Worker → Restart. Check `data/logs/worker.log`. After 5 crashes in 5 minutes it stays off until you restart it. |
| "Another ReelForge worker is already running" | A second ReelForge instance is open. Close it (one worker per machine protects the GPU). |
| Job **interrupted** | The worker or server stopped mid-job. Press **Resume** — finished work is kept. |
| Job **blocked** (not enough free memory) | Close GPU-heavy apps (games, browsers with hardware acceleration), press *Unload all models* (Models → Engines), then **Resume**. Raise *Reserve VRAM* if the desktop needs more. |
| **Out of GPU memory** | Use the Safe profile; FLUX Q3_K_S instead of Q4_K_S; fewer AI-motion scenes / frames; start ComfyUI with `--lowvram`; keep *Auto-lower resolution* on. |
| **Cannot reach Ollama** | Start the Ollama app or `ollama serve`; check the URL in Settings (`http://127.0.0.1:11434`). |
| Ollama model not installed | `ollama pull qwen3:4b` or approve it in Downloads. |
| Script "not usable after 3 attempts" | Small models occasionally fail: Retry, use `qwen3:4b`/`qwen2.5:7b`, shorten the idea, or write the script yourself. |
| **Cannot reach ComfyUI** | Start it with `--listen 127.0.0.1 --port 8188`, or enable *Managed ComfyUI* with your launch command. |
| ComfyUI "has no node type UnetLoaderGGUF" | Install **ComfyUI-GGUF** with ComfyUI-Manager and restart ComfyUI. |
| "Model file … is not available in ComfyUI" | Put it in the folder named in the message (e.g. `ComfyUI/models/unet`) and restart/refresh ComfyUI; check the slot name in Stage assignment. |
| Wan clip looks broken / errors | Use `wan2.2_vae.safetensors` (not the Wan 2.1 VAE); width/height multiples of 32; frames 17/33/49. |
| LLM server error 400: "Failed to load model … SIGSEGV" | The model is too big for your PC and LM Studio crashed loading it. The Pipeline page offers a smaller model with **Use this model & retry**; or pick one in **Models → Workflow models** (use **Test Model** first). Saved models the server no longer has are fixed automatically at start-up. |
| Kokoro: "voices file not set" | Point *Kokoro voices file* to `voices-v1.0.bin` (Models → Stage parameters → 2 · Voiceover). |
| Kokoro/Piper/faster-whisper "not installed" | `install_optional.bat` (or `pip install -r requirements-optional.txt` inside `.venv`). |
| Voice name not available | The brief's voice belongs to another TTS; pick one from the Voice list. |
| Download refused | Settings/Downloads: enable model downloads (and third-party sources for community files). Gated Hugging Face repos need `HF_TOKEN` in `.env` after accepting the license on the website. |
| Checksum mismatch | The partial file is deleted; download again. |
| "Path traversal is not allowed" / invalid name | Use simple names (letters, numbers, `-`, `_`). |
| Port 8000 in use | Set `RF_PORT=8010` in `.env`. |
| Page says "Server offline" | The terminal running ReelForge was closed; start it again. |
| UI not found ("API is running") | `frontend/dist` is missing: `cd frontend && npm install && npm run build`. |
| Antivirus slows/locks files | Exclude the ReelForge folder and the ComfyUI models folder from real-time scanning. |
