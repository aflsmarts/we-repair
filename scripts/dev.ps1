<#
.SYNOPSIS
  Run the backend (port 8765, token "dev") and the Vite dev server with live reload.
  Open http://localhost:5173. Add -Demo to use the sample Windows scan.
#>
param([switch]$Demo)
Set-Location (Split-Path -Parent $PSScriptRoot)
$pyArgs = @("-m", "werepair", "--server-only", "--port", "8765", "--token", "dev")
if ($Demo) { $pyArgs += "--demo" }
$backend = Start-Process -FilePath ".\.venv\Scripts\python.exe" -ArgumentList $pyArgs -PassThru -NoNewWindow
try {
  Push-Location frontend
  $env:VITE_WR_TOKEN = "dev"
  npm run dev
} finally {
  Pop-Location
  Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue
}
