#!/usr/bin/env bash
# ReelForge launcher for Linux/macOS.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONUTF8=1

PY=""
for c in python3.12 python3.11 python3.13 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then echo "Python 3.11+ is required (e.g. sudo apt install python3.12 python3.12-venv)."; exit 1; fi

if [ ! -x .venv/bin/python ]; then
  echo "Creating the virtual environment in .venv ..."
  "$PY" -m venv .venv
fi
if ! cmp -s requirements.txt .venv/rf_requirements.txt; then
  echo "Installing dependencies ..."
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
  cp requirements.txt .venv/rf_requirements.txt
fi
[ -f .env ] || cp .env.example .env
command -v ffmpeg >/dev/null 2>&1 || echo "WARNING: FFmpeg not found. Install it: sudo apt install ffmpeg"
exec .venv/bin/python -m reelforge "$@"
