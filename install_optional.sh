#!/usr/bin/env bash
# Optional local engines inside the ReelForge venv: Kokoro (ONNX), Piper, faster-whisper.
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Run ./start.sh once first."; exit 1; }
.venv/bin/python -m pip install -r requirements-optional.txt
