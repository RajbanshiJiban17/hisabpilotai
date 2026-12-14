#!/usr/bin/env bash
# Generate an internal Root CA and TLS certificate for LAN office deployments.
# Usage: bash infra/proxy/generate_lan_tls.sh [hostname_or_ip]
set -euo pipefail

LAN_HOST="${1:-hisabpilot.local}"
OUT_DIR="infra/proxy/certs"
mkdir -p "${OUT_DIR}"

if ! command -v openssl >/dev/null 2>&1; then
  echo "Error: openssl is required" >&2
  exit 1
fi

if [ ! -f "${OUT_DIR}/ca.key" ] || [ ! -f "${OUT_DIR}/ca.crt" ]; then
  openssl genrsa -out "${OUT_DIR}/ca.key" 4096
  openssl req -x509 -new -nodes -key "${OUT_DIR}/ca.key" -sha256 -days 1825 \
    -subj "/CN=HisabPilot AI Local Office Root CA/O=HisabPilot/C=NP" \
    -out "${OUT_DIR}/ca.crt"
fi

cat > "${OUT_DIR}/san.cnf" <<EOF
[req]
prompt = no
default_bits = 2048
distinguished_name = dn
req_extensions = req_ext

[dn]
CN = ${LAN_HOST}
O = HisabPilot AI Local Office
C = NP

[req_ext]
subjectAltName = @alt_names

[alt_names]
DNS.1 = localhost
DNS.2 = ${LAN_HOST}
IP.1 = 127.0.0.1
EOF

if [[ "${LAN_HOST}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "IP.2 = ${LAN_HOST}" >> "${OUT_DIR}/san.cnf"
fi

openssl genrsa -out "${OUT_DIR}/server.key" 2048
openssl req -new -key "${OUT_DIR}/server.key" -out "${OUT_DIR}/server.csr" -config "${OUT_DIR}/san.cnf"
openssl x509 -req -in "${OUT_DIR}/server.csr" -CA "${OUT_DIR}/ca.crt" -CAkey "${OUT_DIR}/ca.key" \
  -CAcreateserial -out "${OUT_DIR}/server.crt" -days 825 -sha256 \
  -extensions req_ext -extfile "${OUT_DIR}/san.cnf"

chmod 600 "${OUT_DIR}/ca.key" "${OUT_DIR}/server.key"
chmod 644 "${OUT_DIR}/ca.crt" "${OUT_DIR}/server.crt"
rm -f "${OUT_DIR}/server.csr" "${OUT_DIR}/san.cnf"

echo "Generated LAN TLS certs in ${OUT_DIR}:"
echo "  - Trust ${OUT_DIR}/ca.crt on office client browsers"
echo "  - Set TLS_MODE=/etc/caddy/certs/server.crt /etc/caddy/certs/server.key in .env for custom cert mode"
