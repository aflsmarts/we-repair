<#
.SYNOPSIS
  One-command development setup on Windows.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
#>
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Require($cmd, $name, $install) {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "$name is not installed (or not on PATH)." -ForegroundColor Red
    Write-Host "Install it with:  $install" -ForegroundColor Yellow
    Write-Host "Then close and reopen PowerShell and run this script again."
    exit 1
  }
}
Require python "Python 3.11+" "winget install Python.Python.3.12"
Require npm "Node.js" "winget install OpenJS.NodeJS.LTS"
if (-not (Test-Path .venv)) { py -3.11 -m venv .venv 2>$null; if (-not $?) { python -m venv .venv } }
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip | Out-Null
& $py -m pip install -e ".[dev,speedtest]"
& $py -m playwright install chromium
Push-Location frontend
npm install
if ($LASTEXITCODE) { Pop-Location; throw "npm install failed" }
npm run build
if ($LASTEXITCODE) { Pop-Location; throw "UI build failed" }
Pop-Location
Write-Host ""
Write-Host "Setup complete." -ForegroundColor Green
Write-Host "  Run the app:        .\.venv\Scripts\python -m werepair"
Write-Host "  Sample data:        .\.venv\Scripts\python -m werepair --demo"
Write-Host "  Live-reload UI dev: powershell -File scripts\dev.ps1"
Write-Host "  Tests:              .\.venv\Scripts\python -m pytest"
