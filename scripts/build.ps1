<#
.SYNOPSIS
  Build We Repair into dist\WeRepair.exe (and optionally an installer).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\build.ps1
  powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -SkipTests -Installer
#>
param([switch]$SkipTests, [switch]$Installer)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path .venv)) { py -3.11 -m venv .venv 2>$null; if (-not $?) { python -m venv .venv } }
$py = ".\.venv\Scripts\python.exe"

Write-Host "==> Installing Python dependencies" -ForegroundColor Cyan
& $py -m pip install --upgrade pip | Out-Null
& $py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE) { throw "pip install failed" }

Write-Host "==> Building the UI" -ForegroundColor Cyan
Push-Location frontend
npm ci
if ($LASTEXITCODE) { throw "npm ci failed" }
npm run build
if ($LASTEXITCODE) { throw "UI build failed" }
Pop-Location

if (-not $SkipTests) {
  Write-Host "==> Running tests" -ForegroundColor Cyan
  & $py -m pytest -q --ignore=tests/e2e
  if ($LASTEXITCODE) { throw "tests failed" }
}

Write-Host "==> Packaging with PyInstaller" -ForegroundColor Cyan
& $py -m PyInstaller packaging\werepair.spec --noconfirm --clean
if ($LASTEXITCODE) { throw "PyInstaller failed" }

if ($Installer) {
  $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
  if (-not (Test-Path $iscc)) { throw "Inno Setup 6 not found. Install it with: winget install JRSoftware.InnoSetup" }
  & $iscc packaging\installer.iss
}

Write-Host "Done: dist\WeRepair.exe" -ForegroundColor Green
