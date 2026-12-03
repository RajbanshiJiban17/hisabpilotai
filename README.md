# HisabPilot AI

Local-first, policy-driven accounts receivable follow-up and customer notification platform for Nepali wholesale and distribution businesses using **BUSY Desktop**.

> **Business Boundary:** BUSY Desktop remains the authoritative accounting system of record. HisabPilot AI reads authorized BUSY Excel/CSV exports in **read-only** mode, reconciles receivables, applies company communication policies, and manages reminder workflows. It does not alter BUSY records or collect/hold customer money.

## Safety Operating Modes

| Setting | Values | Default | Behavior |
|---|---|---|---|
| `DATA_MODE` | `demo \| shadow \| live` | `demo` | Controls data provenance banner & import isolation |
| `SEND_MODE` | `dry_run \| sandbox \| live` | `dry_run` | `dry_run`: previews stored only; `sandbox`: MockProvider + Sandbox Inbox; `live`: requires `go_live_approved=true`, valid consent, and pilot allowlist |

## Quick Start (Docker Compose)

```bash
cp .env.example .env
make up
make migrate
make seed
```

Services started by `make up`:
- `proxy` (Caddy reverse proxy — `http://localhost` / `https://localhost`)
- `dashboard` (Next.js 14 App Router UI)
- `api` (FastAPI backend)
- `worker` (Celery worker)
- `beat` (Celery Beat scheduler)
- `mysql` (MySQL 8.0 InnoDB `utf8mb4`)
- `redis` (Redis 7)

## Seeded Demo Users (Day 1)
See [docs/user-guides/getting-started.md](docs/user-guides/getting-started.md) for the 5 RBAC role accounts created by `make seed`.

## Documentation
- [Architecture Overview](docs/architecture/overview.md)
- [Architecture Decisions](docs/decisions.md)
- [Security Architecture](docs/security.md)
- [Local Docker Deployment](docs/deployment/local-docker.md)
- [Getting Started Guide](docs/user-guides/getting-started.md)
