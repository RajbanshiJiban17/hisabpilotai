#!/usr/bin/env bash
# Encrypted daily MySQL backup with SHA-256 checksum & configurable retention.
# Supports Docker Compose (docker-compose.prod.yml / docker-compose.yml) or host mysqldump.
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
: "${BACKUP_DIR:=backups}"
: "${COMPOSE_FILE:=}"

if [[ ! "${MYSQL_DATABASE}" =~ ^[A-Za-z0-9_]+$ ]]; then
  echo "Invalid MYSQL_DATABASE identifier" >&2
  exit 1
fi

if [ -z "${COMPOSE_FILE}" ]; then
  if [ -f docker-compose.prod.yml ] && docker compose -f docker-compose.prod.yml ps --status running mysql >/dev/null 2>&1; then
    COMPOSE_FILE="docker-compose.prod.yml"
  else
    COMPOSE_FILE="docker-compose.yml"
  fi
fi

mkdir -p "${BACKUP_DIR}"
TS=$(date -u +"%Y%m%dT%H%M%SZ")
OUT_FILE="${BACKUP_DIR}/${MYSQL_DATABASE}_${TS}.sql.gz.enc"

if docker compose -f "${COMPOSE_FILE}" ps --status running mysql >/dev/null 2>&1; then
  docker compose -f "${COMPOSE_FILE}" exec -T -e MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql mysqldump \
    -uroot \
    --single-transaction \
    --routines \
    --triggers \
    --default-character-set=utf8mb4 \
    "${MYSQL_DATABASE}" \
    | gzip -c \
    | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -out "${OUT_FILE}"
else
  MYSQL_HOST_ADDR="${MYSQL_HOST:-127.0.0.1}"
  MYSQL_PORT_NUM="${MYSQL_PORT:-3306}"
  MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysqldump \
    -h "${MYSQL_HOST_ADDR}" -P "${MYSQL_PORT_NUM}" -uroot \
    --single-transaction --routines --triggers --default-character-set=utf8mb4 \
    "${MYSQL_DATABASE}" \
    | gzip -c \
    | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -out "${OUT_FILE}"
fi

if command -v sha256sum >/dev/null 2>&1; then
  sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
else
  shasum -a 256 "${OUT_FILE}" > "${OUT_FILE}.sha256"
fi

chmod 600 "${OUT_FILE}" "${OUT_FILE}.sha256"
echo "Encrypted backup created: ${OUT_FILE}"
find "${BACKUP_DIR}" -name "${MYSQL_DATABASE}_*.sql.gz.enc*" -mtime "+${BACKUP_RETENTION_DAYS}" -delete || true
