.PHONY: help up down build logs ps migrate rollback seed test lint typecheck security-scan backup restore

COMPOSE := docker compose

help:
	@echo "HisabPilot AI - Common targets:"
	@echo "  make up            - Build and start all services (mysql, redis, api, worker, beat, dashboard, proxy)"
	@echo "  make down          - Stop all services"
	@echo "  make ps            - Show service health status"
	@echo "  make migrate       - Run Alembic migrations (upgrade head)"
	@echo "  make rollback      - Rollback last Alembic migration (downgrade -1)"
	@echo "  make seed          - Seed demo company and 5 RBAC users"
	@echo "  make test          - Run pytest suite inside api container"
	@echo "  make lint          - Run ruff and frontend eslint"
	@echo "  make typecheck     - Run mypy --strict and tsc --noEmit"
	@echo "  make security-scan - Run bandit and pip-audit"

up:
	@test -f .env || cp .env.example .env
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

build:
	$(COMPOSE) build

logs:
	$(COMPOSE) logs -f --tail=100

ps:
	$(COMPOSE) ps

migrate:
	$(COMPOSE) exec -T api alembic upgrade head
	$(COMPOSE) exec -T api python -m scripts.apply_mysql_grants

rollback:
	$(COMPOSE) exec -T api alembic downgrade -1

seed:
	$(COMPOSE) exec -T api python -m scripts.seed_demo

test:
	$(COMPOSE) exec -T api pytest --cov=apps --cov=services --cov=shared --cov-report=term-missing

lint:
	$(COMPOSE) exec -T api ruff check .
	$(COMPOSE) exec -T dashboard npm run lint

typecheck:
	$(COMPOSE) exec -T api mypy --strict apps/api apps/worker apps/sync-agent/agent.py services shared scripts
	$(COMPOSE) exec -T dashboard npx tsc --noEmit

security-scan:
	$(COMPOSE) exec -T api bandit -c pyproject.toml -r apps/api apps/worker apps/sync-agent services shared
	$(COMPOSE) exec -T api pip-audit

backup:
	bash scripts/backup_mysql.sh

restore:
	bash scripts/restore_mysql.sh $(FILE)
