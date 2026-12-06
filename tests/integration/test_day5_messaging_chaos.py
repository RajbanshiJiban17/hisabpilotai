"""Integration & Chaos tests for Day 5 Orchestrator, Channels, Webhooks, and Safe Modes."""

from __future__ import annotations

import smtplib
import socket
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.seed_demo import seed_demo_data
from services.messaging.adapters import (
    ProviderSendRequest,
    ProviderSendResult,
    sign_webhook_payload,
)
from services.messaging.orchestrator import (
    enqueue_notifications_from_policy,
    process_company_queue,
    set_queue_paused,
)
from services.messaging.templates import seed_default_templates
from services.policy.manager import create_policy_version
from shared.config import get_settings
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    DeliveryEventStatus,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    LanguageCode,
    NotificationStatus,
    PartyStatus,
    ReminderStage,
    SendMode,
    UserRole,
)
from shared.db.models.notifications import DeliveryEvent, ExceptionRecord, Notification
from shared.db.models.receivables import DoNotContact, Invoice, Party, PartyContact
from shared.schemas.policy import PolicyRuleConfig


class _RecordingAdapter:
    def __init__(
        self, *, provider_name: str = "recording_mock", fail_mode: str | None = None
    ) -> None:
        self.provider_name = provider_name
        self.fail_mode = fail_mode
        self.calls: list[ProviderSendRequest] = []

    def send(
        self,
        request: ProviderSendRequest,
        *,
        effective_send_mode: SendMode,
    ) -> ProviderSendResult:
        self.calls.append(request)
        if self.fail_mode == "timeout":
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.UNKNOWN,
                error_code="PROVIDER_TIMEOUT",
                error_message="Simulated upstream gateway timeout",
                retryable=True,
            )
        return ProviderSendResult(
            provider_name=self.provider_name,
            provider_reference=f"rec-{request.idempotency_key[:12]}",
            delivery_status=DeliveryEventStatus.SENT,
            raw_summary={"mode": effective_send_mode.value, "recipient": request.recipient},
        )


