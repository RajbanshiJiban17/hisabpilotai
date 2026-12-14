#!/usr/bin/env bash
# Containerized daily encrypted MySQL backup loop for docker-compose.prod.yml
set -euo pipefail

: "${MYSQL_HOST:=mysql}"
: "${MYSQL_DATABASE:=hisabpilot}"
: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD must be set}"
: "${BACKUP_ENCRYPTION_PASSPHRASE:?BACKUP_ENCRYPTION_PASSPHRASE must be set}"
: "${BACKUP_RETENTION_DAYS:=30}"
: "${BACKUP_INTERVAL_SECONDS:=86400}"

if [[ ! "${MYSQL_DATABASE}" =~ ^[A-Za-z0-9_]+$ ]]; then
  echo "Invalid MYSQL_DATABASE identifier" >&2
  exit 1
fi

run_backup_once() {
  local ts out_file
  ts=$(date -u +"%Y%m%dT%H%M%SZ")
  out_file="/backups/${MYSQL_DATABASE}_${ts}.sql.gz.enc"
  mkdir -p /backups

  MYSQL_PWD="${MYSQL_ROOT_PASSWORD}" mysqldump \
    -h "${MYSQL_HOST}" \
    -uroot \
    --single-transaction \
    --routines \
    --triggers \
    --default-character-set=utf8mb4 \
    "${MYSQL_DATABASE}" \
    | gzip -c \
    | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_PASSPHRASE -out "${out_file}"

  sha256sum "${out_file}" > "${out_file}.sha256"
  echo "[backup] Encrypted dump written: ${out_file}"

  find /backups -name "${MYSQL_DATABASE}_*.sql.gz.enc*" -mtime "+${BACKUP_RETENTION_DAYS}" -delete || true
}

while true; do
  run_backup_once || echo "[backup] ERROR: scheduled backup failed at $(date -u +%Y-%m-%dT%H:%M:%SZ)" >&2
  sleep "${BACKUP_INTERVAL_SECONDS}"
done
