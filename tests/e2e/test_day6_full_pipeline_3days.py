"""End-to-end Day 6 tests: 3-day pipeline simulation, approvals, suppressions, & health."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.ai_assistant.drafts import StaticTestLLMAdapter
from services.approvals.service import decide_approval_task, escalate_overdue_approvals
from services.messaging.orchestrator import enqueue_notifications_from_policy
from services.messaging.templates import seed_default_templates
from services.pipeline.daily_pipeline import PIPELINE_STAGES, run_end_to_end_daily_pipeline
from services.policy.manager import create_policy_version
from services.receivables.invoices import set_invoice_dispute
from services.receivables.parties import set_do_not_contact, update_contact_suppression
from services.reporting.daily_summary import (
    generate_and_deliver_daily_summary,
    validate_summary_numbers,
)
from shared.config import get_settings
from shared.db.models.core import Company, SystemJob, SystemSetting, User
from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    ConsentStatus,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    LanguageCode,
    NotificationStatus,
    PartyStatus,
    PaymentStatus,
    SendMode,
    SystemJobStatus,
    UserRole,
)
from shared.db.models.notifications import (
    ApprovalTask,
    DailySummary,
    DeliveryEvent,
    ExceptionRecord,
    Notification,
)
from shared.db.models.receivables import Invoice, Party, PartyContact, Payment
from shared.schemas.policy import PolicyRuleConfig


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["csrf_token"])


def _seed_day6_company(db: Session) -> tuple[Company, dict[UserRole, User]]:
    company = seed_demo_data(db)
    seed_default_templates(db, company_id=company.id)
    users = {
        u.role: u
        for u in db.execute(select(User).where(User.company_id == company.id)).scalars().all()
    }
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.is_data_stale = False
    setting.last_successful_import_at = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
    setting.last_agent_heartbeat_at = datetime(2026, 12, 1, 1, 5, tzinfo=UTC)
    setting.send_mode = SendMode.SANDBOX
    setting.queue_paused = False

    owner = users[UserRole.OWNER_ADMIN]
    cfg = PolicyRuleConfig(
        pause_on_stale_data=True,
        stale_after_hours=96,
        allowed_days=["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
        weekly_off_days=[],
        respect_holidays=False,
        send_window_start="00:00",
        send_window_end="23:59",
        quiet_hours_start="23:59",
        quiet_hours_end="00:00",
        consolidate_per_party=True,
        auto_send_max_amount_npr=Decimal("50000.00"),
        cooldown_days=3,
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
    return company, users


def _add_party(
    db: Session,
    *,
    company_id: int,
    code: str,
    name: str,
    phone: str | None = "+9779801112233",
    is_mobile: bool = True,
    is_landline: bool = False,
    email: str | None = None,
    opted_out: bool = False,
    consent: ConsentStatus = ConsentStatus.GRANTED,
) -> tuple[Party, PartyContact]:
    p = Party(
        company_id=company_id,
        busy_party_code=code,
        display_name=name,
        normalized_name=name.lower(),
        status=PartyStatus.ACTIVE,
    )
    db.add(p)
    db.flush()
    c = PartyContact(
        company_id=company_id,
        party_id=p.id,
        phone_e164=phone,
        is_mobile_valid=is_mobile,
        is_landline=is_landline,
        email=email,
        preferred_channel=ChannelType.WHATSAPP,
        preferred_language=LanguageCode.EN,
        consent_status=consent,
        opted_out=opted_out,
        is_primary=True,
    )
    db.add(c)
    db.flush()
    return p, c


def _add_invoice(
    db: Session,
    *,
    company_id: int,
    party_id: int,
    inv_no: str,
    due: date,
    amount: Decimal,
    is_disputed: bool = False,
) -> Invoice:
    inv = Invoice(
        company_id=company_id,
        party_id=party_id,
        busy_voucher_key=f"VCH-{inv_no}",
        invoice_number=inv_no,
        invoice_date=due - timedelta(days=15),
        due_date=due,
        invoice_amount=amount,
        busy_pending_amount=amount,
        outstanding_amount=amount,
        status=InvoiceStatus.DISPUTED if is_disputed else InvoiceStatus.OPEN,
        is_disputed=is_disputed,
    )
    db.add(inv)
    db.flush()
    return inv


@pytest.mark.e2e
def test_full_pipeline_e2e_across_3_simulated_days(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate 3 business days E2E with invoices, payments, approvals, disputes, & opt-outs."""
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()

    company, users = _seed_day6_company(db_session)
    owner = users[UserRole.OWNER_ADMIN]
    approver = users[UserRole.SUPERVISOR_APPROVER]
    manager = users[UserRole.ACCOUNTS_MANAGER]

    day1_dt = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    day2_dt = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
    day3_dt = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)

    # ---------------- DAY 1 ----------------
    p_routine, _ = _add_party(db_session, company_id=company.id, code="D6-A", name="Routine Mart")
    inv_a1 = _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_routine.id,
        inv_no="INV-D1-A",
        due=date(2026, 11, 25),
        amount=Decimal("15000.00"),
    )
    p_high, _ = _add_party(db_session, company_id=company.id, code="D6-B", name="HighValue Traders")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_high.id,
        inv_no="INV-D1-B",
        due=date(2026, 11, 25),
        amount=Decimal("120000.00"),
    )
    p_dnc, _ = _add_party(db_session, company_id=company.id, code="D6-C", name="DNC Retailers")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_dnc.id,
        inv_no="INV-D1-C",
        due=date(2026, 11, 25),
        amount=Decimal("10000.00"),
    )
    set_do_not_contact(
        db_session,
        company_id=company.id,
        party_id=p_dnc.id,
        active=True,
        channel="all",
        reason="Director requested hold",
        review_date=date(2026, 12, 15),
        actor_user_id=manager.id,
        actor_role=manager.role.value,
    )
    p_bad_contact, _ = _add_party(
        db_session,
        company_id=company.id,
        code="D6-D",
        name="Landline Store",
        phone="+97714412345",
        is_mobile=False,
        is_landline=True,
    )
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_bad_contact.id,
        inv_no="INV-D1-D",
        due=date(2026, 11, 25),
        amount=Decimal("10000.00"),
    )
    db_session.commit()

    res_d1 = run_end_to_end_daily_pipeline(
        db_session,
        company_id=company.id,
        as_of_utc=day1_dt,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res_d1.overall_status == SystemJobStatus.SUCCEEDED
    assert [s.stage for s in res_d1.stages] == list(PIPELINE_STAGES)
    assert all(s.status == SystemJobStatus.SUCCEEDED for s in res_d1.stages)

    # All 11 pipeline stages + daily_pipeline recorded as SUCCEEDED SystemJobs
    jobs = list(
        db_session.execute(select(SystemJob).where(SystemJob.company_id == company.id))
        .scalars()
        .all()
    )
    job_types = {j.job_type: j.run_status for j in jobs}
    for st in PIPELINE_STAGES:
        assert job_types[f"pipeline.{st}"] == SystemJobStatus.SUCCEEDED
    assert job_types["daily_pipeline"] == SystemJobStatus.SUCCEEDED

    # Routine Mart sent; HighValue Traders awaiting approval & NEVER sent; DNC/Invalid NEVER queued
    notifs_d1 = list(
        db_session.execute(select(Notification).where(Notification.company_id == company.id))
        .scalars()
        .all()
    )
    by_party_d1 = {n.party_id: n for n in notifs_d1}
    assert by_party_d1[p_routine.id].status == NotificationStatus.SENT
    assert by_party_d1[p_high.id].status == NotificationStatus.AWAITING_APPROVAL
    assert by_party_d1[p_high.id].sent_at is None
    assert p_dnc.id not in by_party_d1
    assert p_bad_contact.id not in by_party_d1

    # Verify Daily Summary Day 1
    sum_d1 = db_session.execute(
        select(DailySummary).where(DailySummary.id == res_d1.summary_id)
    ).scalar_one()
    assert Decimal(str(sum_d1.metrics_json["total_outstanding_npr"])) == Decimal("155000.00")
    assert sum_d1.metrics_json["pending_approvals"] == 1
    assert sum_d1.email_sent is True

    # ---------------- DAY 2 ----------------
    # Approver edits+approves HighValue; payment clears INV-D1-A; dispute D2-A2; opt-out Party E
    task_high = db_session.execute(
        select(ApprovalTask).where(ApprovalTask.notification_id == by_party_d1[p_high.id].id)
    ).scalar_one()
    edited_wording = (
        "Dear HighValue Traders, please review NPR 120,000.00 for INV-D1-B due 2026-11-25. "
        "Approved by supervisor. Himalayan Wholesale Traders Pvt. Ltd."
    )
    decide_approval_task(
        db_session,
        company_id=company.id,
        task_id=task_high.id,
        action="edit_approve",
        edited_content=edited_wording,
        comments="Confirmed with sales director",
        deferred_until=None,
        actor_user_id=approver.id,
        actor_role=approver.role.value,
        now_utc=day2_dt - timedelta(minutes=15),
    )

    # Refresh freshness for Day 2
    sys_setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    sys_setting.last_successful_import_at = day2_dt - timedelta(hours=1)
    sys_setting.last_agent_heartbeat_at = day2_dt - timedelta(minutes=30)

    # Exact payment receipt for INV-D1-A
    db_session.add(
        Payment(
            company_id=company.id,
            party_id=p_routine.id,
            busy_receipt_key="RCPT-D2-A",
            payment_date=day2_dt.date(),
            amount=Decimal("15000.00"),
            reference=inv_a1.invoice_number,
            unallocated_amount=Decimal("15000.00"),
            status=PaymentStatus.UNMATCHED,
        )
    )
    inv_a2 = _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_routine.id,
        inv_no="INV-D2-A2",
        due=date(2026, 11, 28),
        amount=Decimal("22000.00"),
    )
    set_invoice_dispute(
        db_session,
        company_id=company.id,
        invoice_id=inv_a2.id,
        is_disputed=True,
        reason="Quantity mismatch reported by customer",
        actor_user_id=manager.id,
        actor_role=manager.role.value,
    )
    p_optout, c_optout = _add_party(
        db_session, company_id=company.id, code="D6-E", name="OptOut Wholesalers"
    )
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_optout.id,
        inv_no="INV-D2-E",
        due=date(2026, 11, 28),
        amount=Decimal("20000.00"),
    )
    update_contact_suppression(
        db_session,
        company_id=company.id,
        party_id=p_optout.id,
        contact_id=c_optout.id,
        opted_out=True,
        consent_status=ConsentStatus.REVOKED,
        reason="Customer asked to pause WhatsApp reminders",
        review_date=date(2026, 12, 20),
        actor_user_id=manager.id,
        actor_role=manager.role.value,
    )
    db_session.commit()

    res_d2 = run_end_to_end_daily_pipeline(
        db_session,
        company_id=company.id,
        as_of_utc=day2_dt,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res_d2.overall_status == SystemJobStatus.SUCCEEDED

    high_notif = db_session.execute(
        select(Notification).where(Notification.id == by_party_d1[p_high.id].id)
    ).scalar_one()
    assert high_notif.status == NotificationStatus.SENT
    assert high_notif.content_snapshot == edited_wording

    # Opt-out party never queued; settled/disputed Routine Mart got no new Day 2 notification
    assert (
        db_session.execute(
            select(Notification).where(Notification.party_id == p_optout.id)
        ).scalar_one_or_none()
        is None
    )
    routine_notifs = list(
        db_session.execute(select(Notification).where(Notification.party_id == p_routine.id))
        .scalars()
        .all()
    )
    assert len(routine_notifs) == 1

    sum_d2 = db_session.execute(
        select(DailySummary).where(DailySummary.id == res_d2.summary_id)
    ).scalar_one()
    assert sum_d2.metrics_json["pending_approvals"] == 0
    assert Decimal(str(sum_d2.metrics_json["payments_today_npr"])) == Decimal("15000.00")

    # ---------------- DAY 3 ----------------
    sys_setting.last_successful_import_at = day3_dt - timedelta(hours=1)
    sys_setting.last_agent_heartbeat_at = day3_dt - timedelta(minutes=30)

    # Re-enable Party E legitimately by authorized Accounts Manager
    update_contact_suppression(
        db_session,
        company_id=company.id,
        party_id=p_optout.id,
        contact_id=c_optout.id,
        opted_out=False,
        consent_status=ConsentStatus.GRANTED,
        reason="Customer confirmed consent again",
        review_date=None,
        actor_user_id=manager.id,
        actor_role=manager.role.value,
    )

    # New high-value party with overdue approval that expires -> escalated, never sent!
    p_esc, _ = _add_party(db_session, company_id=company.id, code="D6-F", name="Escalate Depot")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p_esc.id,
        inv_no="INV-D3-F",
        due=date(2026, 11, 20),
        amount=Decimal("140000.00"),
    )
    db_session.commit()

    # Pre-enqueue and force expiry on Party F task to verify escalation inside pipeline
    enqueue_notifications_from_policy(db_session, company_id=company.id, as_of_utc=day3_dt)
    esc_notif = db_session.execute(
        select(Notification).where(Notification.party_id == p_esc.id)
    ).scalar_one()
    esc_task = db_session.execute(
        select(ApprovalTask).where(ApprovalTask.notification_id == esc_notif.id)
    ).scalar_one()
    esc_task.expires_at = day3_dt - timedelta(hours=2)
    db_session.commit()

    res_d3 = run_end_to_end_daily_pipeline(
        db_session,
        company_id=company.id,
        as_of_utc=day3_dt,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res_d3.overall_status == SystemJobStatus.SUCCEEDED

    db_session.refresh(esc_task)
    db_session.refresh(esc_notif)
    assert esc_task.escalated is True
    assert esc_notif.status == NotificationStatus.AWAITING_APPROVAL
    assert esc_notif.sent_at is None
    assert (
        db_session.execute(
            select(DeliveryEvent).where(DeliveryEvent.notification_id == esc_notif.id)
        ).scalar_one_or_none()
        is None
    )
    esc_exc = db_session.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company.id,
            ExceptionRecord.exception_type == ExceptionType.HIGH_VALUE_APPROVAL,
            ExceptionRecord.linked_entity_id == str(esc_task.id),
            ExceptionRecord.status == ExceptionStatus.OPEN,
        )
    ).scalar_one_or_none()
    assert esc_exc is not None

    # Re-enabled Party E now queued & sent cleanly
    e_notif = db_session.execute(
        select(Notification).where(Notification.party_id == p_optout.id)
    ).scalar_one()
    assert e_notif.status == NotificationStatus.SENT
    get_settings.cache_clear()


