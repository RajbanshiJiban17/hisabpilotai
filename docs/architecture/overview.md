# Architecture Overview (`docs/architecture/overview.md`)

## System Components
1. **Reverse Proxy (`infra/proxy/Caddyfile`)**: Single origin entry point routing `/` to Next.js Dashboard and `/api/*` + `/health` to FastAPI API so `SameSite=Strict` cookies stay first-party.
2. **FastAPI Backend (`apps/api`)**: REST API, authentication, RBAC, audit logging, import intake, policy/receivables/reporting endpoints.
3. **Celery Worker & Beat (`apps/worker`)**: Asynchronous queue execution using MySQL 8 `SELECT ... FOR UPDATE SKIP LOCKED` and scheduled daily jobs.
4. **Local Sync Agent (`apps/sync-agent`)**: Watches designated BUSY export folders (`watchdog`) and uploads validated exports with per-installation `X-Agent-Key-Id` + `X-Agent-Signature` (HMAC-SHA256).
5. **Domain Services (`services/*`)**:
   - `imports`: Read-only Excel/CSV parsing (`Decimal` only), mapping, validation, quarantine.
   - `receivables`: Party/invoice/payment reconciliation, allocations, ageing buckets (`Asia/Kathmandu`).
   - `policy`: Deterministic pure evaluator implementing PDF §5.3 decision sequence.
   - `messaging`: Channel adapters (Mock/Sandbox, WhatsApp, SMS, Email) and idempotent delivery tracking.
   - `ai_assistant`: Grounded template assistant with strict factual validator and fixed-template fallback.
   - `reporting`: KPI aggregation, formula-safe CSV/XLSX, and Noto Sans Devanagari PDF exports.
6. **MySQL 8.0 (`InnoDB`, `utf8mb4_unicode_ci`) & Redis 7**: Transactional persistence (`DECIMAL(18,2)`, UTC timestamps) and Celery broker/rate-limiting store.
7. **Next.js 14 Dashboard (`apps/dashboard`)**: TypeScript strict UI with TanStack Query, `next-intl` (`en`/`ne`), Light/Dark themes, and role-aware navigation.
