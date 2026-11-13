#!/usr/bin/env bash
# Rebuild the web UI (only needed if you change frontend/src). Requires Node.js 20+.
set -euo pipefail
cd "$(dirname "$0")/../frontend"
npm ci || npm install
npm run build
echo "UI built into frontend/dist"
