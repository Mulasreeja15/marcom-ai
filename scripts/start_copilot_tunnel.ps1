# Expose MarCom AI to Microsoft Copilot Studio through a Microsoft Dev Tunnel, with every write path locked.
#
# What this does:
#   1. Requires MCP_API_KEY in .env (Copilot Studio sends it as the x-api-key header).
#   2. Generates per-session secrets for MARCOM_API_KEY (all POST/PUT/DELETE under /api) and WRIKE_TOKEN
#      (in-process mock Wrike API), so nothing can be changed through the public URL without a key.
#   3. Starts the app on 127.0.0.1:$Port and hosts an anonymous-access dev tunnel to it.
#      "Anonymous" refers only to the tunnel's own login (Copilot Studio cannot sign in to it); the app's
#      keys still apply. Read-only pages (fictional demo data) remain visible to anyone with the URL.
#
# Prerequisite (once):  devtunnel user login        (Microsoft or GitHub account, opens a browser)
# Usage:                .\scripts\start_copilot_tunnel.ps1 [-Port 8000]
# Stop:                 Ctrl+C (stops the tunnel), then the script stops the app.
param([int]$Port = 8000)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$dt = (Get-Command devtunnel -ErrorAction SilentlyContinue).Source
if (-not $dt) {
    $dt = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages\Microsoft.devtunnel_Microsoft.Winget.Source_8wekyb3d8bbwe\devtunnel.exe"
}
if (-not (Test-Path $dt)) { throw "devtunnel not found. Install it: winget install Microsoft.devtunnel" }
if ((& $dt user show) -match "Not logged in") { throw "Sign in first: & '$dt' user login" }

$envFile = Get-Content .env -ErrorAction SilentlyContinue
$mcpKey = ($envFile | Where-Object { $_ -match '^MCP_API_KEY=\s*([^\s#]+)' } | ForEach-Object { $Matches[1] }) | Select-Object -First 1
if (-not $mcpKey) { throw "Set MCP_API_KEY in .env first (any long random string)." }

function New-Secret {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)   # cryptographic RNG
    [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
}
$env:MARCOM_API_KEY = New-Secret
$env:WRIKE_TOKEN = New-Secret
$env:MARCOM_RATE_LIMIT_PER_MIN = "30"

$app = Start-Process -FilePath ".\.venv\Scripts\python.exe" -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","$Port" -PassThru -WindowStyle Hidden
try {
    for ($i = 0; $i -lt 60; $i++) {
        try { Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2 | Out-Null; break } catch { Start-Sleep -Milliseconds 500 }
    }
    Write-Host ""
    Write-Host "App running on http://127.0.0.1:$Port (writes need X-API-Key for this session):" -ForegroundColor Green
    Write-Host "  MARCOM_API_KEY (UI prompts for it on the first write) = $($env:MARCOM_API_KEY)"
    Write-Host "Copilot Studio settings:" -ForegroundColor Green
    Write-Host "  Server URL : https://<tunnel URL printed below>/mcp"
    Write-Host "  Auth       : API key, sent as header 'x-api-key' = MCP_API_KEY from .env"
    Write-Host "Verify from another terminal:  `$env:MCP_API_KEY='<key>'; .\.venv\Scripts\python scripts\check_mcp.py https://<tunnel>/mcp"
    Write-Host ""
    & $dt host -p $Port --allow-anonymous
}
finally {
    if ($app -and -not $app.HasExited) { Stop-Process -Id $app.Id -Force }
    Write-Host "Tunnel closed and app stopped."
}
