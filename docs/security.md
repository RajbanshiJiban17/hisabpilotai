# Security Architecture (`docs/security.md`)

HisabPilot AI is built with an OWASP ASVS Level 2 mindset for financial and customer communication data.

## 1. Authentication & Session Security
- **Password hashing:** `argon2id` via `argon2-cffi` (enforced password length >= 12 chars with uppercase, lowercase, digit, and symbol complexity checks).
- **Access & Refresh Tokens:**
  - Short-lived JWT access token (`15m`) stored in `httpOnly`, `SameSite=Strict` (`Secure` in production TLS) cookie `hp_access`.
  - Rotating opaque refresh token (`7d`) stored in `httpOnly`, `SameSite=Strict` cookie `hp_refresh`; persisted in MySQL (`refresh_tokens`) as a SHA-256 hash with `family_id`.
  - **Reuse detection:** Presenting an already-rotated/revoked refresh token immediately revokes the entire token family and records a security audit event.
- **CSRF Protection:** Double-submit HMAC-signed CSRF cookie (`hp_csrf`) verified against the `X-CSRF-Token` request header on every state-changing cookie-authenticated endpoint.
- **Brute-force & Rate Limiting:** Redis-backed per-IP + per-email rate limit on `/api/v1/auth/login` and per-account lockout (`LOGIN_LOCKOUT_THRESHOLD=5`, `LOGIN_LOCKOUT_MINUTES=15`).
- **Forced Logout:** Incrementing `users.token_version` on deactivation, role change, or password reset invalidates all active JWTs and revokes refresh tokens.

## 2. Authorization (RBAC) & Multi-Tenant Isolation
- Server-side RBAC enforced via FastAPI dependencies (`require_permission(...)` / `require_roles(...)`) across all 5 roles:
  `owner_admin`, `accounts_manager`, `accounts_staff`, `supervisor_approver`, `readonly_viewer`.
- Every unauthorized action returns `403 Forbidden` and appends a `security.access_denied` event to `audit_events`.
- Every tenant-owned table includes `company_id`, and all queries scope strictly by the authenticated user's `company_id`.

## 3. Tamper-Evident Audit Trail
- `audit_events` rows are append-only: the runtime MySQL user (`hisabpilot_app`) holds only `SELECT, INSERT` privileges on `audit_events` (no `UPDATE`, `DELETE`, `DROP`, `ALTER`).
- Every row stores `prev_hash` and `row_hash = SHA256(canonical_json(row) + prev_hash)`, serialized per `company_id`. Verification endpoint `/api/v1/audit/verify` recomputes and validates the entire chain.

## 4. Secrets, Encryption & Logging
- Provider secrets and Sync Agent HMAC secrets are encrypted at rest with Fernet (`CREDENTIAL_ENCRYPTION_KEY`).
- Structured JSON logs (`structlog`) include a per-request `X-Request-ID` and automatically redact passwords, tokens, cookies, API keys, secrets, and sensitive phone/email PII.

## 5. HTTP Security Headers & Transport
- Reverse proxy + FastAPI middleware enforce `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Content-Security-Policy`, and `Strict-Transport-Security` (when HTTPS).
- Strict CORS origin allowlist (`CORS_ORIGINS`).
