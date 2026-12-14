# Windows Service / Scheduled Task Installer for HisabPilot AI Local BUSY Sync Agent
# Run from an Administrator PowerShell prompt on the BUSY Desktop / Windows office server.
# Examples:
#   .\apps\sync-agent\install_windows_nssm.ps1 -RepoRoot "C:\hisabpilot-ai" -ApiUrl "https://localhost/api/v1" -KeyId "AGY-..." -HmacSecret "..."
#   .\apps\sync-agent\install_windows_nssm.ps1 -Verify
#   .\apps\sync-agent\install_windows_nssm.ps1 -Uninstall

param(
    [string]$ServiceName = "HisabPilotSyncAgent",
    [string]$RepoRoot = "C:\hisabpilot-ai",
    [string]$PythonExe = "",
    [string]$NssmExe = "nssm.exe",
    [string]$ApiUrl = "",
    [string]$CompanyId = "1",
    [string]$KeyId = "",
    [string]$HmacSecret = "",
    [string]$WatchDir = "",
    [string]$ArchiveDir = "",
    [switch]$Uninstall,
    [switch]$Verify
)

$ErrorActionPreference = "Stop"

if (-not $PythonExe) { $PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe" }
if (-not $WatchDir) { $WatchDir = Join-Path $RepoRoot "exports\incoming" }
if (-not $ArchiveDir) { $ArchiveDir = Join-Path $RepoRoot "exports\archive" }
$LogsDir = Join-Path $RepoRoot "logs"
$EnvAgentFile = Join-Path $RepoRoot ".env.sync-agent"
$WrapperCmd = Join-Path $RepoRoot "apps\sync-agent\run_agent_windows.cmd"
$TaskName = "${ServiceName}Task"

if ($Verify) {
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($svc) {
        Write-Host "Windows Service '$ServiceName' Status: $($svc.Status)" -ForegroundColor Green
    } else {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            Write-Host "Scheduled Task '$TaskName' State: $($task.State)" -ForegroundColor Green
        } else {
            Write-Host "Neither NSSM service '$ServiceName' nor Scheduled Task '$TaskName' is installed." -ForegroundColor Yellow
            exit 1
        }
    }
    exit 0
}

if ($Uninstall) {
    $nssm = Get-Command $NssmExe -ErrorAction SilentlyContinue
    if ($nssm) {
        & $nssm.Source stop $ServiceName 2>$null
        & $nssm.Source remove $ServiceName confirm 2>$null
    }
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    Write-Host "Uninstalled $ServiceName / $TaskName." -ForegroundColor Green
    exit 0
}

if (-not (Test-Path $PythonExe)) {
    throw "Python interpreter not found at $PythonExe. Create .venv and install dependencies first."
}

New-Item -ItemType Directory -Force -Path $WatchDir, $ArchiveDir, $LogsDir | Out-Null

if ($ApiUrl -and $KeyId -and $HmacSecret) {
    @"
SYNC_AGENT_API_URL=$ApiUrl
SYNC_AGENT_COMPANY_ID=$CompanyId
SYNC_AGENT_KEY_ID=$KeyId
SYNC_AGENT_HMAC_SECRET=$HmacSecret
SYNC_AGENT_WATCH_DIR=$WatchDir
SYNC_AGENT_ARCHIVE_DIR=$ArchiveDir
SYNC_AGENT_STATE_FILE=$(Join-Path $RepoRoot "exports\.sync_agent_state.json")
SYNC_AGENT_SCHEDULE_TIME=02:00
APP_TIMEZONE=Asia/Kathmandu
SYNC_AGENT_POLL_SECONDS=30
LOG_LEVEL=INFO
"@ | Set-Content -Path $EnvAgentFile -Encoding utf8

    # Restrict secret file ACL to Administrators and SYSTEM
    icacls $EnvAgentFile /inheritance:r /grant "Administrators:(F)" "SYSTEM:(F)" | Out-Null
}

# Create lightweight runner loading .env.sync-agent when present
@"
@echo off
setlocal
cd /d "$RepoRoot"
if exist "$EnvAgentFile" (
  for /f "usebackq tokens=1,* delims==" %%A in ("$EnvAgentFile") do (
    if not "%%A"=="" if not "%%A:~0,1%"=="#" set "%%A=%%B"
  )
)
"$PythonExe" "$RepoRoot\apps\sync-agent\agent.py"
"@ | Set-Content -Path $WrapperCmd -Encoding ascii

$nssmCmd = Get-Command $NssmExe -ErrorAction SilentlyContinue
if ($nssmCmd) {
    $existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($existing) {
        & $nssmCmd.Source stop $ServiceName 2>$null
        & $nssmCmd.Source remove $ServiceName confirm
    }
    & $nssmCmd.Source install $ServiceName $WrapperCmd
    & $nssmCmd.Source set $ServiceName AppDirectory $RepoRoot
    & $nssmCmd.Source set $ServiceName AppStdout (Join-Path $LogsDir "sync-agent-stdout.log")
    & $nssmCmd.Source set $ServiceName AppStderr (Join-Path $LogsDir "sync-agent-stderr.log")
    & $nssmCmd.Source set $ServiceName AppRotateFiles 1
    & $nssmCmd.Source set $ServiceName AppRotateOnline 1
    & $nssmCmd.Source set $ServiceName AppRotateBytes 5242880
    & $nssmCmd.Source set $ServiceName Start SERVICE_AUTO_START
    & $nssmCmd.Source start $ServiceName
    Write-Host "Installed and started Windows Service '$ServiceName' via NSSM with 5MB log rotation." -ForegroundColor Green
} else {
    Write-Host "NSSM not found on PATH; registering self-healing Windows Scheduled Task '$TaskName' running as SYSTEM at startup..." -ForegroundColor Yellow
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$WrapperCmd`" >> `"$LogsDir\sync-agent.log`" 2>&1" -WorkingDirectory $RepoRoot
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Registered and started Scheduled Task '$TaskName'." -ForegroundColor Green
}
