# One-command local start: creates the venv if needed, installs deps, runs tests (optional) and the server.
param([switch]$Test, [int]$Port = 8000)
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python -m pip install -q -r requirements.txt
if ($Test) { .\.venv\Scripts\python -m pytest -q; if (-not $?) { exit 1 } }
Write-Host "MarCom AI -> http://127.0.0.1:$Port" -ForegroundColor Green
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
