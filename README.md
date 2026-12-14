# HisabPilot AI (`v0.1.0`)

Local-first, policy-driven accounts receivable follow-up and customer notification platform for Nepali wholesale and distribution businesses using **BUSY Desktop**.

> **Business Boundary:** BUSY Desktop remains the authoritative accounting system of record. HisabPilot AI reads authorized BUSY Excel/CSV exports in **read-only** mode, reconciles receivables, applies company communication policies, and manages reminder workflows. It does not alter BUSY records or collect/hold customer money.

---

## System Architecture at a Glance

```text
BUSY Desktop (Authoritative Accounting Ledger)
   │  Read-only Excel / CSV exports (party, invoice, receipt, adjustment, contact)
   ▼
Designated Local Export Folder
   │  watchdog + 02:00 Asia/Kathmandu schedule (SHA-256 + HMAC-SHA256)
   ▼
Local Sync Agent (Windows Service / Linux systemd)
   │  HTTPS upload over TLS
   ▼
Caddy Reverse Proxy (:80 / :443, TLS + HSTS + Security Headers)
   ├──► Next.js 14 Dashboard (:3000, EN/NE, Light/Dark, AI Copilot)
   └──► FastAPI Backend (:8000, RBAC, Audit Chain, OpenAPI)
          ├──► MySQL 8.0 InnoDB utf8mb4 (SKIP LOCKED queue + Decimal(18,2))
          ├──► Redis 7 + Celery Worker/Beat (Daily 11-stage pipeline & alerts)
          └──► Messaging Adapters (Dry-Run / Sandbox / SMTP / WhatsApp / SMS)
```

---

## Safety Operating Modes

| Setting | Values | Default | Behavior |
|---|---|---|---|
| `DATA_MODE` | `demo \| shadow \| live` | `demo` | Controls data provenance banner & BUSY import isolation |
| `SEND_MODE` | `dry_run \| sandbox \| live` | `dry_run` | `dry_run`: previews logged only; `sandbox`: MockProvider Inbox; `live`: requires Owner §16.1 Go-Live sign-off + consent + allowlist |
| `AI_ENABLED` | `false \| true` | `false` | AI drafting/Copilot is optional, zero-hallucination validated, and falls back safely to approved templates |

---

## Quick Start (< 60 Minutes on Fresh Server, Demo in `dry_run`)

```bash
git clone <repo-url> hisabpilot-ai && cd hisabpilot-ai
cp .env.example .env
# Generate strong production secrets in .env (see docs/deployment/production-deployment.md)
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec -T api alembic upgrade head
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.apply_mysql_grants
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.seed_demo
```

Access the dashboard at `https://localhost` (`https://<server-lan-ip>`). See [Getting Started](docs/user-guides/getting-started.md) for the 5 demo RBAC credentials.

---

## Documentation Suite

| Document | Audience | Link |
|---|---|---|
| Architecture Overview & Diagrams | Developers / IT | [docs/architecture/overview.md](docs/architecture/overview.md) |
| Production Server Deployment (<60 min) | SysAdmins / IT | [docs/deployment/production-deployment.md](docs/deployment/production-deployment.md) |
| Sync Agent One-Page Install Guide | Office IT / Operator | [docs/deployment/sync-agent-one-pager.md](docs/deployment/sync-agent-one-pager.md) |
| Local Docker Dev Setup | Developers | [docs/deployment/local-docker.md](docs/deployment/local-docker.md) |
| Getting Started & Demo Logins | All Staff | [docs/user-guides/getting-started.md](docs/user-guides/getting-started.md) |
| Operator Guide (Accounts Staff) | Accounts Staff / Manager | [docs/user-guides/operator-guide.md](docs/user-guides/operator-guide.md) |
| Owner & Approver Guide | Owner / Supervisor | [docs/user-guides/owner-guide.md](docs/user-guides/owner-guide.md) |
| BUSY Exports & Mapping Guide | Accounts Manager | [docs/user-guides/busy-imports-and-sync-agent.md](docs/user-guides/busy-imports-and-sync-agent.md) |
| Security Architecture & Firewall Policy | Security / IT | [docs/security.md](docs/security.md) |
| Operations Runbook (Incident/Restore/Rollback) | On-call / IT | [docs/operations/runbook.md](docs/operations/runbook.md) |
| Troubleshooting Guide | IT / Accounts Staff | [docs/operations/troubleshooting.md](docs/operations/troubleshooting.md) |
| API & OpenAPI Documentation | Integrators / QA | [docs/api/openapi-guide.md](docs/api/openapi-guide.md) |
| Release & PDF §16.1 Go-Live Checklist | Owner / Release Lead | [docs/release-checklist.md](docs/release-checklist.md) |
| Day 9 Verification & Test Report | QA / Audit | [docs/test-report.md](docs/test-report.md) |
| Compiled Handover PDF Pack (`v0.1.0`) | Handover Archive | [docs/HisabPilot-AI-v0.1.0-Docs-Pack.pdf](docs/HisabPilot-AI-v0.1.0-Docs-Pack.pdf) |
