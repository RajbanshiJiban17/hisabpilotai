# Restore Encrypted MySQL Backup (.sql.gz.enc) on Windows Office Server
param(
    [Parameter(Mandatory=$true)][string]$BackupFile,
    [string]$TargetDb = "",
    [string]$ComposeFile = ""
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $BackupFile)) { throw "Backup file not found: $BackupFile" }

$ShaFile = "${BackupFile}.sha256"
if (Test-Path $ShaFile) {
    $expected = (Get-Content $ShaFile -First 1).Split(" ")[0].Trim().ToLowerInvariant()
    $actual = (Get-FileHash -Path $BackupFile -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($expected -ne $actual) {
        throw "SHA-256 checksum mismatch for $BackupFile! Expected $expected, got $actual."
    }
    Write-Host "SHA-256 verified ($actual)." -ForegroundColor Green
}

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

if (-not $TargetDb) { $TargetDb = if ($env:MYSQL_DATABASE) { $env:MYSQL_DATABASE } else { "hisabpilot" } }
if ($TargetDb -notmatch '^[A-Za-z0-9_]+$') { throw "Invalid TargetDb identifier" }
$RootPw = $env:MYSQL_ROOT_PASSWORD
$Passphrase = $env:BACKUP_ENCRYPTION_PASSPHRASE
if (-not $RootPw -or -not $Passphrase) { throw "MYSQL_ROOT_PASSWORD and BACKUP_ENCRYPTION_PASSPHRASE must be set" }

$TmpGz = Join-Path $env:TEMP ("restore_" + [guid]::NewGuid().ToString() + ".sql.gz")
$TmpSql = $TmpGz -replace '\.gz$', ''

try {
    $header = [System.IO.File]::ReadAllBytes($BackupFile)[0..8]
    $headerStr = [System.Text.Encoding]::ASCII.GetString($header)
    $env:HP_PASS_TMP = $Passphrase
    if ($headerStr -eq "HPFERNET1") {
        $py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
        & $py -c "import base64, hashlib, os, sys; from cryptography.fernet import Fernet; key = base64.urlsafe_b64encode(hashlib.pbkdf2_hmac('sha256', os.environ['HP_PASS_TMP'].encode(), b'hisabpilot-bk-v1', 200000, 32)); raw = open(sys.argv[1],'rb').read()[9:]; open(sys.argv[2],'wb').write(Fernet(key).decrypt(raw))" $BackupFile $TmpGz
    } else {
        $openssl = Get-Command openssl -ErrorAction SilentlyContinue
        if (-not $openssl) { throw "OpenSSL required to decrypt .sql.gz.enc backup" }
        & $openssl.Source enc -d -aes-256-cbc -pbkdf2 -pass env:HP_PASS_TMP -in $BackupFile -out $TmpGz
    }
    Remove-Item Env:HP_PASS_TMP -ErrorAction SilentlyContinue

    $inFs = [System.IO.File]::OpenRead($TmpGz)
    $gz = New-Object System.IO.Compression.GZipStream($inFs, [System.IO.Compression.CompressionMode]::Decompress)
    $outFs = [System.IO.File]::Create($TmpSql)
    $gz.CopyTo($outFs)
    $outFs.Dispose(); $gz.Dispose(); $inFs.Dispose()

    if (-not $ComposeFile) {
        $ComposeFile = if ((Test-Path "docker-compose.prod.yml") -and (docker compose -f docker-compose.prod.yml ps --status running mysql 2>$null)) { "docker-compose.prod.yml" } else { "docker-compose.yml" }
    }

    $createSql = "CREATE DATABASE IF NOT EXISTS ``$TargetDb`` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
    if (docker compose -f $ComposeFile ps --status running mysql 2>$null) {
        docker compose -f $ComposeFile exec -T -e MYSQL_PWD=$RootPw mysql mysql -uroot -e $createSql
        Get-Content -Raw -Encoding UTF8 $TmpSql | docker compose -f $ComposeFile exec -T -e MYSQL_PWD=$RootPw mysql mysql -uroot --default-character-set=utf8mb4 $TargetDb
    } else {
        $mHost = if ($env:MYSQL_HOST) { $env:MYSQL_HOST } else { "127.0.0.1" }
        $mPort = if ($env:MYSQL_PORT) { $env:MYSQL_PORT } else { "3306" }
        $env:MYSQL_PWD = $RootPw
        mysql -h $mHost -P $mPort -uroot -e $createSql
        cmd /c "mysql -h $mHost -P $mPort -uroot --default-character-set=utf8mb4 $TargetDb < `"$TmpSql`""
    }
    Write-Host "Restore completed into database: $TargetDb" -ForegroundColor Green
} finally {
    Remove-Item -Force $TmpGz, $TmpSql -ErrorAction SilentlyContinue
    Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue
}
