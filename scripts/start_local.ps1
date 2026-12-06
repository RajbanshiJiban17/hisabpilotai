<#
.SYNOPSIS
Starts the HisabPilot AI local demo stack (FastAPI :8000 + Next.js Dashboard :3000)
against local MySQL 8 without Docker. Safe to re-run if ports are already active.
#>

param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Test-PortListening([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return $null -ne $conn
}

$VenvUvicorn = Join-Path $RepoRoot ".venv\Scripts\uvicorn.exe"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvUvicorn)) {
    throw "Virtualenv not found at $VenvUvicorn. Run python -m venv .venv and pip install -e '.[dev]' first."
}

if (Test-PortListening 8000) {
    Write-Host "[OK] FastAPI backend already listening on http://127.0.0.1:8000" -ForegroundColor Green
} else {
    Write-Host "[START] Launching FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
    Start-Process -FilePath $VenvUvicorn `
        -ArgumentList "apps.api.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $RepoRoot
}

if (Test-PortListening 3000) {
    Write-Host "[OK] Next.js dashboard already listening on http://localhost:3000" -ForegroundColor Green
} else {
    Write-Host "[START] Launching Next.js dashboard on http://localhost:3000 ..." -ForegroundColor Cyan
    $DashDir = Join-Path $RepoRoot "apps\dashboard"
    Start-Process -FilePath "npm.cmd" `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $DashDir
}

Write-Host "[WAIT] Checking local endpoints..." -ForegroundColor Yellow
& $VenvPython -c "import time, httpx; c = httpx.Client(trust_env=False, timeout=15.0);
for _ in range(30):
    try:
        r1 = c.get('http://127.0.0.1:8000/health')
        r2 = c.get('http://127.0.0.1:3000/login')
        if r1.status_code == 200 and r2.status_code == 200:
            print('[READY] Backend & Dashboard are UP at http://localhost:3000')
            break
    except Exception:
        pass
    time.sleep(1)"

if (-not $NoBrowser) {
    Start-Process "http://localhost:3000"
}
