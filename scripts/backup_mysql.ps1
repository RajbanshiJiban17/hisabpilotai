# Encrypted Daily MySQL Backup Script for Windows Office Server
# Creates gzip + AES-256-CBC encrypted archive (.sql.gz.enc) + .sha256 checksum & enforces retention.
param(
    [string]$BackupDir = "backups",
    [string]$ComposeFile = "",
    [int]$RetentionDays = 0
)

$ErrorActionPreference = "Stop"

if (Test-Path ".env") {
    Get-Content ".env" | ForEach-Object {
        if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
            $k = $matches[1]; $v = $matches[2].Trim('"').Trim("'")
            if (-not [Environment]::GetEnvironmentVariable($k)) {
                [Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
}

$DbName = if ($env:MYSQL_DATABASE) { $env:MYSQL_DATABASE } else { "hisabpilot" }
if ($DbName -notmatch '^[A-Za-z0-9_]+$') { throw "Invalid MYSQL_DATABASE identifier" }
$RootPw = $env:MYSQL_ROOT_PASSWORD
$Passphrase = $env:BACKUP_ENCRYPTION_PASSPHRASE
if (-not $RootPw) { throw "MYSQL_ROOT_PASSWORD must be set" }
if (-not $Passphrase) { throw "BACKUP_ENCRYPTION_PASSPHRASE must be set" }
if ($RetentionDays -le 0) {
    $RetentionDays = if ($env:BACKUP_RETENTION_DAYS) { [int]$env:BACKUP_RETENTION_DAYS } else { 30 }
}

if (-not $ComposeFile) {
    if ((Test-Path "docker-compose.prod.yml") -and (docker compose -f docker-compose.prod.yml ps --status running mysql 2>$null)) {
        $ComposeFile = "docker-compose.prod.yml"
    } else {
        $ComposeFile = "docker-compose.yml"
    }
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$Ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$RawSql = Join-Path $env:TEMP "${DbName}_${Ts}.sql"
$OutFile = Join-Path $BackupDir "${DbName}_${Ts}.sql.gz.enc"

$env:MYSQL_PWD = $RootPw
try {
    $running = docker compose -f $ComposeFile ps --status running mysql 2>$null
    if ($running) {
        docker compose -f $ComposeFile exec -T -e MYSQL_PWD=$RootPw mysql mysqldump -uroot --single-transaction --routines --triggers --default-character-set=utf8mb4 $DbName > $RawSql
    } else {
        $mHost = if ($env:MYSQL_HOST) { $env:MYSQL_HOST } else { "127.0.0.1" }
        $mPort = if ($env:MYSQL_PORT) { $env:MYSQL_PORT } else { "3306" }
        mysqldump -h $mHost -P $mPort -uroot --single-transaction --routines --triggers --default-character-set=utf8mb4 $DbName > $RawSql
    }
    if ($LASTEXITCODE -ne 0) { throw "mysqldump failed with exit code $LASTEXITCODE" }

    # Compress with .NET GZipStream then encrypt with OpenSSL (or Python AES fallback)
    $GzPath = "${RawSql}.gz"
    $inStream = [System.IO.File]::OpenRead($RawSql)
    $outStream = [System.IO.File]::Create($GzPath)
    $gzStream = New-Object System.IO.Compression.GZipStream($outStream, [System.IO.Compression.CompressionLevel]::Optimal)
    $inStream.CopyTo($gzStream)
    $gzStream.Dispose(); $outStream.Dispose(); $inStream.Dispose()

    $openssl = Get-Command openssl -ErrorAction SilentlyContinue
    if ($openssl) {
        $env:HP_PASS_TMP = $Passphrase
        & $openssl.Source enc -aes-256-cbc -salt -pbkdf2 -pass env:HP_PASS_TMP -in $GzPath -out $OutFile
        Remove-Item Env:HP_PASS_TMP -ErrorAction SilentlyContinue
    } else {
        $py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
        & $py -c "import base64, hashlib, os, sys; from cryptography.fernet import Fernet; key = base64.urlsafe_b64encode(hashlib.pbkdf2_hmac('sha256', os.environ['HP_PASS_TMP'].encode(), b'hisabpilot-bk-v1', 200000, 32)); data = open(sys.argv[1],'rb').read(); open(sys.argv[2],'wb').write(b'HPFERNET1' + Fernet(key).encrypt(data))" $GzPath $OutFile
    }

    $hash = (Get-FileHash -Path $OutFile -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path -Leaf $OutFile)" | Set-Content -Path "${OutFile}.sha256" -Encoding ascii
    Write-Host "Encrypted backup created: $OutFile (SHA256: $hash)" -ForegroundColor Green

    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    Get-ChildItem -Path $BackupDir -Filter "${DbName}_*.sql.gz.enc*" | Where-Object { $_.LastWriteTime -lt $cutoff } | Remove-Item -Force
} finally {
    Remove-Item -Force $RawSql, "${RawSql}.gz" -ErrorAction SilentlyContinue
    Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue
}
