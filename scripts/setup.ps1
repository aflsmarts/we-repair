<#
.SYNOPSIS
  One-command development setup on Windows.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
#>
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path .venv)) { py -3.11 -m venv .venv 2>$null; if (-not $?) { python -m venv .venv } }
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip | Out-Null
& $py -m pip install -e ".[dev,speedtest]"
& $py -m playwright install chromium
Push-Location frontend; npm install; npm run build; Pop-Location
Write-Host ""
Write-Host "Setup complete." -ForegroundColor Green
Write-Host "  Run the app:        .\.venv\Scripts\python -m werepair"
Write-Host "  Sample data:        .\.venv\Scripts\python -m werepair --demo"
Write-Host "  Live-reload UI dev: powershell -File scripts\dev.ps1"
Write-Host "  Tests:              .\.venv\Scripts\python -m pytest"
