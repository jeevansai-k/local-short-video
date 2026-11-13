# Getting started — step by step (Windows)

Four parts, each one works on its own:

- **Part 1:** install and test everything in mock mode — no AI models, about 15 minutes.
- **Part 2:** add the real AI models one stage at a time.
- **Part 3:** make your own short video.
- **Part 4:** fix common problems.

Run every command in **PowerShell** (Start → type `PowerShell` → Enter).

> In this guide, `C:\ReelForge` is the ReelForge folder and `C:\AI\ComfyUI_windows_portable` is the ComfyUI
> folder. If you use other locations, change those paths in the commands.

---

## Part 1 — Install and test (no AI models)

### Step 1. Install Python 3.12
1. Go to **https://www.python.org/downloads/windows/** and download the **Python 3.12.x Windows installer (64-bit)**.
2. Run it. On the first screen **tick "Add python.exe to PATH"**, then click *Install Now*.
3. Close PowerShell, open a new one, and check:
   ```powershell
   python --version
   ```
   It should print `Python 3.12.x`.

### Step 2. Install Git and FFmpeg
```powershell
winget install -e --id Git.Git
```
```powershell
winget install -e --id Gyan.FFmpeg
```
**Close PowerShell and open a new one**, then check both:
```powershell
git --version
```
```powershell
ffmpeg -version
```
If `winget` is missing: Git from **https://git-scm.com/download/win**; FFmpeg "full" build from
**https://www.gyan.dev/ffmpeg/builds/**, unzipped to `C:\ffmpeg`, with `C:\ffmpeg\bin` added to PATH.

### Step 3. Download ReelForge
```powershell
git clone https://github.com/jeevansai-k/local-short-video.git C:\ReelForge
```
```powershell
cd C:\ReelForge
```
Or on GitHub click **Code → Download ZIP** and extract it to `C:\ReelForge`.

### Step 4. Install every library
```powershell
.\install_all.bat
```
Takes 2–5 minutes. At the end you should see `[ OK ]` for Python, FFmpeg and "Python libraries".
`[INFO]` lines for Ollama or the NVIDIA driver are fine for now.

Options (see `scripts/install_all.py`): `--gpu` runs Kokoro on the GPU, `--install-system` installs FFmpeg/Ollama
with winget if missing, `--comfyui C:\AI\ComfyUI` sets up ComfyUI + ComfyUI-GGUF with CUDA PyTorch.
It never downloads AI models.

### Step 5. Start ReelForge
```powershell
.\start.bat
```
Your browser opens **http://127.0.0.1:8000**. Leave the PowerShell window open; press **Ctrl+C** in it to stop.

