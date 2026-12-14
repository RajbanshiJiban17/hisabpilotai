# Release Checklist & PDF §16.1 Go-Live Gate (`v0.1.0`)

**Release Tag:** `v0.1.0`  
**Default Safe Rollout State:** `DATA_MODE=demo`, `SEND_MODE=dry_run`, `AI_ENABLED=false`

---

## 1. Pre-Release Engineering Checklist (`v0.1.0`)

- [x] **Code Quality & Typing:** `ruff format --check .`, `ruff check .`, `mypy --strict` (`0` errors across backend), `next lint` (`0` warnings/errors), `tsc --noEmit` (`0` errors).
- [x] **Security Audit & Hardening:** `bandit` (`0` Medium/High), `pip-audit` (`0` CVEs), SSRF/CRLF guardrails, fail-closed `APP_ENV=production` config check, Schemathesis API fuzzing across 98 endpoints (`0` 5xx), RBAC/IDOR + upload abuse tests passing.
- [x] **Core Test Coverage & Acceptance:** >= 85% coverage across `policy` (94.1%), `security` (95.0%), `messaging` (85.6%), `imports` (85.6%), `receivables` (85.3%); 20/20 PDF §13 & 14/14 PDF §16 criteria automated and documented in [docs/test-report.md](test-report.md).
- [x] **Production Containers & TLS:** `docker-compose.prod.yml` verified with non-root users, memory/CPU/PID limits, `json-file` log rotation, Caddy TLS proxy (`infra/proxy/Caddyfile.prod`), and OS firewall guidance.
- [x] **Sync Agent & Backup Drills:** Windows NSSM/Task Scheduler & Linux `systemd` installers ready; AES-256-CBC encrypted daily backup + SHA-256 + restore drill verified with MySQL `financial_parity: true`.
- [x] **Monitoring & Alerting:** `/health` (`v0.1.0`), `/api/v1/health/detailed`, 15-minute Celery Beat `monitor_operational_health` (`STALE_DATA_ALERT`, `FAILED_JOB_ALERT`, webhook notification).
- [x] **Documentation & Handover Pack:** Full docs suite authored, OpenAPI schema exported (`docs/api/openapi.json`), and compiled PDF handover pack exported (`docs/HisabPilot-AI-v0.1.0-Docs-Pack.pdf`).
- [ ] **Git Tag:** Create annotated release tag `git tag -a v0.1.0 -m "HisabPilot AI v0.1.0 initial production release"`.

---

## 2. PDF Section 16.1 Go-Live Checklist (Wired in Admin UI -> `/users`)

Live customer messaging (`SEND_MODE=live`) remains locked in both API and UI until Owner verifies all **8 PDF §16.1 items** in **Admin Console -> Modes & Go-Live Checklist**:

| # | PDF §16.1 Requirement | System Check / UI Control | API Key (`go-live`) |
|---:|---|---|---|
| 1 | BUSY export sample and field mapping signed off | Active `ColumnMapping` + completed `ImportJob` | `s16_1_busy_mapping` |
| 2 | Outstanding totals reconciled with BUSY for a defined test date | `PaymentAllocation` evidence + Owner test-date sign-off | `s16_1_totals_reconciled` |
| 3 | Company policy and message templates approved by owner | Active `Policy` + approved `EN` & `NE` templates | `s16_1_policy_templates` |
| 4 | Contact permissions, channel configuration and opt-out process verified | Validated `PartyContact`s + active `ProviderCredential` | `s16_1_contacts_channels_optout` |
| 5 | Approval roles and escalation owners assigned | Active `owner_admin` / `supervisor_approver` users | `s16_1_approval_escalation_roles` |
| 6 | Backups and restore procedure tested | Encrypted backup archive / restore test attestation | `s16_1_backups_restore_tested` |
| 7 | Test messages completed; duplicate and failure scenarios passed | Sandbox notifications + scenario sign-off | `s16_1_test_messages_scenarios` |
| 8 | Staff trained; support and rollback contact documented | Support/rollback contact field + training attestation | `s16_1_staff_trained_rollback` |