@pytest.mark.e2e
def test_blocked_contacts_and_disputes_provably_never_reach_queue(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Blocked contacts (opt-out, DNC, invalid mobile/email) & disputed invoices never queue."""
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    company, users = _seed_day6_company(db_session)
    manager = users[UserRole.ACCOUNTS_MANAGER]

    due = date.today() - timedelta(days=5)
    p1, _ = _add_party(
        db_session, company_id=company.id, code="BLK-1", name="Opted Out", opted_out=True
    )
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p1.id,
        inv_no="INV-B1",
        due=due,
        amount=Decimal("5000.00"),
    )

    p2, _ = _add_party(db_session, company_id=company.id, code="BLK-2", name="DNC Party")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p2.id,
        inv_no="INV-B2",
        due=due,
        amount=Decimal("5000.00"),
    )
    set_do_not_contact(
        db_session,
        company_id=company.id,
        party_id=p2.id,
        active=True,
        channel="all",
        reason="Do not contact",
        review_date=None,
        actor_user_id=manager.id,
        actor_role=manager.role.value,
    )

    p3, _ = _add_party(db_session, company_id=company.id, code="BLK-3", name="Disputed Party")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p3.id,
        inv_no="INV-B3",
        due=due,
        amount=Decimal("5000.00"),
        is_disputed=True,
    )

    p4, _ = _add_party(
        db_session,
        company_id=company.id,
        code="BLK-4",
        name="Invalid Contact Party",
        phone="not-a-phone",
        is_mobile=False,
        email="bad-email",
    )
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p4.id,
        inv_no="INV-B4",
        due=due,
        amount=Decimal("5000.00"),
    )
    db_session.commit()

    enq = enqueue_notifications_from_policy(db_session, company_id=company.id)
    assert enq.enqueued_queued_count == 0
    assert enq.enqueued_approval_count == 0
    queued_rows = list(db_session.execute(select(Notification)).scalars().all())
    assert queued_rows == []
    get_settings.cache_clear()


@pytest.mark.unit
def test_daily_summary_ai_numeric_grounding_and_fallback(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    company, _ = _seed_day6_company(db_session)
    p, _ = _add_party(db_session, company_id=company.id, code="SUM-1", name="Summary Co")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p.id,
        inv_no="INV-SUM-1",
        due=date(2026, 12, 1),
        amount=Decimal("33500.00"),
    )
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.ai_drafts_enabled = True
    db_session.commit()

    # Hallucinated summary with invented amount 99,999.00 must fail numeric validation -> fallback
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()

    bad_ai = StaticTestLLMAdapter(
        "Summary: total open balance is NPR 99,999.00 across 42 invoices."
    )
    summary = generate_and_deliver_daily_summary(
        db_session,
        company_id=company.id,
        summary_date=date(2026, 12, 5),
        send_email=True,
        use_ai=True,
        ai_adapter=bad_ai,
    )
    assert summary.ai_used is False
    assert "33,500.00" in summary.narrative_text
    assert "99,999.00" not in summary.narrative_text

    ok_check, errs = validate_summary_numbers(summary.narrative_text, summary.metrics_json)
    assert ok_check is True, errs
    get_settings.cache_clear()


@pytest.mark.integration
def test_detailed_health_approvals_and_suppression_rbac_api(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "sandbox")
    get_settings.cache_clear()
    company, _users = _seed_day6_company(db_session)
    p, c = _add_party(db_session, company_id=company.id, code="API-1", name="API High Co")
    _add_invoice(
        db_session,
        company_id=company.id,
        party_id=p.id,
        inv_no="INV-API-1",
        due=date.today() - timedelta(days=5),
        amount=Decimal("95000.00"),
    )
    sys_setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    sys_setting.last_successful_import_at = datetime.now(UTC) - timedelta(hours=1)
    sys_setting.last_agent_heartbeat_at = datetime.now(UTC) - timedelta(minutes=10)
    db_session.commit()
    enqueue_notifications_from_policy(db_session, company_id=company.id)
    task = db_session.execute(select(ApprovalTask)).scalar_one()

    # 1. Accounts Staff cannot approve or suppress contacts (403)
    staff_email, _, _, staff_pw = next(u for u in DEMO_USERS if u[2] == UserRole.ACCOUNTS_STAFF)
    staff_csrf = _login(client, staff_email, staff_pw)
    r_staff_app = client.post(
        f"/api/v1/approvals/{task.id}/decide",
        json={"action": "approve"},
        headers={"X-CSRF-Token": staff_csrf},
    )
    assert r_staff_app.status_code == 403
    r_staff_sup = client.patch(
        f"/api/v1/parties/{p.id}/contacts/{c.id}/suppression",
        json={"opted_out": True, "consent_status": "revoked", "reason": "Test opt out"},
        headers={"X-CSRF-Token": staff_csrf},
    )
    assert r_staff_sup.status_code == 403

    # 2. Supervisor Approver can defer & reject/approve + check health
    app_email, _, _, app_pw = next(u for u in DEMO_USERS if u[2] == UserRole.SUPERVISOR_APPROVER)
    app_csrf = _login(client, app_email, app_pw)
    r_defer = client.post(
        f"/api/v1/approvals/{task.id}/decide",
        json={
            "action": "defer",
            "comments": "Verify cheque clearing first",
            "deferred_until": (datetime.now(UTC) + timedelta(hours=12)).isoformat(),
        },
        headers={"X-CSRF-Token": app_csrf},
    )
    assert r_defer.status_code == 200
    assert r_defer.json()["decision"] == ApprovalDecision.DEFERRED.value

    # Detailed health check exposes all required components
    r_health = client.get("/api/v1/health/detailed")
    assert r_health.status_code == 200
    comp_names = {comp["name"] for comp in r_health.json()["components"]}
    assert {
        "api",
        "database",
        "redis",
        "sync_agent",
        "scheduler",
        "provider_whatsapp",
        "provider_sms",
        "provider_email",
        "disk",
    }.issubset(comp_names)

    # Escalate test via direct call
    task.decision = ApprovalDecision.PENDING
    task.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db_session.commit()
    esc = escalate_overdue_approvals(db_session, company_id=company.id)
    assert esc == 1
    get_settings.cache_clear()
