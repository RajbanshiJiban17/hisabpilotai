#!/usr/bin/env bash
set -euo pipefail

if [ -f .env ]; then
  set -a
  source .env
  set +a
fi

: "${MYSQL_DATABASE:=hisabpilot}"
: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD must be set}"
: "${BACKUP_ENCRYPTION_PASSPHRASE:?BACKUP_ENCRYPTION_PASSPHRASE must be set}"
: "${BACKUP_RETENTION_DAYS:=30}"

if [[ ! "${MYSQL_DATABASE}" =~ ^[A-Za-z0-9_]+$ ]]; then
  echo "Invalid MYSQL_DATABASE identifier" >&2
  exit 1
fi

mkdir -p backups
TS=$(date -u +"%Y%m%dT%H%M%SZ")
OUT_FILE="backups/${MYSQL_DATABASE}_${TS}.sql.gz.enc"

docker compose exec -T -e MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql mysqldump \
  -uroot \
  --single-transaction \
  --routines \
  --triggers \
  --default-character-set=utf8mb4 \
  "${MYSQL_DATABASE}" \
  | gzip -c \
  | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -out "${OUT_FILE}"

echo "Encrypted backup created: ${OUT_FILE}"
find backups -name "${MYSQL_DATABASE}_*.sql.gz.enc" -mtime "+${BACKUP_RETENTION_DAYS}" -delete || true
