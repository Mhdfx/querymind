<#
.SYNOPSIS
  Start QueryMind for development: backend (FastAPI, port 8000) and frontend (Next.js, port 3000),
  each in its own PowerShell window.

.EXAMPLE
  .\scripts\dev.ps1                 # backend + frontend, opens the browser
  .\scripts\dev.ps1 -Mock           # frontend only, in-browser fake backend (no Python needed)
  .\scripts\dev.ps1 -BackendPort 8100 -FrontendPort 3100 -NoBrowser
  .\scripts\dev.ps1 -Test           # ruff + pytest + frontend lint + build, no servers

  If scripts are blocked: powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1
#>
[CmdletBinding()]
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 3000,
    [switch]$Mock,
    [switch]$NoBrowser,
    [switch]$Test
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'

function Assert-Command([string]$Name, [string]$Hint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "'$Name' not found. $Hint"
    }
}

function Test-PortFree([int]$Port) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    return -not $listener
}

# Escape a value for a single-quoted PowerShell literal (paths may contain spaces or quotes).
function Format-Literal([string]$Value) { "'" + $Value.Replace("'", "''") + "'" }

Assert-Command 'npm' 'Install Node.js 20+ from https://nodejs.org'
if (-not $Mock) { Assert-Command 'uv' 'Install uv: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"' }

# First run: install dependencies.
if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
    Write-Host '> npm install (first run)' -ForegroundColor Cyan
    Push-Location $Frontend; try { npm install; if ($LASTEXITCODE) { throw 'npm install failed' } } finally { Pop-Location }
}
if (-not $Mock -and -not (Test-Path (Join-Path $Backend '.venv'))) {
    Write-Host '> uv sync (first run)' -ForegroundColor Cyan
    Push-Location $Backend; try { uv sync; if ($LASTEXITCODE) { throw 'uv sync failed' } } finally { Pop-Location }
}

if ($Test) {
    $failed = $false
    Push-Location $Backend
    try {
        uv run ruff check app tests; if ($LASTEXITCODE) { $failed = $true }
        uv run pytest -q; if ($LASTEXITCODE) { $failed = $true }
    } finally { Pop-Location }
    Push-Location $Frontend
    try {
        npm run lint; if ($LASTEXITCODE) { $failed = $true }
        npm run build; if ($LASTEXITCODE) { $failed = $true }
    } finally { Pop-Location }
    if ($failed) { Write-Host 'Some checks FAILED' -ForegroundColor Red; exit 1 }
    Write-Host 'All checks passed' -ForegroundColor Green
    exit 0
}

foreach ($p in @($FrontendPort) + $(if ($Mock) { @() } else { @($BackendPort) })) {
    if (-not (Test-PortFree $p)) { throw "Port $p is already in use. Stop that process or pass another port." }
}

$shell = (Get-Process -Id $PID).Path   # same PowerShell (5.1 or 7) as the caller
$apiUrl = "http://localhost:$BackendPort"

if (-not $Mock) {
    # CORS must allow the frontend origin when it is not on 3000.
    $cors = "http://localhost:$FrontendPort,http://127.0.0.1:$FrontendPort"
    $backendCmd = @(
        "`$Host.UI.RawUI.WindowTitle = 'QueryMind backend :$BackendPort'"
        "Set-Location -LiteralPath $(Format-Literal $Backend)"
        "`$env:CORS_ORIGINS = '$cors'"
        "uv run uvicorn app.main:app --reload --port $BackendPort"
    ) -join '; '
    Start-Process -FilePath $shell -ArgumentList @('-NoExit', '-NoProfile', '-Command', $backendCmd) | Out-Null
    Write-Host "Backend  -> $apiUrl  (docs: $apiUrl/docs; first boot builds the demo DB)" -ForegroundColor Green
}

$mockFlag = if ($Mock) { '1' } else { '0' }
$frontendCmd = @(
    "`$Host.UI.RawUI.WindowTitle = 'QueryMind frontend :$FrontendPort'"
    "Set-Location -LiteralPath $(Format-Literal $Frontend)"
    "`$env:NEXT_PUBLIC_API_URL = '$apiUrl'"
    "`$env:NEXT_PUBLIC_MOCK = '$mockFlag'"
    # npm.cmd, not npm: the npm.ps1 shim swallows the "--" and the port would never reach Next.
    "npm.cmd run dev -- --port $FrontendPort"
) -join '; '
Start-Process -FilePath $shell -ArgumentList @('-NoExit', '-NoProfile', '-Command', $frontendCmd) | Out-Null
Write-Host "Frontend -> http://localhost:$FrontendPort$(if ($Mock) { '  (mock mode)' })" -ForegroundColor Green

if (-not $NoBrowser) {
    # Wait (max 90 s) for the frontend, then open the login page.
    $deadline = (Get-Date).AddSeconds(90)
    do {
        Start-Sleep -Seconds 2
        try { $ok = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://localhost:$FrontendPort/login").StatusCode -eq 200 } catch { $ok = $false }
    } until ($ok -or (Get-Date) -gt $deadline)
    Start-Process "http://localhost:$FrontendPort/login"
}

Write-Host 'Log in with a quick-login card (password: password). Close the two windows to stop.' -ForegroundColor Cyan
