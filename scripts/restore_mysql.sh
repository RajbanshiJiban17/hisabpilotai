#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <path-to-encrypted-backup.sql.gz.enc> [target_db]"
  exit 1
fi

BACKUP_FILE="$1"
if [ ! -f "${BACKUP_FILE}" ]; then
  echo "Backup file not found: ${BACKUP_FILE}"
  exit 1
fi

if [ -f .env ]; then
  set -a
  source .env
  set +a
fi

TARGET_DB="${2:-${MYSQL_DATABASE:-hisabpilot}}"
: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD must be set}"
: "${BACKUP_ENCRYPTION_PASSPHRASE:?BACKUP_ENCRYPTION_PASSPHRASE must be set}"

docker compose exec -T mysql mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" \
  -e "CREATE DATABASE IF NOT EXISTS \`${TARGET_DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"

openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -in "${BACKUP_FILE}" \
  | gunzip -c \
  | docker compose exec -T mysql mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" --default-character-set=utf8mb4 "${TARGET_DB}"

echo "Restore completed into database: ${TARGET_DB}"
docker compose exec -T mysql mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" "${TARGET_DB}" \
  -e "SELECT COUNT(*) AS table_count FROM information_schema.tables WHERE table_schema='${TARGET_DB}';"
