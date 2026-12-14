# Production Deployment Guide — Windows & Linux Office Server

**Target Time:** Fresh machine installation to running demo company (`SEND_MODE=dry_run`) in **under 60 minutes**.

---

## 1. Fresh-Machine Prerequisites (Minutes 0–10)

### Hardware & OS
- **OS:** Ubuntu 22.04/24.04 LTS, Debian 12, RHEL/Rocky 9, or Windows Server 2022 / Windows 11 Pro (WSL2 backend for Docker Desktop).
- **Minimum Specs:** 4 vCPU, 8 GB RAM, 40 GB SSD free space.
- **Software:** Git, Docker Engine + Docker Compose v2 (`docker compose version`), OpenSSL (`openssl version`).

### Required Ports
- **LAN / Office Server:** Inbound TCP `443` (HTTPS) and `80` (HTTP redirect / local check) **only from Office LAN CIDR**.
- MySQL (`3306`), Redis (`6379`), FastAPI (`8000`), and Next.js (`3000`) are **never published externally** in `docker-compose.prod.yml`.

---

## 2. Firewall Configuration (Minutes 10–15)

### Linux (`ufw` — Ubuntu/Debian)
```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 192.168.0.0/16 to any port 443 proto tcp comment "HisabPilot HTTPS LAN"
sudo ufw allow from 192.168.0.0/16 to any port 80 proto tcp comment "HisabPilot HTTP LAN"
sudo ufw enable
```

### Linux (`firewalld` — RHEL/Rocky)
```bash
sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="192.168.0.0/16" port protocol="tcp" port="443" accept'
sudo firewall-cmd --reload
```

### Windows Server (Administrator PowerShell)
```powershell
New-NetFirewallRule -DisplayName "HisabPilot HTTPS LAN" -Direction Inbound -Protocol TCP -LocalPort 443 -RemoteAddress LocalSubnet -Action Allow
New-NetFirewallRule -DisplayName "HisabPilot Block External DB" -Direction Inbound -Protocol TCP -LocalPort 3306,3307,6379,6380 -Action Block
```

---

## 3. Configure Environment & Strong Secrets (Minutes 15–25)

```bash
git clone <repo-url> hisabpilot-ai && cd hisabpilot-ai
cp .env.example .env
```

Generate cryptographically strong secrets (`openssl rand -hex 32` and Python Fernet key):

```bash
python3 -c 'import secrets, base64, os; print("JWT_SECRET_KEY=" + secrets.token_hex(32)); print("CSRF_SECRET_KEY=" + secrets.token_hex(32)); print("WEBHOOK_HMAC_SECRET=" + secrets.token_hex(32)); print("CREDENTIAL_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(os.urandom(32)).decode())'
```

Set the mandatory production keys in `.env`:
- `APP_ENV=production`
- `COOKIE_SECURE=true`
- `DATA_MODE=demo` and `SEND_MODE=dry_run` *(safe initial rollout!)*
- `MYSQL_ROOT_PASSWORD`, `MYSQL_APP_PASSWORD`, `MYSQL_MIGRATION_PASSWORD` (unique strong passwords)
- `BACKUP_ENCRYPTION_PASSPHRASE` (store offline in password manager too!)
- `CORS_ORIGINS=https://hisabpilot.local` (exact URL users open)
- `SITE_ADDRESS=https://hisabpilot.local` (or public domain `https://receivables.company.com`)

> `shared/config.py` fails closed at startup if `APP_ENV=production` has any `dev-only-` / `CHANGE_ME` placeholder or `COOKIE_SECURE=false`.

---

## 4. TLS Certificates (Minutes 25–30)

### Mode A: Office LAN (Internal CA / Self-Signed)
1. Leave `TLS_MODE=internal` in `.env` (`infra/proxy/Caddyfile.prod` automatically creates a local Root CA).
2. Or mint an explicit office Root CA + SAN certificate:
   - Linux: `bash infra/proxy/generate_lan_tls.sh 192.168.1.50`
   - Windows: `.\infra\proxy\generate_lan_tls.ps1 -LanHost hisabpilot.local`
3. Distribute `ca.crt` to office browsers (`certmgr.msc` -> Trusted Root CAs on Windows).

### Mode B: Public Domain (Let's Encrypt Automatic HTTPS)
1. Point DNS `A` record (`app.yourcompany.com`) to the server and allow ports `80` and `443`.
2. Set in `.env`:
   ```ini
   SITE_ADDRESS=app.yourcompany.com
   ACME_EMAIL=it-admin@yourcompany.com
   TLS_MODE=it-admin@yourcompany.com
   ```
   *(Caddy obtains and renews Let's Encrypt certificates automatically when `TLS_MODE` is an ACME email instead of `internal`.)*

---

## 5. Build, Migrate, Seed & Verify `dry_run` (Minutes 30–50)

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec -T api alembic upgrade head
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.apply_mysql_grants
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.seed_demo
```

Verify health & `dry_run` mode:
```bash
curl -k https://localhost/health
# Expected: {"status":"ok","version":"0.1.0","database":"ok","redis":"ok","data_mode":"demo","send_mode":"dry_run"}
```

Log in at `https://localhost/login` as `owner@himalayan.example.com` (`Owner@Hisab2026!` — change immediately!).

---

## 6. Container Hardening, Resource Limits & Log Rotation

`docker-compose.prod.yml` enforces on every container:
- **Non-root execution:** `appuser` (`api`, `worker`, `beat`), `nextjs` (`dashboard`), `mysql`, `redis`, `999:999` (`backup`), plus `no-new-privileges:true` and read-only root filesystems (`api`, `worker`, `beat`, `dashboard`) with bounded `tmpfs`.
- **Resource caps:** `mem_limit`, `cpus`, and `pids_limit` on all 8 services so a spike cannot exhaust office server RAM.
- **Log rotation:** `json-file` driver capped at `10m` × `5` rotated compressed files per service.

---

## 7. Automated Daily Encrypted Backups & Monitoring Alerts (Minutes 50–60)

- **Built-in container backup:** The `backup` service in `docker-compose.prod.yml` writes `./backups/hisabpilot_<UTC>.sql.gz.enc` + `.sha256` every 24h and prunes archives older than `BACKUP_RETENTION_DAYS` (default `30`).
- **Host-level schedule (optional redundancy):**
  - Linux systemd timer: copy `infra/systemd/hisabpilot-backup.{service,timer}` to `/etc/systemd/system/` and run `systemctl enable --now hisabpilot-backup.timer`.
  - Windows Task Scheduler: run `.\scripts\install_backup_schedule.ps1 -RepoRoot "C:\hisabpilot-ai"`.
- **Monitoring & Alerting:**
  - `GET /health` reports `database`, `redis`, `version`, `data_mode`, `send_mode`.
  - `GET /api/v1/health/detailed` inspects API, DB, Redis, Sync Agent (`stale_data_alert`), Scheduler (`failed_job_alert`), Providers, Disk space, and structured `alerts[]`.
  - Celery Beat runs `monitor_operational_health` every 15 minutes to open/deduplicate `STALE_DATA` exceptions, log `monitoring.failed_job_alert` audit events, and optionally POST to `OPS_ALERT_WEBHOOK_URL`.
