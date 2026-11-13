# ReelForge launcher for PowerShell.  Run:  powershell -ExecutionPolicy Bypass -File .\start.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"

function Find-Python {
  foreach ($v in @("3.12", "3.11", "3.13")) {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { return @("py", "-$v") } } catch {}
  }
  try { & python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>$null; if ($LASTEXITCODE -eq 0) { return @("python") } } catch {}
  return $null
}

$py = Find-Python
if (-not $py) {
  Write-Host "Python 3.11+ not found. Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH')." -ForegroundColor Red
  exit 1
}
if (-not (Test-Path ".venv\Scripts\python.exe")) {
  Write-Host "Creating the virtual environment in .venv ..."
  if ($py.Length -gt 1) { & $py[0] $py[1] -m venv .venv } else { & $py[0] -m venv .venv }
}
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$stamp = ".venv\rf_requirements.txt"
if (-not (Test-Path $stamp) -or ((Get-FileHash requirements.txt).Hash -ne (Get-FileHash $stamp).Hash)) {
  Write-Host "Installing dependencies ..."
  & $venvPy -m pip install --upgrade pip
  & $venvPy -m pip install -r requirements.txt
  Copy-Item requirements.txt $stamp -Force
}
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  Write-Host "WARNING: FFmpeg not found. Install it with: winget install Gyan.FFmpeg (then reopen the terminal)." -ForegroundColor Yellow
}
& $venvPy -m reelforge @args