### Step 6. Make a test reel in mock mode
The app starts in **mock mode**: script, voice and pictures are placeholders, but the final MP4 is real.
1. On the **Dashboard**, click the **Horror Stories** tile. This creates `C:\ReelForge\projects\horror_stories\`.
2. Type an idea, e.g. *"A night guard notices the museum statues have moved every morning."*
3. Click **Create & write script**. The script appears in a few seconds.
4. Change a line if you like, then click **Approve & produce video**.
5. Watch the **Pipeline** page: progress bars, ETA, stages, scene pictures and the live log.
6. When it says *"The reel is ready for your review"*, open **Review & Export**, play the video, click **Approve & export**.
7. Your files are in `C:\ReelForge\projects\horror_stories\output\`: `.mp4`, `.srt` captions, `.jpg` thumbnail, `.txt` post text.

✅ If this works, the whole framework works on your laptop.

---

## Part 2 — Add the real AI models

Add one stage at a time; stages you haven't set up stay on mock. When ready: **Settings → Mode → Real models**.

### Step 7. Script writer: Ollama (≈2.5 GB)
1. Install Ollama:
   ```powershell
   winget install -e --id Ollama.Ollama
   ```
   (or **https://ollama.com/download**).
2. Low-VRAM settings, one at a time:
   ```powershell
   setx OLLAMA_FLASH_ATTENTION 1
   ```
   ```powershell
   setx OLLAMA_KV_CACHE_TYPE q8_0
   ```
   ```powershell
   setx OLLAMA_MAX_LOADED_MODELS 1
   ```
   ```powershell
   setx OLLAMA_NUM_PARALLEL 1
   ```
   Quit Ollama from the system tray and start it again.
3. Download the model:
   ```powershell
   ollama pull qwen3:4b
   ```
4. In ReelForge: **Models → Stage assignment → 1 · Script writer** → Backend **Ollama**, Model **`qwen3:4b`** → **Save**.

### Step 8. Voice: Kokoro (≈350 MB, runs on the CPU)
```powershell
mkdir C:\ReelForge\models\tts\kokoro -Force
```
```powershell
curl.exe -L -o C:\ReelForge\models\tts\kokoro\kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx
```
```powershell
curl.exe -L -o C:\ReelForge\models\tts\kokoro\voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin
```
In ReelForge: **Models → Detected models → Rescan all**, then click **Use** on **kokoro-v1.0**.
Pick a voice per story, e.g. `am_michael` (male), `af_heart` (female), `bm_george` (British male).

### Step 9. Images: ComfyUI + FLUX schnell (≈10 GB)
**9a. Install ComfyUI**
1. ```powershell
   winget install -e --id 7zip.7zip
   ```
2. From **https://github.com/comfyanonymous/ComfyUI/releases** download **ComfyUI_windows_portable_nvidia.7z**.
3. Right-click → 7-Zip → Extract Here; move the folder to `C:\AI\ComfyUI_windows_portable`.

**9b. Add the GGUF add-on**
```powershell
cd C:\AI\ComfyUI_windows_portable
```
```powershell
git clone https://github.com/city96/ComfyUI-GGUF ComfyUI\custom_nodes\ComfyUI-GGUF
```
```powershell
.\python_embeded\python.exe -s -m pip install -r ComfyUI\custom_nodes\ComfyUI-GGUF\requirements.txt
```

**9c. Download the four FLUX files** (keep the names exactly — ReelForge's FLUX workflow uses them by default)
```powershell
$M = "C:\AI\ComfyUI_windows_portable\ComfyUI\models"
```
```powershell
mkdir "$M\unet","$M\text_encoders","$M\vae" -Force
```
```powershell
curl.exe -L -o "$M\unet\flux1-schnell-Q4_K_S.gguf" https://huggingface.co/city96/FLUX.1-schnell-gguf/resolve/main/flux1-schnell-Q4_K_S.gguf
```
```powershell
curl.exe -L -o "$M\text_encoders\t5-v1_1-xxl-encoder-Q4_K_M.gguf" https://huggingface.co/city96/t5-v1_1-xxl-encoder-gguf/resolve/main/t5-v1_1-xxl-encoder-Q4_K_M.gguf
```
```powershell
curl.exe -L -o "$M\text_encoders\clip_l.safetensors" https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/clip_l.safetensors
```
```powershell
curl.exe -L -o "$M\vae\ae.safetensors" https://huggingface.co/Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors
```
In a new PowerShell window, run the `$M = ...` line again first.

**9d. Start ComfyUI** (in a **second** PowerShell window; leave it open)
```powershell
cd C:\AI\ComfyUI_windows_portable
```
```powershell
.\python_embeded\python.exe -s ComfyUI\main.py --windows-standalone-build --listen 127.0.0.1 --port 8188 --reserve-vram 0.8 --disable-smart-memory --preview-method none
```

**9e. Connect it in ReelForge**
1. **Models → Detected models → Model folders**: add `C:\AI\ComfyUI_windows_portable\ComfyUI\models`.
2. **Models → Engines**: ComfyUI shows *running* and **GGUF nodes: installed**.
3. **Models → Stage assignment → 3 · Keyframe images**: Backend **ComfyUI**, Template **FLUX.1 schnell (GGUF)** → **Save**.
   Missing files are listed in red there.

### Step 10 (optional). AI motion: Wan 2.2 (≈6 GB, slow on 6 GB)
```powershell
curl.exe -L -o "$M\unet\Wan2.2-TI2V-5B-Q4_K_M.gguf" https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/main/Wan2.2-TI2V-5B-Q4_K_M.gguf
```
```powershell
curl.exe -L -o "$M\vae\wan2.2_vae.safetensors" https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors
```
```powershell
curl.exe -L -o "$M\text_encoders\umt5-xxl-encoder-Q4_K_M.gguf" https://huggingface.co/city96/umt5-xxl-encoder-gguf/resolve/main/umt5-xxl-encoder-Q4_K_M.gguf
```
Then **Stage assignment → 4 · AI motion clips** → Backend **ComfyUI**, Template **Wan 2.2 TI2V 5B (GGUF)** → **Save**.
In a story's brief set Motion to **"AI motion for selected scenes"** and turn on **AI motion** for 1–2 scenes only.

### Step 11 (optional). Word-accurate captions: faster-whisper
```powershell
$W = "C:\ReelForge\models\whisper\faster-whisper-base"; mkdir $W -Force
```
```powershell
foreach ($f in "config.json","model.bin","tokenizer.json","vocabulary.txt") { curl.exe -L -o "$W\$f" "https://huggingface.co/Systran/faster-whisper-base/resolve/main/$f" }
```
Then **Models → Rescan all** → **Use** on **faster-whisper-base**.

> **Or download inside the app:** **Downloads** → turn on *Allow model downloads* (and *Allow third-party sources*
> for the community GGUF files) → **Download…** → check source, license, size and checksum → approve.

### Step 12. Switch to real models
**Settings → Mode → Real models**. Keep the **Safe** profile at first. Before each heavy run a dialog shows which
model loads, whether it fits in memory and how long it may take — tick the box and click **Start safely**.

---

## Part 3 — Make your own short video

Running: ReelForge (`.\start.bat`), Ollama (tray icon), ComfyUI (Step 9d window) if set up.

1. **Projects → New project** — name it (e.g. *Motivation Stories*), pick a preset.
2. **New story** — choose *Story idea*, *Topic* or *Full script*; set length (30–45 s), voice, tone, visual style;
   Motion **Ken Burns**, profile **Safe**; music on if you want.
3. **Create & write script**.
4. Edit narration, image prompts, scene order, title, description and hashtags → **Save**.
5. **Approve & produce video** → confirm.
6. Watch **Pipeline**. **Pause** stops after the current step; on failure the error says how to fix it and
   **Retry failed step** continues from there.
7. **Review & Export** — fix any single scene: edit prompt + **New image**, **Re-speak**, or **New clip**.
8. **Approve & export** → files in `C:\ReelForge\projects\motivation_stories\output\`; copy buttons for the post text.

Rough times for a 45-second reel (Safe profile, RTX 3050 6 GB):

| Step | Time |
|---|---|
| Script | under 1 min |
| Voice | under 30 s |
| 9 FLUX images | 6–12 min |
| Assembly | 1–2 min |
| Each Wan clip (optional) | +4–10 min |

---

## Part 4 — If something goes wrong

| Problem | Fix |
|---|---|
| "FFmpeg was not found" | `winget install -e --id Gyan.FFmpeg`, **reopen** PowerShell, run `start.bat` again. |
| "Cannot reach Ollama" | Open the Ollama app, or run `ollama serve`. |
| "Cannot reach ComfyUI" | Start it with the Step 9d command; leave that window open. |
| "No node type UnetLoaderGGUF" | Redo Step 9b, restart ComfyUI. |
| Model file not available in ComfyUI | Check name and folder against Step 9c, restart ComfyUI. |
| Job **blocked** / out of memory | Close games and Chrome, **Models → Engines → Unload all models**, **Resume**. If it repeats, use FLUX `Q3_K_S` or add `--lowvram` to the ComfyUI command. |
| Anything else | `python scripts\doctor.py`, the error's "How to fix" list, and [TROUBLESHOOTING.md](TROUBLESHOOTING.md). |

Logs: `C:\ReelForge\data\logs\worker.log` and each story's `logs\pipeline.log`.
