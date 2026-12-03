# Windows Service installation script using NSSM (Non-Sucking Service Manager)
# Run from an elevated PowerShell prompt on the BUSY Desktop / local server host.

param(
    [string]$ServiceName = "HisabPilotSyncAgent",
    [string]$RepoRoot = "C:\hisabpilot-ai",
    [string]$PythonExe = "C:\hisabpilot-ai\.venv\Scripts\python.exe",
    [string]$NssmExe = "nssm.exe"
)

& $NssmExe install $ServiceName $PythonExe "$RepoRoot\apps\sync-agent\agent.py"
& $NssmExe set $ServiceName AppDirectory $RepoRoot
& $NssmExe set $ServiceName AppStdout "$RepoRoot\logs\sync-agent-stdout.log"
& $NssmExe set $ServiceName AppStderr "$RepoRoot\logs\sync-agent-stderr.log"
& $NssmExe set $ServiceName Start SERVICE_AUTO_START
& $NssmExe start $ServiceName
