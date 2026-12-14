# BUSY Sync Agent — One-Page Install Guide

**Goal:** Install the read-only local BUSY Desktop export sync service on a Windows BUSY machine (NSSM / Task Scheduler) or Linux server (`systemd`) in under 5 minutes.

---

## 1. Prerequisites
- Python **3.12+** installed with repo `.venv` (`pip install -e .`).
- Server URL reachable from BUSY PC (e.g., `https://hisabpilot.local/api/v1` or `http://localhost:8000/api/v1`).
- Agent credentials created in **Admin -> Masked Credentials & Backups** (or `.env`):
  - `SYNC_AGENT_KEY_ID` (e.g., `AGY-HIMALAYAN-01`)
  - `SYNC_AGENT_HMAC_SECRET` (random 64-char hex secret)
- BUSY export folder created (default: `C:\hisabpilot-ai\exports\incoming` or `/opt/hisabpilot-ai/exports/incoming`).

---

## 2. Option A — Windows Service Install (Administrator PowerShell)

Run from the repository root (`C:\hisabpilot-ai`):

```powershell
# Installs NSSM Windows service (auto-rotates 5 MB logs) or self-healing Task Scheduler fallback
.\apps\sync-agent\install_windows_nssm.ps1 `
  -RepoRoot "C:\hisabpilot-ai" `
  -ApiUrl "https://localhost/api/v1" `
  -KeyId "AGY-HIMALAYAN-01" `
  -HmacSecret "<PASTE_HMAC_SECRET>" `
  -WatchDir "C:\BUSY_Exports\HisabPilot"
```

**Verify / Check Status / Uninstall:**
```powershell
.\apps\sync-agent\install_windows_nssm.ps1 -Verify
Get-Content C:\hisabpilot-ai\logs\sync-agent-stdout.log -Tail 20
.\apps\sync-agent\install_windows_nssm.ps1 -Uninstall
```

---

## 3. Option B — Linux `systemd` Install (`root` / `sudo`)

Run from the repository root (`/opt/hisabpilot-ai`):

```bash
sudo bash apps/sync-agent/install_linux_systemd.sh \
  --install-dir /opt/hisabpilot-ai \
  --api-url https://localhost/api/v1 \
  --key-id AGY-HIMALAYAN-01 \
  --hmac-secret "<PASTE_HMAC_SECRET>" \
  --watch-dir /opt/hisabpilot-ai/exports/incoming
```

**Verify / Logs / Uninstall:**
```bash
sudo bash apps/sync-agent/install_linux_systemd.sh --status
sudo journalctl -u hisabpilot-sync-agent -f
sudo bash apps/sync-agent/install_linux_systemd.sh --uninstall
```

---

## 4. Verification Checklist
1. Drop a sample `party_export.csv` into the watched folder.
2. Check **BUSY Imports** (`/imports`) in the dashboard: import job appears with `dataset_type=party` and SHA-256 checksum.
3. Open **Health / Notifications** -> **Sync Agent** component shows `Sync agent data is fresh` and recent `last_agent_heartbeat_at`.
4. Missed `02:00 Asia/Kathmandu` runs recover automatically on boot using `exports/.sync_agent_state.json`.
