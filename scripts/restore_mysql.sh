#!/usr/bin/env bash
# Restore an encrypted MySQL backup (.sql.gz.enc) with SHA-256 verification.
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <path-to-encrypted-backup.sql.gz.enc> [target_db]"
  exit 1
fi

BACKUP_FILE="$1"
if [ ! -f "${BACKUP_FILE}" ]; then
  echo "Backup file not found: ${BACKUP_FILE}" >&2
  exit 1
fi

if [ -f "${BACKUP_FILE}.sha256" ]; then
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c "${BACKUP_FILE}.sha256"
  else
    shasum -a 256 -c "${BACKUP_FILE}.sha256"
  fi
fi

if [ -f .env ]; then
  set -a
  source .env
  set +a
fi

TARGET_DB="${2:-${MYSQL_DATABASE:-hisabpilot}}"
: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD must be set}"
: "${BACKUP_ENCRYPTION_PASSPHRASE:?BACKUP_ENCRYPTION_PASSPHRASE must be set}"
: "${COMPOSE_FILE:=}"

if [[ ! "${TARGET_DB}" =~ ^[A-Za-z0-9_]+$ ]]; then
  echo "Invalid TARGET_DB identifier" >&2
  exit 1
fi

if [ -z "${COMPOSE_FILE}" ]; then
  if [ -f docker-compose.prod.yml ] && docker compose -f docker-compose.prod.yml ps --status running mysql >/dev/null 2>&1; then
    COMPOSE_FILE="docker-compose.prod.yml"
  else
    COMPOSE_FILE="docker-compose.yml"
  fi
fi

if docker compose -f "${COMPOSE_FILE}" ps --status running mysql >/dev/null 2>&1; then
  docker compose -f "${COMPOSE_FILE}" exec -T -e MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql mysql -uroot \
    -e "CREATE DATABASE IF NOT EXISTS \`${TARGET_DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"

  openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -in "${BACKUP_FILE}" \
    | gunzip -c \
    | docker compose -f "${COMPOSE_FILE}" exec -T -e MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql mysql -uroot --default-character-set=utf8mb4 "${TARGET_DB}"

  echo "Restore completed into database: ${TARGET_DB}"
  docker compose -f "${COMPOSE_FILE}" exec -T -e MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql mysql -uroot "${TARGET_DB}" \
    -e "SELECT COUNT(*) AS table_count FROM information_schema.tables WHERE table_schema='${TARGET_DB}';"
else
  MYSQL_HOST_ADDR="${MYSQL_HOST:-127.0.0.1}"
  MYSQL_PORT_NUM="${MYSQL_PORT:-3306}"
  MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql -h "${MYSQL_HOST_ADDR}" -P "${MYSQL_PORT_NUM}" -uroot \
    -e "CREATE DATABASE IF NOT EXISTS \`${TARGET_DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
  openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -in "${BACKUP_FILE}" \
    | gunzip -c \
    | MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysql -h "${MYSQL_HOST_ADDR}" -P "${MYSQL_PORT_NUM}" -uroot --default-character-set=utf8mb4 "${TARGET_DB}"
  echo "Restore completed into database: ${TARGET_DB}"
fi
