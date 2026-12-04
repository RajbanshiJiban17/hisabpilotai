# BUSY Exports, Column Mapping & Local Sync Agent

## 1. Demo Data Generator (Development & Testing)
Generate deterministic synthetic BUSY exports (300 parties, ~1,500 invoices, ~800 receipts, `day2/` re-import delta, and `bad_files/` negative tests):

```bash
python -m tools.demo.generate --parties 300 --seed 42 --out ./exports/demo
```

## 2. BUSY Column Mappings (`ASSUMED - verify with real export`)
Default mappings in `column_mappings` (v1) are marked **`ASSUMED - verify with real export`**. Before enabling live reminders on real BUSY exports:
1. Open **BUSY Imports** (`/imports`) in the dashboard.
2. Upload a real sample `.csv` or `.xlsx` export and click **Preview & Validate**.
3. Save and activate a verified mapping version (`POST /api/v1/imports/mappings`).

## 3. Local Sync Agent
- Watches `SYNC_AGENT_WATCH_DIR` using `watchdog` and runs a daily scheduled scan at `02:00 Asia/Kathmandu`.
- Recovers missed scheduled runs automatically on startup/wake using persistent `.sync_agent_state.json`.
- Authenticates using `X-Agent-Key-Id`, `X-Agent-Timestamp`, and `X-Agent-Signature` (HMAC-SHA256).
- Packaging scripts:
  - Windows (NSSM): `apps/sync-agent/install_windows_nssm.ps1`
  - Linux (systemd): `infra/systemd/hisabpilot-sync-agent.service`
