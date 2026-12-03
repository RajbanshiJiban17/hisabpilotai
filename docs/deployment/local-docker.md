# Local Docker Deployment (`docs/deployment/local-docker.md`)

## Prerequisites
- Docker Engine / Docker Desktop with Docker Compose v2
- `make` (or run `docker compose` commands directly on Windows PowerShell)

## Starting the Stack
```bash
cp .env.example .env
# Update secrets in .env before non-local use
docker compose up -d --build
docker compose exec -T api alembic upgrade head
docker compose exec -T api python -m scripts.seed_demo
```

## Health Checks
- Proxy -> API Health: `GET http://localhost/health`
- API Direct Health: `GET http://localhost:8000/health`
- Dashboard: `http://localhost` (or `http://localhost:3000`)

## Encrypted Backups & Restore
- Backup: `bash scripts/backup_mysql.sh` (creates AES-256-CBC GPG/OpenSSL encrypted dump in `./backups/`).
- Restore: `bash scripts/restore_mysql.sh backups/<filename>.sql.gz.enc`
