# Security Architecture & Hardening Guide (`docs/security.md`)

HisabPilot AI is built against OWASP ASVS Level 2 controls for financial receivables and customer communication systems.

---

## 1. Authentication & Session Security
- **Password Hashing:** `argon2id` (`argon2-cffi`), enforcing >= 12 characters with uppercase, lowercase, digit, and symbol complexity checks.
- **Token Architecture:**
  - Short-lived JWT access token (`15m`) stored in `httpOnly`, `SameSite=Strict`, `Secure` (in production TLS) cookie `hp_access`.
  - Rotating opaque refresh token (`7d`) stored in `httpOnly`, `SameSite=Strict` cookie `hp_refresh`; stored hashed (SHA-256) in MySQL `refresh_tokens` with `family_id`.
  - **Reuse Detection:** Presenting an already-rotated/revoked refresh token immediately revokes the entire token family and writes a `security.refresh_reuse` audit event.
- **CSRF Protection:** Double-submit HMAC-signed CSRF token (`hp_csrf` verified against `X-CSRF-Token`) required on all state-changing cookie-authenticated endpoints, plus `Origin` / `Referer` validation.
- **Rate Limiting & Lockout:** Redis-backed per-IP and per-email rate limit on `/api/v1/auth/login` (`10/min`) and account lockout (`5` failures -> `15 min` lockout).
- **Session Invalidation:** Updating user role or deactivation increments `users.token_version`, invalidating existing JWTs immediately.

---

## 2. Role-Based Access Control (RBAC) & Tenant Isolation
Every route validates server-side `Permission` grants across the 5 Proposal §2.2 roles:

| Capability | `owner_admin` | `accounts_manager` | `accounts_staff` | `supervisor_approver` | `readonly_viewer` |
|---|---|---|---|---|---|
| Dashboard KPIs & Reports View | Yes | Yes | Yes | Yes | Yes |
| Export CSV / XLSX / PDF Reports | Yes | Yes | Yes | No | No |
| Upload Imports & Resolve Exceptions | Yes | Yes | Operational notes | No | No |
| Edit Policies & Templates | Yes | Yes | No | No | No |
| Approve / Edit / Reject / Defer Reminders | Yes | No | No | Yes | No |
| Manage Users, Masked Secrets & Go-Live §16.1 | Yes | No | No | No | No |

- Every tenant entity carries `company_id`; all queries scope strictly by `current_user.company_id`.
- Unauthorized access returns `403 Forbidden` and appends `security.access_denied` to `audit_events`.

---

## 3. Input, File, SSRF & Export Hardening
- **Upload Abuse Protection:** Max size enforcement (`413`), magic-byte MIME verification, CSV/XLSX zip-entry path-traversal & XXE rejection, and Excel/CSV formula-injection escaping (`=`, `+`, `-`, `@`, `\t`, `\r`) across every export.
- **SSRF & CRLF Protection (`shared/security/ssrf.py`):** Outbound SMTP, SMS, WhatsApp, LLM, and alert-webhook hosts/URLs block loopback, RFC-1918 private IPs, link-local / cloud metadata IPs (`169.254.169.254`), non-HTTP(S) schemes, redirects (`follow_redirects=False`), and CRLF header sequences.
- **Sync Agent Authentication:** HMAC-SHA256 signature (`X-Agent-Key-Id`, `X-Agent-Timestamp`, `X-Agent-Signature`) with ±5 minute anti-replay window.

---

## 4. Cryptography, Least-Privilege DB & Container Security
- **Encryption at Rest:** Provider API keys and Sync Agent HMAC secrets are Fernet-encrypted (`CREDENTIAL_ENCRYPTION_KEY`); database backups use gzip + OpenSSL AES-256-CBC (PBKDF2) + SHA-256 checksums.
- **Least-Privilege MySQL Grants:** Runtime backend (`hisabpilot_app`) cannot `DROP`, `ALTER`, or `UPDATE`/`DELETE` `audit_events` rows (`scripts/apply_mysql_grants.py`).
- **Tamper-Evident Audit Chain:** Every `audit_events` row computes `row_hash = SHA256(canonical_json(row) + prev_hash)`; integrity verifiable via `/api/v1/audit/verify`.
- **Fail-Closed Production Config (`shared/config.py`):** Refuses startup if `APP_ENV=production` still uses placeholder secrets or `COOKIE_SECURE=false`.
- **Non-Root Containers (`docker-compose.prod.yml`):** Non-root users (`appuser`, `nextjs`, `mysql`, `redis`), `no-new-privileges:true`, read-only root filesystems on app containers, resource caps (`mem_limit`/`cpus`/`pids_limit`), internal-only DB/Redis network, and firewall guidance restricting ports `80`/`443` to office LAN CIDRs.
