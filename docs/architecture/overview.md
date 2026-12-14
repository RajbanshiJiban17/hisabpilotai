# Architecture Overview (`docs/architecture/overview.md`)

HisabPilot AI uses a local-first architecture designed to run reliably on an office Windows or Linux server with full LAN isolation, deterministic accounting calculations (`Decimal(18,2)`), and zero write-back to BUSY Desktop.

---

## 1. Visual System Architecture

```mermaid
flowchart TB
    BUSY["BUSY Desktop\n(Authoritative System of Record)"] -->|"Read-only CSV / XLSX Export"| Folder["Designated Export Folder\n(NTFS / POSIX Restricted)"]
    Folder -->|"watchdog + 02:00 Schedule"| Agent["Local Sync Agent\n(Windows Service / Linux systemd)"]
    Agent -->|"HTTPS + HMAC-SHA256"| Proxy["Caddy Reverse Proxy\n(:80 / :443 TLS + HSTS + CSP)"]
    Browser["Owner & Staff Browsers\n(LAN / Authorized VPN)"] -->|"HTTPS + SameSite=Strict Cookies"| Proxy

    subgraph InternalNetwork["Isolated Docker Internal Network"]
        Proxy -->|"/"| Web["Next.js 14 Dashboard (:3000)\nNon-root user: nextjs"]
        Proxy -->|"/api/* /health"| API["FastAPI Backend (:8000)\nNon-root user: appuser"]
        API --> DB["MySQL 8.0 InnoDB utf8mb4\nLeast-Privilege appuser"]
        API --> Redis["Redis 7\nBroker & Rate Limiter"]
        Worker["Celery Worker\nSKIP LOCKED Queue"] --> DB
        Worker --> Redis
        Beat["Celery Beat\n02:35 Daily Pipeline & 15m Alerts"] --> Redis
        Backup["Backup Scheduler\nDaily AES-256-CBC + SHA-256"] --> DB
    end

    Worker -->|"Outbox Adapters (Strict Grounding)"| Channels["Mock Sandbox / SMTP Email /\nWhatsApp Cloud / Nepal SMS"]
```

---

## 2. Core Components

1. **Reverse Proxy (`infra/proxy/Caddyfile.prod`)**:
   - Terminates TLS (internal office CA/self-signed via `TLS_MODE=internal` or public Let's Encrypt ACME).
   - Routes `/` to Next.js Dashboard (`dashboard:3000`) and `/api/*`, `/health`, `/openapi.json` to FastAPI (`api:8000`) on a single origin so `SameSite=Strict` HTTP-only cookies work reliably.
   - Applies HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, CSP, 25 MB request body limit, and JSON access logging.
2. **Local Sync Agent (`apps/sync-agent/agent.py`)**:
   - Reads designated export folders (`party`, `contact`, `invoice`, `receipt`, `adjustment`) in strict read-only order.
   - Computes SHA-256 file digests, deduplicates unchanged exports, recovers missed 02:00 `Asia/Kathmandu` runs on wake/restart, and signs every API upload with `X-Agent-Key-Id`, `X-Agent-Timestamp`, and `X-Agent-Signature` (HMAC-SHA256).
3. **FastAPI Backend (`apps/api`)**:
   - Handles Argon2id authentication, JWT + rotating opaque refresh tokens with reuse detection, CSRF validation, 5-role RBAC enforcement, SSRF-guarded external HTTP calls, and tamper-evident SHA-256 hash-chained `audit_events`.
4. **Domain Services (`services/*`)**:
   - `imports`: Formula-safe CSV/XLSX parsing, XXE/zip-bomb protection, versioned column mapping, invalid-row quarantine, freshness & stale-data detection.
   - `receivables`: Normalized parties/contacts, exact/FIFO payment allocations, unapplied receipts, credit/debit adjustments, immutable `DECIMAL(18,2)` balances.
   - `policy`: Deterministic pure policy evaluator implementing PDF §5.3 decision order (`eligible`, `blocked`, `scheduled`, `approval_required`), simulator, and version history/rollback.
   - `messaging`: Template renderer (`EN`/`NE`), orchestrator with MySQL `SKIP LOCKED` claiming, consolidation per party, exponential backoff, dead-letter queue, double-checks at send time, and provider-verified webhooks (`sent`, `delivered`, `failed`, `unknown`).
   - `ai_assistant`: Strictly grounded draft assistant with regex/numeric fact validation + approved template fallback, plus zero-hallucination EN/NE SQL Copilot (`/api/v1/assistant/chat`).
   - `reporting`: Owner KPIs, 11-stage daily pipeline, daily owner summary, detailed health & alert evaluator, formula-safe CSV/XLSX & Devanagari-safe PDF exports.
5. **MySQL 8.0 (`InnoDB`, `utf8mb4_unicode_ci`) & Redis 7**:
   - Runtime backend connects as `hisabpilot_app` (`SELECT, INSERT, UPDATE` only on `audit_events` restricted to `SELECT, INSERT`); Alembic migrations run under `hisabpilot_migrator`.
   - Redis provides Celery brokering, Beat scheduling locks, and per-IP/per-account rate limiting (gracefully degrading if temporarily unreachable).
6. **Next.js 14 Dashboard (`apps/dashboard`)**:
   - Strict TypeScript UI with Light/Dark Khata design system, EN/NE bilingual switch, compact EN/NE AI Copilot widget, Owner KPIs, Import/Policy/Approvals/Reports/Admin operational workspaces, and PDF §16.1 Go-Live gate.

---

## 3. Data & Operational Pipeline Flow

Every daily cycle (`services/pipeline/daily_pipeline.py`) records per-stage `SystemJob` statuses:
`import` -> `validate` -> `reconcile` -> `calculate` -> `policy` -> `prepare` -> `approval` -> `queue` -> `send` -> `track` -> `report`.

If any import is missing or expired (`is_data_stale=true`), reminders pause automatically (`STALE_DATA` / `STALE_DATA_AT_SEND`) and the 15-minute monitoring job raises a deduplicated `STALE_DATA` exception + audit alert.
