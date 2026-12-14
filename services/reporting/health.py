"""Detailed system health diagnostics: API, DB, Redis, scheduler, agent, providers & disk."""

from __future__ import annotations

import shutil
import time
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from services.imports.freshness import refresh_company_freshness
from services.messaging.orchestrator import get_effective_send_mode
from shared.config import get_settings
from shared.db.models.core import AuditEvent, ProviderCredential, SystemJob, SystemSetting
from shared.db.models.enums import (
    ChannelType,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    NotificationStatus,
    SystemJobStatus,
)
from shared.db.models.notifications import ExceptionRecord, Notification
from shared.schemas.day6 import (
    DetailedHealthComponentOut,
    DetailedHealthResponse,
    OperationalAlertOut,
    SystemJobOut,
)
from shared.security.audit import AuditService
from shared.security.logging import get_logger
from shared.security.ssrf import validate_external_url

logger = get_logger("hisabpilot.monitoring")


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

    alerts: list[OperationalAlertOut] = []
    failed_job_alert = False

    if unhealthy:
        alerts.append(
            OperationalAlertOut(
                code="DATABASE_UNAVAILABLE",
                severity="critical",
                title="Database connectivity failure",
                detail="Primary MySQL database failed health query.",
                triggered_at=now,
            )
        )
    if stale_alert:
        alerts.append(
            OperationalAlertOut(
                code="STALE_DATA_ALERT",
                severity="warning",
                title="BUSY export stale-data guard active",
                detail=next(
                    (c.detail for c in components if c.name == "sync_agent"), "Data is stale"
                ),
                triggered_at=now,
            )
        )
    failed_list = [j for j in jobs if j.run_status == SystemJobStatus.FAILED]
    if failed_list:
        failed_job_alert = True
        alerts.append(
            OperationalAlertOut(
                code="FAILED_JOB_ALERT",
                severity="critical",
                title=f"{len(failed_list)} scheduled job(s) failed",
                detail=", ".join(
                    f"{j.job_type}: {j.last_error or 'error'}" for j in failed_list[:3]
                ),
                triggered_at=now,
            )
        )
    if disk_warn:
        alerts.append(
            OperationalAlertOut(
                code="DISK_PRESSURE_ALERT",
                severity="warning",
                title="Low server disk space",
                detail=f"{free_gb} GB free ({used_pct}% used)",
                triggered_at=now,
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
        failed_job_alert=failed_job_alert,
        alerts=alerts,
        components=components,
        recent_jobs=[SystemJobOut.model_validate(j) for j in jobs],
    )


def evaluate_and_emit_operational_alerts(
    db: Session,
    *,
    company_id: int,
    now_utc: datetime | None = None,
) -> list[OperationalAlertOut]:
    """Raise deduplicated exceptions, audit events, & webhook alerts on stale/failed jobs."""
    now = now_utc or datetime.now(UTC)
    report = collect_detailed_health(db, company_id=company_id)

    # Auto-resolve STALE_DATA exceptions when sync freshness recovers
    open_stale = list(
        db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.exception_type == ExceptionType.STALE_DATA,
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        )
        .scalars()
        .all()
    )
    if not report.stale_data_alert:
        for exc_row in open_stale:
            exc_row.status = ExceptionStatus.RESOLVED
            exc_row.resolved_at = now
            exc_row.resolution_notes = "Automatically resolved after fresh BUSY sync."
    elif not open_stale:
        stale_msg = next(
            (a.detail for a in report.alerts if a.code == "STALE_DATA_ALERT"),
            "Stale-data guard active",
        )
        db.add(
            ExceptionRecord(
                company_id=company_id,
                exception_type=ExceptionType.STALE_DATA,
                severity=ExceptionSeverity.HIGH,
                status=ExceptionStatus.OPEN,
                linked_entity_type="system_setting",
                linked_entity_id=str(company_id),
                details=f"Stale BUSY Sync Alert: {stale_msg}",
            )
        )
        AuditService.record_event(
            db,
            company_id=company_id,
            actor_user_id=None,
            actor_role="system",
            action="monitoring.stale_data_alert",
            entity_type="system_setting",
            entity_id=company_id,
            after={"detail": stale_msg},
        )
        logger.warning("monitoring_stale_data_alert", company_id=company_id, detail=stale_msg)

    # Check failed jobs & dead-letter notifications
    alerts = list(report.alerts)
    dead_count = len(
        db.execute(
            select(Notification.id).where(
                Notification.company_id == company_id,
                Notification.status == NotificationStatus.DEAD_LETTER,
            )
        )
        .scalars()
        .all()
    )
    if dead_count > 0:
        alerts.append(
            OperationalAlertOut(
                code="DEAD_LETTER_ALERT",
                severity="warning",
                title=f"{dead_count} dead-letter notification(s)",
                detail="One or more notifications exhausted retries and need review.",
                triggered_at=now,
            )
        )

    if report.failed_job_alert:
        cutoff = now - timedelta(hours=1)
        recent_audit = db.execute(
            select(AuditEvent.id).where(
                AuditEvent.company_id == company_id,
                AuditEvent.action == "monitoring.failed_job_alert",
                AuditEvent.created_at >= cutoff,
            )
        ).first()
        if recent_audit is None:
            job_summary = next(
                (a.detail for a in report.alerts if a.code == "FAILED_JOB_ALERT"),
                "Background job failure detected",
            )
            AuditService.record_event(
                db,
                company_id=company_id,
                actor_user_id=None,
                actor_role="system",
                action="monitoring.failed_job_alert",
                entity_type="system_job",
                entity_id=company_id,
                after={"detail": job_summary},
            )
            logger.error("monitoring_failed_job_alert", company_id=company_id, detail=job_summary)

    webhook_url = get_settings().ops_alert_webhook_url.strip()
    if alerts and webhook_url:
        try:
            safe_url = validate_external_url(
                webhook_url, require_https=get_settings().app_env == "production"
            )
            with httpx.Client(timeout=5.0, follow_redirects=False) as client:
                client.post(
                    safe_url,
                    json={
                        "company_id": company_id,
                        "overall_status": report.overall_status,
                        "alerts": [a.model_dump(mode="json") for a in alerts],
                    },
                )
        except Exception as exc:
            logger.warning("ops_alert_webhook_failed", company_id=company_id, error=str(exc))

    db.commit()
    return alerts
