#!/usr/bin/env bash
# Run the backend (port 8765, token "dev") and the Vite dev server. Pass --demo for sample data.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m werepair --server-only --port 8765 --token dev "$@" &
BACK=$!
trap 'kill $BACK 2>/dev/null' EXIT
cd frontend && VITE_WR_TOKEN=dev npm run dev
