"""Celery worker & Beat configuration with MySQL 8 SKIP LOCKED queue claiming."""

from __future__ import annotations

from datetime import UTC, datetime

from celery import Celery
from celery.schedules import crontab
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import get_settings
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


@celery_app.task(name="apps.worker.celery_app.worker_heartbeat")
def worker_heartbeat() -> dict[str, str]:
    """Periodic liveness & queue-depth heartbeat task."""
    factory = get_session_factory()
    with factory() as db:
        queued_count = len(
            db.execute(
                select(Notification.id).where(
                    Notification.status == NotificationStatus.QUEUED
                )
            )
            .scalars()
            .all()
        )
    logger.info("worker_heartbeat", queued_notifications=queued_count)
    return {"status": "ok", "queued_notifications": str(queued_count)}
