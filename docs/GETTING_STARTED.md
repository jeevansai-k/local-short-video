# Getting started — step by step (Windows)

Four parts, each one works on its own:

- **Part 1:** install ReelForge and check your machine (about 10 minutes, no models yet).
- **Part 2:** download the AI models: script (LLM), voice, keyframe images, optional AI motion, optional captions.
- **Part 3:** make your own short video.
- **Part 4:** fix common problems.

ReelForge always runs real models — there is no simulated "demo" mode. Until a model is assigned to a stage, that stage
stops with a message that tells you what to set up.

Run every command in **PowerShell** (Start → type `PowerShell` → Enter).

> In this guide, `C:\ReelForge` is the ReelForge folder and `C:\AI\ComfyUI_windows_portable` is the ComfyUI
> folder. If you use other locations, change those paths in the commands.

---

## Part 1 — Install and check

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

### Step 6. Check your machine
```powershell
.venv\Scripts\python scripts\doctor.py
```
Then open **Settings** in the browser:
- **System check** lists Python, FFmpeg, GPU, memory, disk and the engines.
- **Video & audio encoding** shows which hardware encoders FFmpeg can really use (a short test encode is run for each):
  `h264_nvenc` / `hevc_nvenc` on NVIDIA, VAAPI on Intel/AMD Linux, VideoToolbox on macOS. If your GPU has enough free VRAM
  the final video is encoded on the GPU; if an AI model is still using the VRAM, ReelForge encodes on the CPU instead and
  tells you why (for example `CPU Fallback [VRAM Occupied by qwen3:4b]`).

---

## Part 2 — Download the AI models

Minimum for your first reel: **Step 7 (script)**, **Step 8 (voice)** and **Step 9 (images)**. Steps 10 and 11 are optional.
After downloading, bind each model to its stage in **Step 12**.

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
4. Keep Ollama running. `qwen3:4b` appears in **Models → Workflow models → Script writer** (ReelForge reads the live Ollama list).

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
In ReelForge: **Models → Detected models → Rescan all** (the `C:\ReelForge\models` folder is always scanned). `kokoro-v1.0` then appears in **Workflow models → Voice**.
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
3. The FLUX GGUF file appears in **Workflow models → Keyframes**; its VAE and text encoders are picked automatically.
   **Stage parameters → 3 · Keyframe images** lists anything still missing in red.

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
Then **Rescan all** and pick it in **Workflow models → AI motion**.
In a story's brief set Motion to **"AI motion for selected scenes"** and turn on **AI motion** for 1–2 scenes only.

### Step 11 (optional). Word-accurate captions: faster-whisper
```powershell
$W = "C:\ReelForge\models\whisper\faster-whisper-base"; mkdir $W -Force
```
```powershell
foreach ($f in "config.json","model.bin","tokenizer.json","vocabulary.txt") { curl.exe -L -o "$W\$f" "https://huggingface.co/Systran/faster-whisper-base/resolve/main/$f" }
```
Then **Models → Rescan all**; `faster-whisper-base` appears in **Workflow models → Caption alignment**.

> **Or download inside the app:** **Downloads** → turn on *Allow model downloads* (and *Allow third-party sources*
> for the community GGUF files) → **Download…** → check source, license, size and checksum → choose **any folder**
> (type a path or **Browse…**; missing folders are created, write access and free space are checked) → approve.
> Finished files are registered and indexed automatically, so they show up in the model lists immediately.

### Step 12. Bind one model to each stage
Open **Models → Workflow models**. There is one drop-down per stage — **Script writer**, **Voice**, **Keyframes**,
**AI motion** and **Caption alignment** — listing only models that fit that stage (with format, quantisation, size, VRAM estimate and
a "fits in 6 GB" badge). Models that cannot work for a stage are shown greyed out with the reason.
1. Pick a model for each stage you want. AI motion and Caption alignment may be set to **None** (Ken Burns / script timing).
2. Click **Save workflow**. "What the next run will use" shows the resolved bindings, or what is still missing.
3. Optional: **Save current** under *Saved workflow presets* (for example "Draft 6 GB") and **Load** it later.
   Use *Only project* to give one project its own models; precedence is run > project > all projects.

Models run one at a time: before each heavy stage ReelForge unloads the previous engine and checks free VRAM.
Parameters such as steps, CFG, context size or beam size are in **Models → Stage parameters**.
Keep the **Safe** profile at first. Before each heavy run a dialog shows which model loads, whether it fits in memory and
how long it may take — tick the box and click **Start safely**.

---

## Part 3 — Make your own short video

Running: ReelForge (`.\start.bat`), Ollama (tray icon), ComfyUI (Step 9d window).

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
