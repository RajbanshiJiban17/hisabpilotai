# Architecture & Engineering Decisions (`docs/decisions.md`)

All non-blocking engineering defaults and design choices are recorded here for auditability.

## DEC-001: MySQL 8.0 InnoDB (`utf8mb4_unicode_ci`) Adaptation
- **Context:** The proposal PDF referenced PostgreSQL, while the build specification fixes the database to MySQL 8.0 (InnoDB, `utf8mb4`).
- **Decision:** Use `BIGINT UNSIGNED AUTO_INCREMENT` primary keys for high-efficiency InnoDB clustered indexing, `DECIMAL(18,2)` for all monetary columns alongside explicit `currency CHAR(3) DEFAULT 'NPR'`, UTC `DATETIME(6)` timestamps, and `SELECT ... FOR UPDATE SKIP LOCKED` for worker notification claiming.
- **MySQL-specific uniqueness:** Because MySQL 8.0 does not support PostgreSQL filtered partial unique indexes (`WHERE ...`), uniqueness on active/non-null records is modeled explicitly (e.g. `idempotency_key` unique per `company_id`, `busy_voucher_key` unique per `company_id`, `busy_receipt_key` unique per `company_id`, and `active_slot` / version-numbered uniqueness on `policies` and `column_mappings`).

## DEC-002: Least-Privilege Database Users & Tamper-Evident `audit_events`
- **Context:** `audit_events` must be append-only and hash-chained, and the runtime app user must not be able to `DROP` tables or modify/delete audit history.
- **Decision:** Separate MySQL accounts:
  - `hisabpilot_migrator`: used exclusively by Alembic migrations and schema maintenance.
  - `hisabpilot_app`: granted `SELECT, INSERT, UPDATE, DELETE` on operational tables, but **only `SELECT, INSERT`** on `audit_events` (no `UPDATE`, `DELETE`, `DROP`, or `ALTER` privileges).
- **Hash chaining:** Each `audit_events` row computes `row_hash = SHA256(canonical_payload || prev_hash)` serialized per `company_id` via an `audit_chain_heads` / `SELECT ... FOR UPDATE` lock to prevent race forks under concurrent writes.

## DEC-003: Canonical RBAC Role Identifiers (PDF §2.2)
- **Context:** PDF §2.2 defines 5 business roles: Owner / Admin, Accounts Manager, Accounts Staff, Supervisor / Approver, Read-only Viewer.
- **Decision:** Store canonical enum codes in `users.role`:
  1. `owner_admin`
  2. `accounts_manager`
  3. `accounts_staff`
  4. `supervisor_approver`
  5. `readonly_viewer`
- **Default permission boundaries:**
  - `owner_admin`: full company configuration, users, policies, approvals, exceptions, reports, audit, go-live gate.
  - `accounts_manager`: imports, mappings, parties/contacts, invoices, payments/allocations, exceptions, reports. Cannot manage users/go-live/audit-admin.
  - `accounts_staff`: view operational lists (parties, invoices, due lists, imports, reports) and add permitted operational notes/contact updates; cannot approve reminders, alter policies, or manage users.
  - `supervisor_approver`: view approvals/exceptions/reminders/reports and approve/edit/reject/defer `ApprovalTask` items; cannot manage users, policies, or imports.
  - `readonly_viewer`: read-only access to dashboard KPIs, parties, invoices, reminders, and reports; denied all mutations (`403`) and denied raw audit/admin credentials.

## DEC-004: Auth Cookies, Refresh Token Rotation & CSRF
- **Context:** Short-lived access token in `httpOnly + Secure + SameSite=Strict` cookie, rotating refresh token stored hashed, plus CSRF protection.
- **Decision:**
  - Access JWT (`15m`, `hp_access` cookie) and Refresh token (`7d`, `hp_refresh` cookie, random 256-bit opaque token stored as SHA-256 hash in `refresh_tokens` with `family_id`).
  - Reusing a revoked refresh token revokes the entire token family (reuse detection).
  - Double-submit signed CSRF token (`hp_csrf` cookie readable by JS + `X-CSRF-Token` header required on all state-changing cookie-authenticated requests).
  - `COOKIE_SECURE` defaults to `false` in local HTTP dev (`http://localhost:3000`) and `true` in production TLS behind the reverse proxy (`https://...`).
  - `users.token_version` increments on deactivation, password change, or role change, immediately invalidating existing access tokens.

## DEC-005: Reverse Proxy & Same-Origin Cookie Routing
- **Context:** Next.js dashboard and FastAPI API run as separate containers in Docker Compose.
- **Decision:** Route `/api/*` and `/docs` / `/health` through the reverse proxy (Caddy in production/TLS, or Nginx/Caddy HTTP+HTTPS) on the same origin as the dashboard so `SameSite=Strict` cookies work reliably without cross-site cookie rejection.

## DEC-006: BUSY Default Column Mappings Marked `ASSUMED`
- **Context:** No real BUSY sample export is available yet.
- **Decision:** All default `column_mappings` rows seeded or referenced in Day 1+ are tagged `is_assumed_default = true` and labeled `ASSUMED - verify with real export` in schemas, seed data, and UI.
