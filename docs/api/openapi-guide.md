# API & OpenAPI Guide (`docs/api/openapi-guide.md`)

HisabPilot AI exposes a typed REST API powered by FastAPI with interactive OpenAPI v3.1 documentation.

---

## 1. Interactive & Machine-Readable Endpoints

- **Live Swagger UI (Development):** `http://localhost:8000/docs` (behind proxy: `https://localhost/api/docs` when enabled in dev).
- **Live OpenAPI JSON Schema:** `GET /openapi.json` (`http://localhost:8000/openapi.json` or `https://localhost/openapi.json`).
- **Offline Handover Snapshot:** Saved at [docs/api/openapi.json](openapi.json) for version `0.1.0`.

---

## 2. Authentication, CSRF & Signing Conventions

| Channel | Mechanism | Details |
|---|---|---|
| **Browser UI / Staff Sessions** | `httpOnly` `SameSite=Strict` cookies (`hp_access`, `hp_refresh`) + `X-CSRF-Token` | Obtain via `POST /api/v1/auth/login`. Every `POST/PATCH/PUT/DELETE` requires header `X-CSRF-Token` matching cookie `hp_csrf`. |
| **Local Sync Agent** | HMAC-SHA256 headers | `X-Agent-Key-Id`, `X-Agent-Timestamp` (epoch seconds), `X-Agent-Signature` on `/api/v1/imports/agent/*`. |
| **Provider Delivery Webhooks** | HMAC signature verification | `/api/v1/webhooks/delivery/{channel}` validates provider signature before updating notification delivery status. |

---

## 3. Core API Endpoint Groups (Proposal §14.2)

- **Health & Monitoring:** `GET /health`, `GET /api/v1/health/detailed`
- **Auth & Users:** `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `/api/v1/users`
- **Company, Modes & §16.1 Go-Live:** `/api/v1/companies/current`, `/api/v1/companies/current/settings`, `/api/v1/companies/current/admin-overview`, `POST /api/v1/companies/current/go-live`
- **Imports & Mappings:** `/api/v1/imports/upload`, `/api/v1/imports/mappings`, `/api/v1/imports/jobs`, `/api/v1/imports/agent/upload`
- **Receivables:** `/api/v1/parties`, `/api/v1/invoices`, `/api/v1/payments`, `/api/v1/payments/reconcile`
- **Policies & Approvals:** `/api/v1/policies`, `/api/v1/policies/{id}/simulate`, `/api/v1/approvals`
- **Messaging & Diagnostics:** `/api/v1/notifications`, `/api/v1/notifications/diagnose`, `/api/v1/notifications/test-send`, `/api/v1/notifications/sandbox`
- **Exceptions, Reports & Audit:** `/api/v1/exceptions`, `/api/v1/reports/{report_type}/export?format=csv|xlsx|pdf`, `/api/v1/audit/events`, `/api/v1/audit/verify`
- **AI Copilot:** `POST /api/v1/assistant/chat`, `POST /api/v1/assistant/action`
