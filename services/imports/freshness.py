"""Stale-data evaluation against company timezone and daily BUSY sync schedule."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models.core import Company, SystemSetting


@dataclass(frozen=True)
class FreshnessStatus:
    company_id: int
    is_stale: bool
    reason: str
    timezone: str
    expected_sync_time: str
    stale_after_hours: int
    last_successful_import_at: datetime | None
    last_agent_heartbeat_at: datetime | None
    next_scheduled_sync_at: datetime
    hours_since_last_sync: float | None


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def evaluate_freshness(
    *,
    company_id: int,
    timezone_name: str,
    expected_sync_time: str,
    stale_after_hours: int,
    last_successful_import_at: datetime | None,
    last_agent_heartbeat_at: datetime | None,
    now_utc: datetime | None = None,
) -> FreshnessStatus:
    """Pure evaluation of data freshness relative to expected daily schedule."""
    now = _as_utc(now_utc) or datetime.now(UTC)
    tz = ZoneInfo(timezone_name)
    now_local = now.astimezone(tz)

    hour_str, min_str = expected_sync_time.split(":", 1)
    sched_time = time(hour=int(hour_str), minute=int(min_str))
    today_sched_local = datetime.combine(now_local.date(), sched_time, tzinfo=tz)

    if now_local >= today_sched_local:
        latest_sched_local = today_sched_local
        next_sched_local = today_sched_local + timedelta(days=1)
    else:
        latest_sched_local = today_sched_local - timedelta(days=1)
        next_sched_local = today_sched_local

    latest_sched_utc = latest_sched_local.astimezone(UTC)
    next_sched_utc = next_sched_local.astimezone(UTC)
    last_ok = _as_utc(last_successful_import_at)
    last_hb = _as_utc(last_agent_heartbeat_at)

    if last_ok is None:
        return FreshnessStatus(
            company_id=company_id,
            is_stale=True,
            reason="no_successful_import_yet",
            timezone=timezone_name,
            expected_sync_time=expected_sync_time,
            stale_after_hours=stale_after_hours,
            last_successful_import_at=None,
            last_agent_heartbeat_at=last_hb,
            next_scheduled_sync_at=next_sched_utc,
            hours_since_last_sync=None,
        )

    hours_since = round(max(0.0, (now - last_ok).total_seconds() / 3600.0), 2)
    grace_cutoff = latest_sched_utc + timedelta(hours=2)

    if hours_since > float(stale_after_hours):
        is_stale = True
        reason = "stale_window_exceeded"
    elif now >= grace_cutoff and last_ok < latest_sched_utc:
        is_stale = True
        reason = "missed_scheduled_sync"
    else:
        is_stale = False
        reason = "fresh"

    return FreshnessStatus(
        company_id=company_id,
        is_stale=is_stale,
        reason=reason,
        timezone=timezone_name,
        expected_sync_time=expected_sync_time,
        stale_after_hours=stale_after_hours,
        last_successful_import_at=last_ok,
        last_agent_heartbeat_at=last_hb,
        next_scheduled_sync_at=next_sched_utc,
        hours_since_last_sync=hours_since,
    )


def refresh_company_freshness(
    db: Session,
    *,
    company_id: int,
    now_utc: datetime | None = None,
) -> FreshnessStatus:
    """Evaluate and persist `SystemSetting.is_data_stale` for a company."""
    company = db.execute(select(Company).where(Company.id == company_id)).scalar_one()
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one()

    status = evaluate_freshness(
        company_id=company_id,
        timezone_name=company.timezone,
        expected_sync_time=setting.expected_sync_time,
        stale_after_hours=setting.stale_after_hours,
        last_successful_import_at=setting.last_successful_import_at,
        last_agent_heartbeat_at=setting.last_agent_heartbeat_at,
        now_utc=now_utc,
    )
    if setting.is_data_stale != status.is_stale:
        setting.is_data_stale = status.is_stale
        db.flush()
    return status