def _setup_ready_company_and_party(
    db: Session,
    *,
    consolidate: bool = True,
    send_mode: SendMode = SendMode.SANDBOX,
    invoice_count: int = 2,
    due_date_offset_days: int = -5,
    amount_each: Decimal = Decimal("12000.00"),
) -> tuple[Company, User, Party, PartyContact, list[Invoice]]:
    company = seed_demo_data(db)
    seed_default_templates(db, company_id=company.id)
    owner = db.execute(
        select(User).where(User.company_id == company.id, User.role == UserRole.OWNER_ADMIN)
    ).scalar_one()
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.is_data_stale = False
    setting.last_successful_import_at = datetime.now(UTC)
    setting.send_mode = send_mode
    setting.queue_paused = False

    # Use a permissive active policy so tests run predictably at any wall-clock time
    cfg = PolicyRuleConfig(
        pause_on_stale_data=True,
        allowed_days=["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
        weekly_off_days=[],
        respect_holidays=False,
        send_window_start="00:00",
        send_window_end="23:59",
        quiet_hours_start="23:59",
        quiet_hours_end="00:00",
        consolidate_per_party=consolidate,
        auto_send_max_amount_npr=Decimal("100000.00"),
        cooldown_days=0,
        max_reminders_per_30_days=10,
    )
    create_policy_version(
        db,
        company_id=company.id,
        rule_config=cfg,
        activate=True,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )

    party = Party(
        company_id=company.id,
        busy_party_code="CUST-D5-01",
        display_name="Annapurna Kirana Suppliers",
        normalized_name="annapurna kirana suppliers",
        status=PartyStatus.ACTIVE,
    )
    db.add(party)
    db.flush()
    contact = PartyContact(
        company_id=company.id,
        party_id=party.id,
        phone_e164="+9779801122334",
        is_mobile_valid=True,
        is_landline=False,
        email="billing@annapurna.example.com",
        preferred_channel=ChannelType.WHATSAPP,
        preferred_language=LanguageCode.EN,
        consent_status=ConsentStatus.GRANTED,
        opted_out=False,
        is_primary=True,
    )
    db.add(contact)
    db.flush()

    today_ktm = date.today()
    invoices: list[Invoice] = []
    for idx in range(1, invoice_count + 1):
        inv = Invoice(
            company_id=company.id,
            party_id=party.id,
            busy_voucher_key=f"VCH-D5-{idx}",
            invoice_number=f"INV-D5-00{idx}",
            invoice_date=today_ktm - timedelta(days=20),
            due_date=today_ktm + timedelta(days=due_date_offset_days),
            invoice_amount=amount_each,
            outstanding_amount=amount_each,
            busy_pending_amount=amount_each,
            status=InvoiceStatus.OPEN,
        )
        db.add(inv)
        invoices.append(inv)
    db.commit()
    return company, owner, party, contact, invoices


@pytest.mark.integration
def test_network_blocked_dry_run_and_sandbox_zero_egress(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify dry_run and sandbox modes allow zero external network egress."""

    def _forbid_network(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Network egress is strictly prohibited in dry_run/sandbox!")

    monkeypatch.setattr(socket.socket, "connect", _forbid_network)
    monkeypatch.setattr(smtplib, "SMTP", _forbid_network)
    monkeypatch.setattr(httpx.Client, "send", _forbid_network)

    # 1. DRY_RUN mode
    monkeypatch.setenv("SEND_MODE", "dry_run")
    get_settings.cache_clear()
    company, _, _party, _, _ = _setup_ready_company_and_party(
        db_session, consolidate=True, send_mode=SendMode.DRY_RUN
    )
    enq = enqueue_notifications_from_policy(db_session, company_id=company.id)
    assert enq.enqueued_queued_count == 1
    proc = process_company_queue(db_session, company_id=company.id, worker_id="test-dry")
    assert proc.sent_count == 1

    # 2. SANDBOX mode on a fresh second party (with existing dry_run sent or new party)
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.send_mode = SendMode.SANDBOX
    party2 = Party(
        company_id=company.id,
        busy_party_code="CUST-D5-02",
        display_name="Mustang Hardware Mart",
        normalized_name="mustang hardware mart",
        status=PartyStatus.ACTIVE,
    )
    db_session.add(party2)
    db_session.flush()
    db_session.add(
        PartyContact(
            company_id=company.id,
            party_id=party2.id,
            phone_e164="+9779812345678",
            is_mobile_valid=True,
            preferred_channel=ChannelType.SMS,
            preferred_language=LanguageCode.NE,
            consent_status=ConsentStatus.GRANTED,
            is_primary=True,
        )
    )
    db_session.add(
        Invoice(
            company_id=company.id,
            party_id=party2.id,
            busy_voucher_key="VCH-D5-P2",
            invoice_number="INV-D5-P2",
            invoice_date=date.today() - timedelta(days=10),
            due_date=date.today() - timedelta(days=2),
            invoice_amount=Decimal("8000.00"),
            outstanding_amount=Decimal("8000.00"),
            busy_pending_amount=Decimal("8000.00"),
            status=InvoiceStatus.OPEN,
        )
    )
    db_session.commit()

    enq2 = enqueue_notifications_from_policy(db_session, company_id=company.id)
    assert enq2.enqueued_queued_count == 1
    proc2 = process_company_queue(db_session, company_id=company.id, worker_id="test-sbx")
    assert proc2.sent_count == 1

    # Sandbox events captured locally in DeliveryEvent
    events = list(db_session.execute(select(DeliveryEvent)).scalars().all())
    assert len(events) == 2
    assert any(e.provider_name == "mock_sandbox" for e in events)
    get_settings.cache_clear()


@pytest.mark.integration
def test_consolidation_rule_single_vs_multiple_messages(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    company, owner, _party, _, _ = _setup_ready_company_and_party(
        db_session, consolidate=True, invoice_count=3, amount_each=Decimal("5000.00")
    )

    enq_cons = enqueue_notifications_from_policy(db_session, company_id=company.id)
    assert enq_cons.enqueued_queued_count == 1
    assert enq_cons.consolidated_parties_count == 1
    notif = db_session.execute(
        select(Notification).where(Notification.company_id == company.id)
    ).scalar_one()
    assert notif.is_consolidated is True
    assert set(notif.invoice_refs_json) == {"INV-D5-001", "INV-D5-002", "INV-D5-003"}
    assert notif.amount_npr_snapshot == Decimal("15000.00")

    # Switch policy to per-invoice (consolidate_per_party=False) in new policy version -> 3 messages
    cfg_sep = PolicyRuleConfig(
        pause_on_stale_data=True,
        allowed_days=["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
        weekly_off_days=[],
        respect_holidays=False,
        send_window_start="00:00",
        send_window_end="23:59",
        quiet_hours_start="23:59",
        quiet_hours_end="00:00",
        consolidate_per_party=False,
        cooldown_days=0,
        max_reminders_per_30_days=10,
    )
    create_policy_version(
        db_session,
        company_id=company.id,
        rule_config=cfg_sep,
        activate=True,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    enq_sep = enqueue_notifications_from_policy(db_session, company_id=company.id)
    assert enq_sep.enqueued_queued_count == 3
    get_settings.cache_clear()


@pytest.mark.integration
def test_chaos_kill_worker_mid_send_and_duplicate_jobs_zero_double_send(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    company, _, _, _, _ = _setup_ready_company_and_party(db_session, consolidate=True)

    # Duplicate job execution of enqueue
    e1 = enqueue_notifications_from_policy(db_session, company_id=company.id)
    e2 = enqueue_notifications_from_policy(db_session, company_id=company.id)
    assert e1.enqueued_queued_count == 1
    assert e2.enqueued_queued_count == 0
    assert len(list(db_session.execute(select(Notification)).scalars().all())) == 1

    notif = db_session.execute(select(Notification)).scalar_one()

    # Scenario A: Worker killed AFTER provider call (DeliveryEvent exists), stuck SENDING
    stale_time = datetime.now(UTC) - timedelta(seconds=900)
    notif.status = NotificationStatus.SENDING
    notif.locked_by = "crashed-worker-1"
    notif.locked_at = stale_time
    db_session.add(
        DeliveryEvent(
            company_id=company.id,
            notification_id=notif.id,
            provider_name="mock_sandbox",
            provider_reference=f"mock-whatsapp-{notif.idempotency_key[:12]}",
            event_status=DeliveryEventStatus.SENT,
            occurred_at=stale_time,
            payload_summary_json={"recovered_case": True},
        )
    )
    db_session.commit()

    rec_adapter = _RecordingAdapter()
    proc1 = process_company_queue(
        db_session,
        company_id=company.id,
        worker_id="recovery-worker-2",
        adapter_overrides={ChannelType.WHATSAPP: rec_adapter},
    )
    assert proc1.recovered_stale_locks == 1
    assert len(rec_adapter.calls) == 0  # ZERO duplicate send!
    db_session.refresh(notif)
    assert notif.status == NotificationStatus.SENT

    # Scenario B: Stuck SENDING *before* provider call -> safely unlocks & sends once
    notif2 = Notification(
        company_id=company.id,
        party_id=notif.party_id,
        contact_id=notif.contact_id,
        policy_decision_id=notif.policy_decision_id,
        invoice_refs_json=["INV-D5-001"],
        channel=ChannelType.WHATSAPP,
        stage=ReminderStage.OVERDUE_2,
        language=LanguageCode.EN,
        content_snapshot="Second test snapshot",
        ai_used=False,
        idempotency_key="crash-before-send-key-002",
        priority=30,
        scheduled_at=datetime.now(UTC) - timedelta(minutes=5),
        status=NotificationStatus.SENDING,
        locked_by="crashed-worker-2",
        locked_at=stale_time,
    )
    db_session.add(notif2)
    db_session.commit()

    proc2 = process_company_queue(
        db_session,
        company_id=company.id,
        worker_id="recovery-worker-3",
        adapter_overrides={ChannelType.WHATSAPP: rec_adapter},
    )
    assert proc2.recovered_stale_locks == 1
    assert len(rec_adapter.calls) == 1
    # Duplicate run sends nothing more
    proc3 = process_company_queue(
        db_session,
        company_id=company.id,
        worker_id="recovery-worker-4",
        adapter_overrides={ChannelType.WHATSAPP: rec_adapter},
    )
    assert proc3.claimed_count == 0
    assert len(rec_adapter.calls) == 1
    get_settings.cache_clear()


@pytest.mark.integration
def test_chaos_provider_timeout_backoff_dead_letter_and_unknown_never_delivered(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "sandbox")
    monkeypatch.setenv("MAX_SEND_RETRIES", "3")
    get_settings.cache_clear()
    company, _, _, _, _ = _setup_ready_company_and_party(db_session, consolidate=True)
    enqueue_notifications_from_policy(db_session, company_id=company.id)

    timeout_adapter = _RecordingAdapter(fail_mode="timeout")
    t0 = datetime.now(UTC)

    # Attempt 1 -> UNKNOWN, NOT DELIVERED, scheduled retry 1 (+60s)
    r1 = process_company_queue(
        db_session,
        company_id=company.id,
        now_utc=t0,
        adapter_overrides={ChannelType.WHATSAPP: timeout_adapter},
    )
    assert r1.retried_count == 1
    notif = db_session.execute(select(Notification)).scalar_one()
    assert notif.status == NotificationStatus.QUEUED
    assert notif.delivery_status == DeliveryEventStatus.UNKNOWN

    # Attempt 2 at t0 + 120s -> retry 2 (+120s)
    r2 = process_company_queue(
        db_session,
        company_id=company.id,
        now_utc=t0 + timedelta(seconds=120),
        adapter_overrides={ChannelType.WHATSAPP: timeout_adapter},
    )
    assert r2.retried_count == 1

    # Attempt 3 at t0 + 400s -> exhausted -> DEAD_LETTER + CHANNEL_FAILURE ExceptionRecord
    r3 = process_company_queue(
        db_session,
        company_id=company.id,
        now_utc=t0 + timedelta(seconds=400),
        adapter_overrides={ChannelType.WHATSAPP: timeout_adapter},
    )
    assert r3.dead_letter_count == 1
    notif_after = db_session.execute(
        select(Notification).where(Notification.id == notif.id)
    ).scalar_one()
    assert notif_after.status == NotificationStatus.DEAD_LETTER
    exc = db_session.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company.id,
            ExceptionRecord.exception_type == ExceptionType.CHANNEL_FAILURE,
            ExceptionRecord.status == ExceptionStatus.OPEN,
        )
    ).scalar_one()
    assert str(notif.id) == exc.linked_entity_id
    get_settings.cache_clear()


@pytest.mark.integration
def test_webhook_signature_replay_and_unknown_status_semantics(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    company, _, _, _, _ = _setup_ready_company_and_party(db_session, consolidate=True)
    enqueue_notifications_from_policy(db_session, company_id=company.id)
    process_company_queue(db_session, company_id=company.id)
    notif = db_session.execute(select(Notification)).scalar_one()
    assert notif.provider_reference is not None

    secret = get_settings().webhook_hmac_secret

    # 1. Invalid signature -> 401
    bad_body = (
        '{"webhook_event_id": "evt-bad", '
        f'"provider_reference": "{notif.provider_reference}", '
        '"status": "delivered"}'
    ).encode()
    resp_bad = client.post(
        "/api/v1/webhooks/mock_sandbox/delivery",
        content=bad_body,
        headers={"X-Webhook-Signature": "sha256=deadbeef"},
    )
    assert resp_bad.status_code == 401

    # 2. Valid webhook with status="ambiguous_gateway_state" -> UNKNOWN, NEVER DELIVERED
    unk_body = (
        '{"webhook_event_id": "evt-unk-1", '
        f'"provider_reference": "{notif.provider_reference}", '
        '"status": "ambiguous_gateway_state"}'
    ).encode()
    resp_unk = client.post(
        "/api/v1/webhooks/mock_sandbox/delivery",
        content=unk_body,
        headers={"X-Webhook-Signature": sign_webhook_payload(secret, unk_body)},
    )
    assert resp_unk.status_code == 200
    assert resp_unk.json()["delivery_status"] == "unknown"
    assert resp_unk.json()["notification_status"] != "delivered"

    # 3. Valid delivered webhook + replay 3x -> only 1 DeliveryEvent created for webhook_event_id
    deliv_body = (
        '{"webhook_event_id": "evt-deliv-1", '
        f'"provider_reference": "{notif.provider_reference}", '
        '"status": "delivered"}'
    ).encode()
    sig = sign_webhook_payload(secret, deliv_body)
    r_first = client.post(
        "/api/v1/webhooks/mock_sandbox/delivery",
        content=deliv_body,
        headers={"X-Webhook-Signature": sig},
    )
    assert r_first.status_code == 200
    assert r_first.json()["duplicate"] is False
    assert r_first.json()["notification_status"] == "delivered"

    for _ in range(3):
        r_rep = client.post(
            "/api/v1/webhooks/mock_sandbox/delivery",
            content=deliv_body,
            headers={"X-Webhook-Signature": sig},
        )
        assert r_rep.status_code == 200
        assert r_rep.json()["duplicate"] is True

    replay_rows = list(
        db_session.execute(
            select(DeliveryEvent).where(DeliveryEvent.webhook_event_id == "evt-deliv-1")
        )
        .scalars()
        .all()
    )
    assert len(replay_rows) == 1
    get_settings.cache_clear()


@pytest.mark.integration
def test_pause_resume_and_send_time_double_check_dnc(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    company, owner, party, _, _ = _setup_ready_company_and_party(db_session, consolidate=True)
    enqueue_notifications_from_policy(db_session, company_id=company.id)

    # Pause queue -> process_company_queue skips claiming
    set_queue_paused(
        db_session,
        company_id=company.id,
        paused=True,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    p_paused = process_company_queue(db_session, company_id=company.id)
    assert p_paused.queue_paused is True
    assert p_paused.claimed_count == 0

    # While paused, party is placed on Do Not Contact
    db_session.add(
        DoNotContact(
            company_id=company.id,
            party_id=party.id,
            reason="Customer requested hold after enqueue",
            active=True,
        )
    )
    db_session.commit()

    set_queue_paused(
        db_session,
        company_id=company.id,
        paused=False,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    p_resumed = process_company_queue(db_session, company_id=company.id)
    assert p_resumed.claimed_count == 1
    assert p_resumed.blocked_count == 1
    assert p_resumed.sent_count == 0
    notif = db_session.execute(select(Notification)).scalar_one()
    assert notif.status == NotificationStatus.BLOCKED
    assert notif.failure_reason == "PARTY_DO_NOT_CONTACT_AT_SEND"
    get_settings.cache_clear()
