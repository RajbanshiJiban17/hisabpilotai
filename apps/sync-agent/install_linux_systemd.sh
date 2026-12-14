#!/usr/bin/env bash
# Install, verify, or uninstall the HisabPilot AI Local BUSY Sync Agent systemd service on Linux.
# Usage:
#   sudo bash apps/sync-agent/install_linux_systemd.sh \
#     --api-url https://localhost/api/v1 \
#     --key-id AGY-KEY-001 \
#     --hmac-secret <secret>
#   sudo bash apps/sync-agent/install_linux_systemd.sh --status
#   sudo bash apps/sync-agent/install_linux_systemd.sh --uninstall
set -euo pipefail

SERVICE_NAME="hisabpilot-sync-agent"
INSTALL_DIR="${INSTALL_DIR:-/opt/hisabpilot-ai}"
ENV_DIR="/etc/hisabpilot"
ENV_FILE="${ENV_DIR}/sync-agent.env"
SERVICE_DEST="/etc/systemd/system/${SERVICE_NAME}.service"

API_URL=""
COMPANY_ID="1"
KEY_ID=""
HMAC_SECRET=""
WATCH_DIR="${INSTALL_DIR}/exports/incoming"
ARCHIVE_DIR="${INSTALL_DIR}/exports/archive"
SCHEDULE_TIME="02:00"
ACTION="install"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-dir) INSTALL_DIR="$2"; shift 2 ;;
    --api-url) API_URL="$2"; shift 2 ;;
    --company-id) COMPANY_ID="$2"; shift 2 ;;
    --key-id) KEY_ID="$2"; shift 2 ;;
    --hmac-secret) HMAC_SECRET="$2"; shift 2 ;;
    --watch-dir) WATCH_DIR="$2"; shift 2 ;;
    --archive-dir) ARCHIVE_DIR="$2"; shift 2 ;;
    --schedule-time) SCHEDULE_TIME="$2"; shift 2 ;;
    --uninstall) ACTION="uninstall"; shift ;;
    --status) ACTION="status"; shift ;;
    *) echo "Unknown flag: $1" >&2; exit 1 ;;
  esac
done

if [ "${ACTION}" = "status" ]; then
  systemctl status "${SERVICE_NAME}" --no-pager || true
  journalctl -u "${SERVICE_NAME}" -n 25 --no-pager || true
  exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run with sudo / root privileges." >&2
  exit 1
fi

if [ "${ACTION}" = "uninstall" ]; then
  systemctl stop "${SERVICE_NAME}" || true
  systemctl disable "${SERVICE_NAME}" || true
  rm -f "${SERVICE_DEST}"
  systemctl daemon-reload
  echo "Uninstalled ${SERVICE_NAME}. Config kept at ${ENV_FILE}."
  exit 0
fi

id -u hisabpilot >/dev/null 2>&1 || useradd --system --shell /usr/sbin/nologin --home-dir "${INSTALL_DIR}" hisabpilot
mkdir -p "${INSTALL_DIR}/exports/incoming" "${INSTALL_DIR}/exports/archive" "${WATCH_DIR}" "${ARCHIVE_DIR}" "${ENV_DIR}"

if [ ! -x "${INSTALL_DIR}/.venv/bin/python" ]; then
  python3 -m venv "${INSTALL_DIR}/.venv"
  "${INSTALL_DIR}/.venv/bin/pip" install --no-cache-dir -e "${INSTALL_DIR}"
fi

if [ -n "${API_URL}" ] && [ -n "${KEY_ID}" ] && [ -n "${HMAC_SECRET}" ]; then
  cat > "${ENV_FILE}" <<EOF
SYNC_AGENT_API_URL=${API_URL}
SYNC_AGENT_COMPANY_ID=${COMPANY_ID}
SYNC_AGENT_KEY_ID=${KEY_ID}
SYNC_AGENT_HMAC_SECRET=${HMAC_SECRET}
SYNC_AGENT_WATCH_DIR=${WATCH_DIR}
SYNC_AGENT_ARCHIVE_DIR=${ARCHIVE_DIR}
SYNC_AGENT_STATE_FILE=${INSTALL_DIR}/exports/.sync_agent_state.json
SYNC_AGENT_SCHEDULE_TIME=${SCHEDULE_TIME}
APP_TIMEZONE=Asia/Kathmandu
SYNC_AGENT_POLL_SECONDS=30
LOG_LEVEL=INFO
EOF
elif [ ! -f "${ENV_FILE}" ]; then
  echo "Provide --api-url, --key-id, and --hmac-secret (or pre-create ${ENV_FILE})." >&2
  exit 1
fi

chown -R hisabpilot:hisabpilot "${INSTALL_DIR}/exports" "${WATCH_DIR}" "${ARCHIVE_DIR}"
chown root:hisabpilot "${ENV_FILE}"
chmod 640 "${ENV_FILE}"

sed "s|/opt/hisabpilot-ai|${INSTALL_DIR}|g" infra/systemd/hisabpilot-sync-agent.service > "${SERVICE_DEST}"
chmod 644 "${SERVICE_DEST}"

systemctl daemon-reload
systemctl enable --now "${SERVICE_NAME}"
systemctl --no-pager status "${SERVICE_NAME}"
