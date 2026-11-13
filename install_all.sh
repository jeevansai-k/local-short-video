#!/usr/bin/env bash
# Install every library ReelForge can use (see scripts/install_all.py for options, e.g. --gpu, --comfyui DIR).
set -euo pipefail
cd "$(dirname "$0")"
for c in python3.12 python3.11 python3.13 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    exec "$c" scripts/install_all.py "$@"
  fi
done
echo "Python 3.11+ is required (e.g. sudo apt install python3.12 python3.12-venv)."; exit 1
