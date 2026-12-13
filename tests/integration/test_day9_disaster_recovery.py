"""Day 9 disaster recovery scenarios: power loss mid-import, DB restart mid-queue, Redis flush."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from apps.api.rate_limit import RateLimiter
from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.imports.processor import process_import_job, register_import_upload
from services.messaging.orchestrator import enqueue_notifications_from_policy, process_company_queue
from services.reporting.health import collect_detailed_health
from shared.db.models.core import SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    DatasetType,
    ImportStatus,
    InvoiceStatus,
    LanguageCode,
    PartyStatus,
    SendMode,
)
from shared.db.models.notifications import DeliveryEvent, Notification
from shared.db.models.receivables import Invoice, Party, PartyContact

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _isolated_uploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[Path, None, None]:
    up = tmp_path / "dr_uploads"
    up.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("IMPORT_UPLOAD_DIR", str(up))
    yield up


def test_disaster_power_loss_mid_import_recovers_cleanly_without_duplicates(
    db_session: Session, tmp_path: Path
) -> None:
    """Simulate process abort / power loss mid-import -> restart recovery & idempotent re-run."""
    company = seed_demo_data(db_session)
    owner = db_session.execute(
        select(User).where(User.company_id == company.id, User.email == DEMO_USERS[0][0])
    ).scalar_one()

    csv_bytes = (
        b"Party Code,Party Name,Credit Limit,Status\n"
        b"PWR-1,Power Loss Survivors Ltd,100000,active\n"
        b"PWR-2,Backup Traders Pvt Ltd,150000,active\n"
    )
    reg = register_import_upload(
        db_session,
        company_id=company.id,
        filename="power_cut_party.csv",
        content=csv_bytes,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    # Simulate sudden power loss right after job entered RUNNING state
    reg.job.status = ImportStatus.PROCESSING
    db_session.commit()

    # Recovery worker picks up interrupted job_id and completes processing cleanly
    finished = process_import_job(
        db_session,
        company_id=company.id,
        job_id=reg.job.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert finished.status == ImportStatus.COMPLETED
    assert finished.accepted_rows == 2

    # Replay same file after restart -> checksum deduplication prevents duplicate records
    replay = register_import_upload(
        db_session,
        company_id=company.id,
        filename="power_cut_party.csv",
        content=csv_bytes,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    assert replay.duplicate_detected is True
    parties = (
        db_session.execute(
            select(Party).where(
                Party.company_id == company.id,
                Party.busy_party_code.in_(["PWR-1", "PWR-2"]),
            )
        )
        .scalars()
        .all()
    )
    assert len(parties) == 2


def test_disaster_db_restart_mid_queue_reclaims_stale_locks_zero_duplicates(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate DB disconnect/restart mid-queue while worker holds lock -> safe single delivery."""
    company = seed_demo_data(db_session)
    owner = db_session.execute(
        select(User).where(User.company_id == company.id, User.email == DEMO_USERS[0][0])
    ).scalar_one()
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.send_mode = SendMode.SANDBOX
    setting.last_successful_import_at = datetime.now(UTC)
    setting.is_data_stale = False

    party = Party(
        company_id=company.id,
        busy_party_code="DBRST-1",
        display_name="DB Restart Party",
        normalized_name="db restart party",
        status=PartyStatus.ACTIVE,
    )
    db_session.add(party)
    db_session.flush()
    db_session.add(
        PartyContact(
            company_id=company.id,
            party_id=party.id,
            contact_name="Owner",
            phone_e164="+9779801234567",
            is_mobile_valid=True,
            preferred_channel=ChannelType.WHATSAPP,
            preferred_language=LanguageCode.EN,
            consent_status=ConsentStatus.GRANTED,
            opted_out=False,
            is_primary=True,
        )
    )
    db_session.add(
        Invoice(
            company_id=company.id,
            party_id=party.id,
            busy_voucher_key="V-DBRST-1",
            invoice_number="INV-DBRST-1",
            invoice_date=datetime.now(UTC).date() - timedelta(days=10),
            due_date=datetime.now(UTC).date() - timedelta(days=2),
            invoice_amount=Decimal("8500.00"),
            busy_pending_amount=Decimal("8500.00"),
            outstanding_amount=Decimal("8500.00"),
            status=InvoiceStatus.OPEN,
        )
    )
    db_session.commit()

    daytime_utc = datetime.now(UTC).replace(hour=5, minute=45, second=0, microsecond=0)
    enq = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=daytime_utc,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert enq.enqueued_queued_count == 1
    notif = db_session.execute(
        select(Notification).where(Notification.party_id == party.id)
    ).scalar_one()

    # Simulate DB connection loss right after acquiring stale worker lock
    notif.locked_by = "worker-before-db-restart"
    notif.locked_at = datetime.now(UTC) - timedelta(minutes=15)
    db_session.commit()

    # Confirm transient DB OperationalError raises cleanly without corrupting state
    class _BrokenSession:
        def execute(self, *args: Any, **kwargs: Any) -> Any:
            raise OperationalError("SELECT 1", {}, Exception("Lost connection to MySQL server"))

    health_err = collect_detailed_health(_BrokenSession(), company_id=company.id)  # type: ignore[arg-type]
    assert health_err.overall_status == "unhealthy"

    # After DB reconnects, recovery worker reclaims stale lock and delivers exactly once
    r1 = process_company_queue(
        db_session, company_id=company.id, worker_id="worker-after-db-restart", now_utc=daytime_utc
    )
    r2 = process_company_queue(
        db_session, company_id=company.id, worker_id="worker-after-db-restart", now_utc=daytime_utc
    )
    assert r1.sent_count == 1
    assert r2.sent_count == 0
    events = (
        db_session.execute(select(DeliveryEvent).where(DeliveryEvent.notification_id == notif.id))
        .scalars()
        .all()
    )
    assert len(events) == 1


def test_disaster_redis_flush_and_outage_degrades_gracefully(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate Redis flush: limiter falls back to memory & health reports degraded."""
    company = seed_demo_data(db_session)

    class _FlushedOrDownRedis:
        def ping(self) -> bool:
            raise RedisError("Connection reset by peer after FLUSHALL/restart")

        def pipeline(self) -> Any:
            raise RedisError("Redis unavailable")

    limiter = RateLimiter(enable_redis=True)
    monkeypatch.setattr(limiter, "_get_redis", lambda: _FlushedOrDownRedis())

    # Rate limiting still protects login endpoint via thread-safe in-memory fallback
    assert limiter.check("login:ip:10.0.0.1", limit=2).allowed is True
    assert limiter.check("login:ip:10.0.0.1", limit=2).allowed is True
    blocked = limiter.check("login:ip:10.0.0.1", limit=2)
    assert blocked.allowed is False
    assert blocked.retry_after_seconds >= 1

    # Health monitor accurately marks Redis unavailable / overall degraded without 500 crash
    monkeypatch.setattr(
        "services.reporting.health.Redis.from_url", lambda *a, **kw: _FlushedOrDownRedis()
    )
    health = collect_detailed_health(db_session, company_id=company.id)
    redis_comp = next(c for c in health.components if c.name == "redis")
    assert redis_comp.status == "unavailable"
    assert health.overall_status in {"degraded", "unhealthy"}
