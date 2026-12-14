"""Celery worker & Beat configuration with MySQL 8 SKIP LOCKED queue claiming."""

from __future__ import annotations

from datetime import UTC, datetime

from celery import Celery
from celery.schedules import crontab
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.imports.freshness import refresh_company_freshness
from services.messaging.orchestrator import (
    enqueue_notifications_from_policy,
    process_company_queue,
)
from services.pipeline.daily_pipeline import run_end_to_end_daily_pipeline
from services.policy.evaluator import evaluate_and_record_company_policies
from services.reporting.health import evaluate_and_emit_operational_alerts
from shared.config import get_settings
from shared.db.models.core import Company
from shared.db.models.enums import NotificationStatus
from shared.db.models.notifications import Notification
from shared.db.session import get_session_factory
from shared.security.logging import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger("hisabpilot.worker")

celery_app = Celery(
    "hisabpilot_worker",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "daily-due-evaluation-heartbeat": {
            "task": "apps.worker.celery_app.worker_heartbeat",
            "schedule": crontab(minute="*/15"),
        },
        "daily-policy-evaluation": {
            "task": "apps.worker.celery_app.run_daily_policy_evaluation",
            "schedule": crontab(hour="2", minute="30"),
        },
        "daily-end-to-end-pipeline": {
            "task": "apps.worker.celery_app.run_daily_pipeline_task",
            "schedule": crontab(hour="2", minute="35"),
        },
        "notification-queue-processor": {
            "task": "apps.worker.celery_app.process_notification_queue",
            "schedule": crontab(minute="*/2"),
        },
        "operational-health-alert-monitor": {
            "task": "apps.worker.celery_app.monitor_operational_health",
            "schedule": crontab(minute="*/15"),
        },
    },
)


def claim_due_notifications(
    db: Session,
    *,
    worker_id: str,
    batch_size: int = 25,
) -> list[Notification]:
    """Claim queued notifications atomically using MySQL 8 SELECT ... FOR UPDATE SKIP LOCKED."""
    now = datetime.now(UTC)
    stmt = (
        select(Notification)
        .where(
            Notification.status == NotificationStatus.QUEUED,
            Notification.scheduled_at <= now,
        )
        .order_by(Notification.scheduled_at.asc(), Notification.id.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    claimed = list(db.execute(stmt).scalars().all())
    for item in claimed:
        item.status = NotificationStatus.SENDING
        item.locked_by = worker_id
        item.locked_at = now
    db.flush()
    return claimed


@celery_app.task(name="apps.worker.celery_app.worker_heartbeat")  # type: ignore[untyped-decorator]
def worker_heartbeat() -> dict[str, str]:
    """Periodic liveness & queue-depth heartbeat task."""
    factory = get_session_factory()
    with factory() as db:
        queued_count = len(
            db.execute(
                select(Notification.id).where(Notification.status == NotificationStatus.QUEUED)
            )
            .scalars()
            .all()
        )
    logger.info("worker_heartbeat", queued_notifications=queued_count)
    return {"status": "ok", "queued_notifications": str(queued_count)}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="apps.worker.celery_app.run_daily_policy_evaluation"
)
def run_daily_policy_evaluation(company_id: int | None = None) -> dict[str, object]:
    """Evaluate active policy across active companies after scheduled import."""
    factory = get_session_factory()
    results: dict[int, dict[str, int]] = {}
    with factory() as db:
        stmt = select(Company).where(Company.status == "active")
        if company_id is not None:
            stmt = stmt.where(Company.id == company_id)
        companies = list(db.execute(stmt).scalars().all())
        for comp in companies:
            refresh_company_freshness(db, company_id=comp.id)
            counts = evaluate_and_record_company_policies(
                db, company_id=comp.id, actor_user_id=None, actor_role="system"
            )
            results[comp.id] = counts
            logger.info("daily_policy_evaluation", company_id=comp.id, **counts)
    return {"companies_evaluated": len(results), "results": results}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="apps.worker.celery_app.process_notification_queue"
)
def process_notification_queue(
    company_id: int | None = None,
    *,
    enqueue_first: bool = False,
    worker_id: str = "celery-worker",
    batch_size: int = 25,
) -> dict[str, object]:
    """Process due notifications safely across active companies with SKIP LOCKED & retries."""
    factory = get_session_factory()
    summary: dict[int, dict[str, int | bool]] = {}
    with factory() as db:
        stmt = select(Company).where(Company.status == "active")
        if company_id is not None:
            stmt = stmt.where(Company.id == company_id)
        companies = list(db.execute(stmt).scalars().all())
        for comp in companies:
            if enqueue_first:
                enqueue_notifications_from_policy(
                    db, company_id=comp.id, actor_user_id=None, actor_role="system"
                )
            res = process_company_queue(
                db,
                company_id=comp.id,
                worker_id=worker_id,
                batch_size=batch_size,
            )
            summary[comp.id] = {
                "queue_paused": res.queue_paused,
                "recovered_stale_locks": res.recovered_stale_locks,
                "claimed": res.claimed_count,
                "sent": res.sent_count,
                "blocked": res.blocked_count,
                "retried": res.retried_count,
                "dead_letter": res.dead_letter_count,
            }
            logger.info("notification_queue_processed", company_id=comp.id, **summary[comp.id])
    return {"companies_processed": len(summary), "results": summary}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="apps.worker.celery_app.run_daily_pipeline_task"
)
def run_daily_pipeline_task(company_id: int | None = None) -> dict[str, object]:
    """Run full 11-stage daily pipeline (import->validate->reconcile->...->report)."""
    factory = get_session_factory()
    results: dict[int, dict[str, object]] = {}
    with factory() as db:
        stmt = select(Company).where(Company.status == "active")
        if company_id is not None:
            stmt = stmt.where(Company.id == company_id)
        companies = list(db.execute(stmt).scalars().all())
        for comp in companies:
            res = run_end_to_end_daily_pipeline(db, company_id=comp.id)
            results[comp.id] = {
                "overall_status": res.overall_status.value,
                "stages_count": len(res.stages),
                "summary_id": res.summary_id,
            }
            logger.info("daily_pipeline_completed", company_id=comp.id, **results[comp.id])
    return {"companies_processed": len(results), "results": results}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="apps.worker.celery_app.monitor_operational_health"
)
def monitor_operational_health(company_id: int | None = None) -> dict[str, object]:
    """Run periodic stale-data and failed-job monitoring alerts across active companies."""
    factory = get_session_factory()
    alert_counts: dict[int, int] = {}
    with factory() as db:
        stmt = select(Company).where(Company.status == "active")
        if company_id is not None:
            stmt = stmt.where(Company.id == company_id)
        companies = list(db.execute(stmt).scalars().all())
        for comp in companies:
            alerts = evaluate_and_emit_operational_alerts(db, company_id=comp.id)
            alert_counts[comp.id] = len(alerts)
    return {"companies_checked": len(alert_counts), "alert_counts": alert_counts}
