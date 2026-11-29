#!/usr/bin/env bash
# One-command development setup on Linux/macOS.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -e ".[dev,speedtest]"
python -m playwright install chromium
(cd frontend && npm install && npm run build)
cat <<'MSG'

Setup complete.
  Run the app:        .venv/bin/python -m werepair            (add --demo for sample Windows data)
  Live-reload UI dev: scripts/dev.sh
  Tests:              .venv/bin/python -m pytest
MSG
