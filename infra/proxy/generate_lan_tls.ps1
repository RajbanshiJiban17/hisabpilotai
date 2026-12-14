# Generate internal Root CA & SAN TLS certificate on a Windows Office Server
param(
    [string]$LanHost = "hisabpilot.local",
    [string]$OutDir = "infra\proxy\certs"
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$openssl = Get-Command openssl -ErrorAction SilentlyContinue
if (-not $openssl) {
    Write-Host "OpenSSL CLI not found on PATH. Caddy 'TLS_MODE=internal' automatically manages local LAN certificates." -ForegroundColor Yellow
    Write-Host "To trust Caddy's internal Root CA on Windows clients after 'docker compose -f docker-compose.prod.yml up -d':"
    Write-Host "  docker compose -f docker-compose.prod.yml cp proxy:/data/caddy/pki/authorities/local/root.crt $OutDir\ca.crt"
    Write-Host "  Import-Certificate -FilePath $OutDir\ca.crt -CertStoreLocation Cert:\LocalMachine\Root"
    exit 0
}

$caKey = Join-Path $OutDir "ca.key"
$caCrt = Join-Path $OutDir "ca.crt"
if (-not (Test-Path $caKey) -or -not (Test-Path $caCrt)) {
    & $openssl.Source genrsa -out $caKey 4096
    & $openssl.Source req -x509 -new -nodes -key $caKey -sha256 -days 1825 `
        -subj "/CN=HisabPilot AI Local Office Root CA/O=HisabPilot/C=NP" `
        -out $caCrt
}

$sanPath = Join-Path $OutDir "san.cnf"
$ipLine = ""
if ($LanHost -match '^\d+\.\d+\.\d+\.\d+$') { $ipLine = "IP.2 = $LanHost" }

@"
[req]
prompt = no
default_bits = 2048
distinguished_name = dn
req_extensions = req_ext

[dn]
CN = $LanHost
O = HisabPilot AI Local Office
C = NP

[req_ext]
subjectAltName = @alt_names

[alt_names]
DNS.1 = localhost
DNS.2 = $LanHost
IP.1 = 127.0.0.1
$ipLine
"@ | Set-Content -Path $sanPath -Encoding ascii

$srvKey = Join-Path $OutDir "server.key"
$srvCsr = Join-Path $OutDir "server.csr"
$srvCrt = Join-Path $OutDir "server.crt"

& $openssl.Source genrsa -out $srvKey 2048
& $openssl.Source req -new -key $srvKey -out $srvCsr -config $sanPath
& $openssl.Source x509 -req -in $srvCsr -CA $caCrt -CAkey $caKey -CAcreateserial -out $srvCrt -days 825 -sha256 -extensions req_ext -extfile $sanPath
Remove-Item -Force $srvCsr, $sanPath -ErrorAction SilentlyContinue

Write-Host "LAN Root CA & Server Certificate ready in $OutDir" -ForegroundColor Green
