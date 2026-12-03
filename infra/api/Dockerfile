FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    default-mysql-client \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY apps/api ./apps/api
COPY apps/worker ./apps/worker
COPY apps/sync-agent ./apps/sync-agent
COPY services ./services
COPY shared ./shared
COPY migrations ./migrations
COPY alembic.ini ./
COPY scripts ./scripts
COPY tools ./tools
COPY tests ./tests

RUN pip install --upgrade pip && pip install -e ".[dev]"

RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser \
    && mkdir -p /app/exports/incoming /app/exports/archive /app/exports/demo \
    && chown -R appuser:appgroup /app

USER appuser

EXPOSE 8000

CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
