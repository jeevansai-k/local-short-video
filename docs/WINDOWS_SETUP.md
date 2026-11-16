# Windows setup (Dell G15 / RTX 3050 6 GB)

## 1. Install the basics

1. **Python 3.12** from <https://www.python.org/downloads/windows/> — tick **"Add python.exe to PATH"**.
   (3.11 and 3.13 also work; 3.12 has the widest support for the optional AI packages.)
2. **FFmpeg** (a "full" build with libx264 and libass):
   ```bat
   winget install Gyan.FFmpeg
   ```
   Close and reopen the terminal afterwards. Check with `ffmpeg -version`.
   Without winget: download the *full* build from gyan.dev, unzip to `C:\ffmpeg`, add `C:\ffmpeg\bin` to
   PATH, or set `RF_FFMPEG_PATH=C:\ffmpeg\bin\ffmpeg.exe` in `.env`.
3. **NVIDIA driver**: install the latest Game Ready or Studio driver (needed only for real models).
4. Get ReelForge: `git clone` the repository or download the ZIP and extract it to a short path such as
   `C:\ReelForge` (short paths avoid Windows' 260-character limit).

## 2. Start ReelForge

Double-click **`start.bat`** (or run it in *Terminal*). On first start it:

1. finds Python 3.11+ (`py` launcher or `python`),
2. creates `.venv` and installs `requirements.txt` (again only when that file changes),
3. copies `.env.example` to `.env`,
4. warns if FFmpeg is missing,
5. starts the server and opens <http://127.0.0.1:8000>.

PowerShell alternative:
```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

Stop with **Ctrl+C** in the terminal window (the background worker stops with it).

Check the environment any time:
```bat
.venv\Scripts\python scripts\doctor.py
```

## 3. First run

ReelForge runs real models only. After the first start, open **Settings** to see the system check and which hardware
video encoders FFmpeg can use (NVENC on NVIDIA). Then add models ([MODELS.md](MODELS.md)) and bind one per stage in
**Models → Workflow models** ([WORKFLOW_AND_ENCODING.md](WORKFLOW_AND_ENCODING.md)).

## 4. Optional packages for real local models

**All-in-one:** `install_all.bat` installs every Python library (core + Kokoro + Piper + faster-whisper + test
tools), the UI's npm packages if Node.js is present, and checks FFmpeg, Ollama and the NVIDIA driver.
Options: `--gpu` (onnxruntime-gpu), `--install-system` (winget FFmpeg/Ollama), `--comfyui C:\AI\ComfyUI`
(clone ComfyUI + ComfyUI-Manager + ComfyUI-GGUF and install CUDA PyTorch in its own venv;
`--torch-index` changes the CUDA build). It never downloads models.

Or only the optional engines:

```bat
install_optional.bat
```

installs `kokoro-onnx` (voice), `piper-tts` (voice) and `faster-whisper` (caption timing) into `.venv`.
Then follow [MODELS.md](MODELS.md):

* **Ollama** (script): install from ollama.com, set the recommended environment variables
  (`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_MAX_LOADED_MODELS=1`), then
  `ollama pull qwen3:4b`.
* **ComfyUI** (images, optional video): use the Windows portable release, add ComfyUI-Manager and the
  ComfyUI-GGUF node pack, place the models, and start it with
  `python_embeded\python.exe -s ComfyUI\main.py --windows-standalone-build --listen 127.0.0.1 --reserve-vram 0.8 --disable-smart-memory`
  — or let ReelForge start/stop it (**Settings → Managed ComfyUI**, working directory = the portable folder).

## 5. Folders and configuration

* Projects live in `projects\` by default. To keep them on another drive, set in `.env`:
  `RF_PROJECTS_DIR=D:\Reels\projects`.
* `RF_MODELS_DIR` is where approved downloads go (default `models\`).
* `RF_PORT=8000` — change if the port is busy.
* `RF_OFFLINE=true` — guarantees no internet access at all.
* The database and logs are in `data\` (`data\logs\app.log`, `data\logs\worker.log`). Each story also has
  `logs\pipeline.log` and `logs\ffmpeg_assembly.log`.

## 6. GPU tips for a 6 GB laptop

* Plug in the charger; choose *Best performance* in Windows power mode and in Alienware/Dell Command Center.
* Close games, OBS, and browsers with hardware acceleration while generating.
* NVIDIA Control Panel → *Manage 3D settings* → *Program settings*: set the Python of ComfyUI/Ollama to the
  *High-performance NVIDIA processor*.
* *CUDA – Sysmem Fallback Policy*: default = slower but fewer crashes; *Prefer No Sysmem Fallback* = fast,
  clear out-of-memory errors (ReelForge then retries at a lower resolution).
* Keep at least 20 GB free on the drive with the ComfyUI models and the projects folder.

## 7. Updating

```bat
git pull
```
Run `start.bat` again — it reinstalls dependencies only if `requirements.txt` changed. The prebuilt UI in
`frontend\dist` updates with the repository; Node.js is only needed if you change the UI yourself.
