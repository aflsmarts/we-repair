#!/usr/bin/env bash
# Build We Repair on Linux/macOS (development builds; the Windows .exe is built by build.ps1 or CI).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements-dev.txt
(cd frontend && npm ci && npm run build)
[ "${SKIP_TESTS:-0}" = "1" ] || python -m pytest -q --ignore=tests/e2e
pyinstaller packaging/werepair.spec --noconfirm --clean
echo "Done: dist/WeRepair"
