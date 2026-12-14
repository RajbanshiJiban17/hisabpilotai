# Troubleshooting Guide (`docs/operations/troubleshooting.md`)

Common issues and verified resolutions for office LAN and Windows/Linux deployments.

| Symptom | Root Cause | Resolution |
|---|---|---|
| Browser hangs or refuses `http://localhost:3000` on Windows | Next.js bound only IPv4 `127.0.0.1` while Chrome resolves `localhost` to IPv6 `::1` | Set `HOSTNAME=::` (`node server.js`) or access via Caddy `https://localhost` (`docker-compose.prod.yml`) |
| Stale-data banner blocks sending | Last BUSY export exceeded freshness threshold (`stale_after_hours`) or Sync Agent stopped | Check Windows service `HisabPilotSyncAgent` / Linux `systemctl status hisabpilot-sync-agent`, verify BUSY export file name contains `party`/`invoice`/`receipt`, or upload manually in `/imports` |
| No real WhatsApp / SMS / Email leaving system | `SEND_MODE` in `.env` or company settings is `dry_run`/`sandbox`, queue is paused, or Go-Live §16.1 not approved | Open **Notifications -> Delivery Diagnostics** to inspect exact blocker codes (`SEND_MODE_NOT_LIVE`, `GO_LIVE_PENDING`, `QUEUE_PAUSED`, `MISSING_PROVIDER`), approve Go-Live in `/users`, unpause queue, and test via **Send Direct Test Message** |
| Startup error: `Production deployment rejected insecure default` | `APP_ENV=production` with placeholder keys in `.env` or `COOKIE_SECURE=false` | Generate real random hex secrets for `JWT_SECRET_KEY`, `CSRF_SECRET_KEY`, `WEBHOOK_HMAC_SECRET`, Fernet `CREDENTIAL_ENCRYPTION_KEY`, and set `COOKIE_SECURE=true` |
| `/api/v1/...` returns `403 Missing or invalid CSRF token` | Cookie session missing `X-CSRF-Token` header or mismatched `CORS_ORIGINS` / origin proxy | Ensure requests hit the single Caddy proxy origin (`https://localhost`), not mixed ports, and verify `CORS_ORIGINS` matches exact browser URL |
| MySQL `INSERT/UPDATE` fails after migration | Missing least-privilege grants for `hisabpilot_app` on new tables | Run `python -m scripts.apply_mysql_grants` (or `make migrate`) |
| Browser warning on self-signed HTTPS on LAN | Office clients do not yet trust Caddy internal Root CA | Export `infra/proxy/certs/ca.crt` (or Caddy's `root.crt`) and install in Windows *Trusted Root Certification Authorities* |
| AI draft or Copilot falls back to template | LLM key unset (`AI_ENABLED=false`), timeout, or AI output failed factual validator | Expected fail-safe behavior! Fixed EN/NE templates and deterministic SQL Copilot continue working with 0 downtime |
| Browser still shows old UI after dashboard rebuild | Cached static Next.js JS chunks (`s-maxage=31536000`) | Press **`Ctrl + Shift + R`** (hard refresh) in the open browser tab |
