"""Detailed system health diagnostics: API, DB, Redis, scheduler, agent, providers & disk."""

from __future__ import annotations

import shutil
import time
from datetime import UTC, datetime
from typing import Literal

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.imports.freshness import refresh_company_freshness
from services.messaging.orchestrator import get_effective_send_mode
from shared.config import get_settings
from shared.db.models.core import ProviderCredential, SystemJob, SystemSetting
from shared.db.models.enums import ChannelType, SystemJobStatus
from shared.schemas.day6 import DetailedHealthComponentOut, DetailedHealthResponse, SystemJobOut


def collect_detailed_health(db: Session, *, company_id: int) -> DetailedHealthResponse:
    """Inspect all runtime subsystems without leaking credentials."""
    settings = get_settings()
    now = datetime.now(UTC)
    components: list[DetailedHealthComponentOut] = [
        DetailedHealthComponentOut(
            name="api",
            status="ok",
            detail="FastAPI service healthy",
            meta={"app_env": settings.app_env, "timezone": settings.app_timezone},
        )
    ]
    degraded = False
    unhealthy = False

    # 1. Database latency check
    t_db0 = time.monotonic()
    try:
        db.execute(text("SELECT 1"))
        db_ms = round((time.monotonic() - t_db0) * 1000.0, 2)
        components.append(
            DetailedHealthComponentOut(
                name="database",
                status="ok",
                detail=f"Connected ({db_ms} ms)",
                meta={"latency_ms": db_ms},
            )
        )
    except SQLAlchemyError as err:
        unhealthy = True
        components.append(
            DetailedHealthComponentOut(
                name="database",
                status="unavailable",
                detail=f"Database error: {err}",
            )
        )

    # 2. Redis check
    t_r0 = time.monotonic()
    try:
        r_client = Redis.from_url(
            settings.redis_url, socket_connect_timeout=1.0, socket_timeout=1.0
        )
        r_client.ping()
        r_ms = round((time.monotonic() - t_r0) * 1000.0, 2)
        components.append(
            DetailedHealthComponentOut(
                name="redis",
                status="ok",
                detail=f"Connected ({r_ms} ms)",
                meta={"latency_ms": r_ms},
            )
        )
    except RedisError as err:
        degraded = True
        components.append(
            DetailedHealthComponentOut(
                name="redis",
                status="unavailable",
                detail=f"Redis unavailable (fallback active): {err}",
            )
        )

    # 3. Sync Agent & Freshness (Stale-data alert)
    sys_setting: SystemSetting | None = None
    stale_alert = False
    jobs: list[SystemJob] = []
    creds: list[ProviderCredential] = []

    if unhealthy:
        components.append(
            DetailedHealthComponentOut(
                name="sync_agent",
                status="unavailable",
                detail="Skipped: database unavailable",
            )
        )
        components.append(
            DetailedHealthComponentOut(
                name="scheduler",
                status="unavailable",
                detail="Skipped: database unavailable",
            )
        )
    else:
        try:
            sys_setting = db.execute(
                select(SystemSetting).where(SystemSetting.company_id == company_id)
            ).scalar_one_or_none()
            freshness = refresh_company_freshness(db, company_id=company_id, now_utc=now)
            stale_alert = freshness.is_stale
            if stale_alert:
                degraded = True
            components.append(
                DetailedHealthComponentOut(
                    name="sync_agent",
                    status="warning" if stale_alert else "ok",
                    detail=(
                        f"Stale-data alert: {freshness.reason}"
                        if stale_alert
                        else "Sync agent data is fresh"
                    ),
                    meta={
                        "is_data_stale": freshness.is_stale,
                        "reason": freshness.reason,
                        "last_successful_import_at": (
                            freshness.last_successful_import_at.isoformat()
                            if freshness.last_successful_import_at
                            else None
                        ),
                        "last_agent_heartbeat_at": (
                            freshness.last_agent_heartbeat_at.isoformat()
                            if freshness.last_agent_heartbeat_at
                            else None
                        ),
                    },
                )
            )

            # 4. Scheduler & Pipeline SystemJobs
            jobs = list(
                db.execute(
                    select(SystemJob)
                    .where(SystemJob.company_id == company_id)
                    .order_by(SystemJob.last_run_at.desc(), SystemJob.id.desc())
                )
                .scalars()
                .all()
            )
            failed_jobs = [j for j in jobs if j.run_status == SystemJobStatus.FAILED]
            if failed_jobs:
                degraded = True
            components.append(
                DetailedHealthComponentOut(
                    name="scheduler",
                    status="warning" if failed_jobs else "ok",
                    detail=(
                        f"{len(failed_jobs)} job(s) failed recently"
                        if failed_jobs
                        else f"{len(jobs)} tracked job stage(s) healthy"
                    ),
                    meta={"tracked_jobs": len(jobs), "failed_jobs": len(failed_jobs)},
                )
            )

            creds = list(
                db.execute(
                    select(ProviderCredential).where(
                        ProviderCredential.company_id == company_id,
                        ProviderCredential.is_active.is_(True),
                    )
                )
                .scalars()
                .all()
            )
        except SQLAlchemyError as err:
            unhealthy = True
            components.append(
                DetailedHealthComponentOut(
                    name="sync_agent",
                    status="unavailable",
                    detail=f"Database error: {err}",
                )
            )
            components.append(
                DetailedHealthComponentOut(
                    name="scheduler",
                    status="unavailable",
                    detail=f"Database error: {err}",
                )
            )

    # 5. Providers readiness
    effective_mode = get_effective_send_mode(sys_setting)
    by_ch = {c.channel: c.provider_name for c in creds}
    for ch in (ChannelType.WHATSAPP, ChannelType.SMS, ChannelType.EMAIL):
        configured = by_ch.get(ch)
        if unhealthy:
            detail = "Skipped: database unavailable"
            st: Literal["ok", "warning", "unavailable"] = "unavailable"
        elif effective_mode.value != "live":
            detail = f"Safe {effective_mode.value} adapter active"
            st = "ok"
        elif configured:
            detail = f"Live provider '{configured}' configured"
            st = "ok"
        else:
            detail = "Live mode active without saved provider credentials"
            st = "warning"
            degraded = True
        components.append(
            DetailedHealthComponentOut(
                name=f"provider_{ch.value}",
                status=st,
                detail=detail,
                meta={"effective_mode": effective_mode.value, "configured_provider": configured},
            )
        )

    # 6. Disk space check
    usage = shutil.disk_usage(".")
    free_gb = round(usage.free / (1024**3), 2)
    total_gb = round(usage.total / (1024**3), 2)
    used_pct = round(((usage.total - usage.free) / usage.total) * 100.0, 1) if usage.total else 0.0
    disk_warn = used_pct >= 90.0 or free_gb < 1.0
    if disk_warn:
        degraded = True
    components.append(
        DetailedHealthComponentOut(
            name="disk",
            status="warning" if disk_warn else "ok",
            detail=f"{free_gb} GB free of {total_gb} GB ({used_pct}% used)",
            meta={"free_gb": free_gb, "total_gb": total_gb, "used_percent": used_pct},
        )
    )

    overall: Literal["ok", "degraded", "unhealthy"] = (
        "unhealthy" if unhealthy else ("degraded" if degraded else "ok")
    )
    return DetailedHealthResponse(
        overall_status=overall,
        checked_at=now,
        data_mode=sys_setting.data_mode.value if sys_setting else settings.data_mode,
        send_mode=effective_mode,
        stale_data_alert=stale_alert,
        components=components,
        recent_jobs=[SystemJobOut.model_validate(j) for j in jobs],
    )
