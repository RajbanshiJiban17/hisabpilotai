# Register Automated Daily 01:30 Encrypted Backup Task in Windows Task Scheduler
param(
    [string]$RepoRoot = "C:\hisabpilot-ai",
    [string]$TaskName = "HisabPilotDailyEncryptedBackup",
    [string]$ScheduleTime = "01:30"
)

$ErrorActionPreference = "Stop"
$scriptPath = Join-Path $RepoRoot "scripts\backup_mysql.ps1"
if (-not (Test-Path $scriptPath)) { throw "Missing $scriptPath" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`"" -WorkingDirectory $RepoRoot
$trigger = New-ScheduledTaskTrigger -Daily -At $ScheduleTime
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Host "Registered Windows Task Scheduler job '$TaskName' running daily at $ScheduleTime." -ForegroundColor Green
