# Operations Runbook (`docs/operations/runbook.md`)

**Scope:** Incident response, encrypted MySQL backup/restore drill, database/application rollback, and alert triage for HisabPilot AI `v0.1.0`.

---

## 1. Incident Severity & Response Matrix

| Alert / Incident | Trigger | Immediate Safe Behavior | Operator Action |
|---|---|---|---|
| **Stale BUSY Data** (`STALE_DATA_ALERT`) | Sync missed > threshold | Financial reminders pause automatically (`STALE_DATA`) | Inspect Sync Agent logs, verify BUSY export folder, run manual upload if urgent |
| **Failed Background Job** (`FAILED_JOB_ALERT`) | `SystemJob.run_status == failed` | Audit alert logged; dead-letter isolated | Check `docker compose -f docker-compose.prod.yml logs worker beat` and retry |
| **Queue Stuck / Mid-Send Crash** | Worker killed while `sending` | `recover_stale_sending_locks` reclaims locks safely without duplicate sends | Restart worker; verify provider ref capture |
| **Provider / Webhook Outage** | 5xx / timeout from WhatsApp/SMS/SMTP | Exponential backoff (max 3 retries) -> `dead_letter`; delivery stays `failed`/`unknown` | Test `/notifications` Delivery Diagnostics; keep `SEND_MODE=sandbox` if needed |
| **Database Unavailable** | `GET /health` -> `503` | API refuses traffic cleanly | Restart MySQL, check disk space (`df -h`), restore latest backup if corrupt |

---

## 2. Encrypted Backup & Restore Procedure

### Create an On-Demand Encrypted Backup
- **Linux / macOS:** `bash scripts/backup_mysql.sh`
- **Windows Server:** `.\scripts\backup_mysql.ps1`
- **Output:** `backups/hisabpilot_<YYYYMMDDTHHMMSSZ>.sql.gz.enc` + `.sha256` checksum.

### Restore & Verify Drill (Safe Scratch DB First)
1. **Verify SHA-256 & restore into scratch DB `hisabpilot_restore_drill`:**
   - Linux: `bash scripts/restore_mysql.sh backups/hisabpilot_<TS>.sql.gz.enc hisabpilot_restore_drill`
   - Windows: `.\scripts\restore_mysql.ps1 -BackupFile backups\hisabpilot_<TS>.sql.gz.enc -TargetDb hisabpilot_restore_drill`
2. **Verify financial parity & table count:**
   ```bash
   python -m scripts.backup_restore_drill
   ```
3. **Production cutover restore (during maintenance window):**
   ```bash
   docker compose -f docker-compose.prod.yml stop api worker beat dashboard
   bash scripts/restore_mysql.sh backups/hisabpilot_<TS>.sql.gz.enc hisabpilot
   docker compose -f docker-compose.prod.yml start api worker beat dashboard
   ```

---

## 3. Rollback Procedures

### Emergency Notification Kill Switch (< 10 seconds)
1. In Dashboard -> **Notifications**, click **Pause Queue** (`POST /api/v1/notifications/queue/pause`).
2. Or in **Admin -> Modes & Go-Live Checklist**, switch `SEND_MODE` to `dry_run` or `sandbox` (or set `SEND_MODE=dry_run` in `.env` and restart `api worker`).

### Policy Version Rollback
1. Open **Settings / Policy Editor (`/settings`)** -> **Version History**.
2. Inspect JSON diff against prior active version and click **Rollback**. Audited in `audit_events`.

### Application & Database Release Rollback
```bash
# 1. Stop app containers
docker compose -f docker-compose.prod.yml stop api worker beat dashboard

# 2. If schema migration needs reverting (ONLY if safe; else restore pre-upgrade MySQL backup)
docker compose -f docker-compose.prod.yml run --rm api alembic downgrade -1

# 3. Checkout previous release tag (e.g. v0.1.0) & rebuild
git checkout <previous-tag>
docker compose -f docker-compose.prod.yml up -d --build
```
