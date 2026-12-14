"""Health check endpoints for MySQL, Redis, and service readiness."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from apps.api.deps import require_permission
from services.reporting.health import collect_detailed_health
from shared.config import get_settings
from shared.db.models.core import User
from shared.db.session import get_db
from shared.schemas.day6 import DetailedHealthResponse
from shared.security.rbac import Permission

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    settings = get_settings()
    db_ok = False
    redis_ok = False

    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except SQLAlchemyError:
        db_ok = False

    try:
        client = Redis.from_url(settings.redis_url, socket_connect_timeout=1.0, socket_timeout=1.0)
        redis_ok = client.ping()
    except RedisError:
        redis_ok = False

    if not db_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )

    return {
        "status": "ok" if redis_ok else "degraded",
        "version": settings.app_version,
        "database": "ok",
        "redis": "ok" if redis_ok else "unavailable",
        "data_mode": settings.data_mode,
        "send_mode": settings.send_mode,
    }


@router.get("/api/v1/health/detailed", response_model=DetailedHealthResponse)
def detailed_health_check(
    current_user: Annotated[User, Depends(require_permission(Permission.DASHBOARD_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> DetailedHealthResponse:
    """Comprehensive API, DB, Redis, scheduler, sync agent, provider, & disk health report."""
    return collect_detailed_health(db, company_id=current_user.company_id)
