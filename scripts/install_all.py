"""Install everything ReelForge can use, in one go.

    python scripts/install_all.py                 # Python libs (core + optional + dev) + UI packages + checks
    python scripts/install_all.py --gpu           # also run Kokoro on the NVIDIA GPU (onnxruntime-gpu)
    python scripts/install_all.py --comfyui C:\\AI\\ComfyUI   # also set up ComfyUI + ComfyUI-GGUF + CUDA PyTorch

What it does
  1. Checks Python (3.11-3.13).
  2. Creates .venv in the ReelForge folder (unless you are already in a virtual environment).
  3. Installs requirements-all.txt: FastAPI, Uvicorn, Pydantic, httpx, websockets, psutil, nvidia-ml-py,
     filelock, numpy, Pillow, kokoro-onnx, piper-tts, faster-whisper, pytest, ruff.
  4. Optional --gpu: swaps onnxruntime for onnxruntime-gpu.
  5. Installs the web UI's npm packages if Node.js is present (only needed to change the UI).
  6. Checks FFmpeg/ffprobe, Ollama, ComfyUI, NVIDIA driver and tells you how to install what is missing
     (--install-system runs winget/apt for FFmpeg and Ollama when possible).
  7. Optional --comfyui DIR: clones ComfyUI, ComfyUI-Manager and ComfyUI-GGUF and installs them with
     CUDA PyTorch in their own virtual environment.
  8. Imports every library to prove the install works.

It never downloads AI models. Only the standard library is used, so it runs on a fresh Python.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IS_WIN = platform.system() == "Windows"
DEFAULT_TORCH_INDEX = "https://download.pytorch.org/whl/cu128"

PY_MODULES = {  # import name -> pip name (for the final check)
    "fastapi": "fastapi", "uvicorn": "uvicorn", "pydantic": "pydantic", "pydantic_settings": "pydantic-settings",
    "dotenv": "python-dotenv", "multipart": "python-multipart", "httpx": "httpx", "websockets": "websockets",
    "psutil": "psutil", "pynvml": "nvidia-ml-py", "filelock": "filelock", "numpy": "numpy", "PIL": "pillow",
    "kokoro_onnx": "kokoro-onnx", "onnxruntime": "onnxruntime", "piper": "piper-tts",
    "faster_whisper": "faster-whisper", "pytest": "pytest", "ruff": "ruff",
}

results: list[tuple[str, str, str]] = []  # (status, item, detail)


def say(msg: str) -> None:
    print(f"\n==> {msg}", flush=True)


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> int:
    print("   $", " ".join(str(c) for c in cmd), flush=True)
    rc = subprocess.call([str(c) for c in cmd], cwd=str(cwd) if cwd else None)
    if check and rc != 0:
        raise SystemExit(f"Command failed (exit {rc}): {' '.join(str(c) for c in cmd)}")
    return rc


def record(status: str, item: str, detail: str = "") -> None:
    results.append((status, item, detail))


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if IS_WIN else "bin/python")


def ensure_python() -> None:
    v = sys.version_info
    if v < (3, 11):
        raise SystemExit(f"Python {v.major}.{v.minor} is too old. Install Python 3.12 (python.org) and run again.")
    if v >= (3, 14):
        print("   ! Python 3.14+ : kokoro-onnx/onnxruntime may not have wheels yet. Python 3.12 is recommended.")
    record("ok", "Python", platform.python_version())


def ensure_venv(no_venv: bool) -> Path:
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    if no_venv or in_venv:
        record("ok", "Environment", sys.prefix)
        return Path(sys.executable)
    venv = ROOT / ".venv"
    if not venv_python(venv).exists():
        say("Creating virtual environment .venv")
        run([sys.executable, "-m", "venv", venv])
    record("ok", "Environment", str(venv))
    return venv_python(venv)


def install_python_libs(py: Path, gpu: bool) -> None:
    say("Installing Python libraries (core + optional engines + dev tools)")
    run([py, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"])
    run([py, "-m", "pip", "install", "-r", ROOT / "requirements-all.txt"])
    if gpu:
        say("Switching ONNX Runtime to the GPU build (Kokoro on CUDA)")
        run([py, "-m", "pip", "uninstall", "-y", "onnxruntime"], check=False)
        run([py, "-m", "pip", "install", "onnxruntime-gpu"])
        PY_MODULES.pop("onnxruntime", None)
        PY_MODULES["onnxruntime"] = "onnxruntime-gpu"
    # stamp so start.bat / start.sh do not reinstall core requirements again
    stamp = ROOT / ".venv" / "rf_requirements.txt"
    if stamp.parent.is_dir():
        shutil.copyfile(ROOT / "requirements.txt", stamp)


def install_frontend(skip: bool) -> None:
    npm = shutil.which("npm")
    if skip:
        record("skip", "Web UI packages", "skipped (--skip-frontend)")
        return
    if not npm:
        record("info", "Web UI packages", "Node.js not found - not needed to run (UI is prebuilt). "
               "Install Node.js 20+ only if you want to change the UI.")
        return
    say("Installing web UI packages (npm)")
    rc = run([npm, "ci"], cwd=ROOT / "frontend", check=False)
    if rc != 0:
        rc = run([npm, "install"], cwd=ROOT / "frontend", check=False)
    record("ok" if rc == 0 else "warn", "Web UI packages", "frontend/node_modules" if rc == 0 else "npm failed")


def try_install(cmd: list[str], what: str) -> bool:
    if not shutil.which(cmd[0]):
        return False
    say(f"Installing {what}")
    return run(cmd, check=False) == 0


def check_system(install: bool) -> None:
    say("Checking system tools")
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not (ff and fp) and install:
        if IS_WIN:
            try_install(["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-source-agreements",
                         "--accept-package-agreements"], "FFmpeg")
        elif shutil.which("apt-get"):
            try_install(["sudo", "apt-get", "install", "-y", "ffmpeg"], "FFmpeg")
        elif shutil.which("brew"):
            try_install(["brew", "install", "ffmpeg"], "FFmpeg")
        ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ff and fp:
        out = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        libass = " subtitles " in out
        record("ok" if libass else "warn", "FFmpeg", ff + ("" if libass else " (no libass: captions cannot be burned in)"))
    else:
        hint = "winget install Gyan.FFmpeg (then reopen the terminal)" if IS_WIN else "sudo apt install ffmpeg"
        record("missing", "FFmpeg", f"REQUIRED. Install: {hint}")

    if shutil.which("nvidia-smi"):
        q = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                           capture_output=True, text=True).stdout.strip()
        record("ok", "NVIDIA driver", q or "found")
    else:
        record("info", "NVIDIA driver", "nvidia-smi not found (AI models need the NVIDIA driver; video encoding will use the CPU)")

    if not shutil.which("ollama") and install and IS_WIN:
        try_install(["winget", "install", "-e", "--id", "Ollama.Ollama", "--accept-source-agreements",
                     "--accept-package-agreements"], "Ollama")
    if shutil.which("ollama"):
        record("ok", "Ollama", shutil.which("ollama") or "")
    else:
        hint = "winget install Ollama.Ollama" if IS_WIN else "curl -fsSL https://ollama.com/install.sh | sh"
        record("info", "Ollama", f"optional (real script writing). Install: {hint}")


def setup_comfyui(target: Path, torch_index: str) -> None:
    git = shutil.which("git")
    if not git:
        record("missing", "ComfyUI", "git is required for --comfyui (winget install Git.Git / sudo apt install git)")
        return
    target = target.expanduser().resolve()
    say(f"Setting up ComfyUI in {target}")
    if not (target / "main.py").exists():
        run([git, "clone", "--depth", "1", "https://github.com/comfyanonymous/ComfyUI.git", target])
    nodes = target / "custom_nodes"
    for name, url in (("ComfyUI-Manager", "https://github.com/ltdrdata/ComfyUI-Manager.git"),
                      ("ComfyUI-GGUF", "https://github.com/city96/ComfyUI-GGUF.git")):
        if not (nodes / name).exists():
            run([git, "clone", "--depth", "1", url, nodes / name])
    venv = target / "venv"
    if not venv_python(venv).exists():
        run([sys.executable, "-m", "venv", venv])
    cpy = venv_python(venv)
    run([cpy, "-m", "pip", "install", "--upgrade", "pip"])
    run([cpy, "-m", "pip", "install", "torch", "torchvision", "torchaudio", "--index-url", torch_index])
    run([cpy, "-m", "pip", "install", "-r", target / "requirements.txt"])
    for name in ("ComfyUI-Manager", "ComfyUI-GGUF"):
        req = nodes / name / "requirements.txt"
        if req.exists():
            run([cpy, "-m", "pip", "install", "-r", req])
    launch = f'"{cpy}" main.py --listen 127.0.0.1 --port 8188 --reserve-vram 0.8 --disable-smart-memory --preview-method none'
    record("ok", "ComfyUI", f"{target}\n        start: cd \"{target}\" && {launch}\n"
           "        or paste that command into ReelForge -> Settings -> Managed ComfyUI (working dir = ComfyUI folder)")


def verify_imports(py: Path) -> None:
    say("Verifying that every library imports")
    code = ("import importlib, json, sys\nmods = json.loads(sys.argv[1])\nbad = []\n"
            "for m in mods:\n    try:\n        importlib.import_module(m)\n    except Exception as e:\n"
            "        bad.append(f'{m}: {type(e).__name__}: {e}')\nprint('\\n'.join(bad))\nsys.exit(1 if bad else 0)")
    import json

    proc = subprocess.run([str(py), "-c", code, json.dumps(list(PY_MODULES))], capture_output=True, text=True)
    if proc.returncode == 0:
        record("ok", "Python libraries", f"{len(PY_MODULES)} libraries import correctly")
    else:
        record("warn", "Python libraries", "some imports failed:\n        " + proc.stdout.strip().replace("\n", "\n        "))


def main() -> int:
    ap = argparse.ArgumentParser(description="Install every library ReelForge can use.")
    ap.add_argument("--gpu", action="store_true", help="use onnxruntime-gpu so Kokoro can run on the NVIDIA GPU")
    ap.add_argument("--no-venv", action="store_true", help="install into the current Python instead of .venv")
    ap.add_argument("--skip-frontend", action="store_true", help="do not install the UI's npm packages")
    ap.add_argument("--install-system", action="store_true",
                    help="try to install FFmpeg (winget/apt/brew) and Ollama (winget) if missing")
    ap.add_argument("--comfyui", metavar="DIR", help="clone and install ComfyUI + ComfyUI-Manager + ComfyUI-GGUF here")
    ap.add_argument("--torch-index", default=DEFAULT_TORCH_INDEX,
                    help=f"PyTorch wheel index for ComfyUI (default {DEFAULT_TORCH_INDEX}, CUDA 12.8)")
    args = ap.parse_args()

    os.chdir(ROOT)
    ensure_python()
    py = ensure_venv(args.no_venv)
    install_python_libs(py, args.gpu)
    install_frontend(args.skip_frontend)
    check_system(args.install_system)
    if args.comfyui:
        setup_comfyui(Path(args.comfyui), args.torch_index)
    if not (ROOT / ".env").exists() and (ROOT / ".env.example").exists():
        shutil.copyfile(ROOT / ".env.example", ROOT / ".env")
        record("ok", ".env", "created from .env.example")
    verify_imports(py)

    print("\n" + "=" * 72 + "\n ReelForge install summary\n" + "=" * 72)
    icons = {"ok": "[ OK ]", "warn": "[WARN]", "missing": "[MISS]", "info": "[INFO]", "skip": "[SKIP]"}
    for status, item, detail in results:
        print(f" {icons[status]} {item:<18} {detail}")
    start = r".\start.bat" if IS_WIN else "./start.sh"
    print(f"\n Next: run {start}  ->  http://127.0.0.1:8000  (then open Models and assign a model to each stage)")
    print(" Models are never downloaded by this script - see docs/MODELS.md.")
    return 1 if any(s == "missing" for s, *_ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
