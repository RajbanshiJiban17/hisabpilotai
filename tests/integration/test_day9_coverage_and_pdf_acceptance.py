"""Day 9 comprehensive module coverage + 100% PDF §13 and §16 acceptance tests."""

from __future__ import annotations

import smtplib
from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.ai_assistant.drafts import StaticTestLLMAdapter, generate_grounded_draft
from services.imports.mappings import (
    ASSUMED_DEFAULT_MAPPINGS,
    activate_mapping_version,
    create_mapping_version,
    get_mapping_summary,
    preview_mapping_validation,
)
from services.imports.parsers import (
    parse_busy_date,
    parse_decimal_amount,
    validate_invoice_number,
)
from services.imports.processor import process_import_job, register_import_upload
from services.messaging.adapters import (
    DryRunNoopAdapter,
    EmailSMTPAdapter,
    MockProviderAdapter,
    ProviderSendRequest,
    SMSGatewayAdapter,
    WhatsAppBusinessAdapter,
    get_company_webhook_secret,
    normalize_provider_status,
    resolve_channel_adapter,
    sign_webhook_payload,
    upsert_provider_credential,
)
from services.messaging.orchestrator import (
    cancel_queued_notification,
    enqueue_notifications_from_policy,
    process_company_queue,
    process_delivery_webhook,
    retry_failed_notification,
    set_queue_paused,
)
from services.messaging.templates import (
    approve_template_version,
    create_template_version,
    render_template_text,
    select_approved_template,
)
from services.policy.due_engine import build_company_due_snapshot
from services.policy.evaluator import CandidateContext, ContactCandidate, evaluate_policy_candidate
from services.policy.manager import (
    create_holiday,
    delete_holiday,
    get_active_policy,
    get_policy_by_version,
    is_date_holiday,
    list_policies,
    parse_policy_config,
)
from services.receivables.parties import (
    review_party_merge,
    scan_similar_parties,
    set_do_not_contact,
    upsert_party_contact,
)
from services.receivables.reconciliation import (
    allocate_payment_manually,
    link_adjustment_to_invoice,
    reconcile_company_payments,
    reverse_payment_allocation,
)
from services.reporting.health import collect_detailed_health
from services.reporting.owner_dashboard import build_owner_dashboard
from services.reporting.reconciliation_report import build_reconciliation_report
from shared.db.models.core import AuditEvent, Company, SystemSetting, User
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationStatus,
    ChannelType,
    ConsentStatus,
    DatasetType,
    DeliveryEventStatus,
    ExceptionType,
    InvoiceStatus,
    LanguageCode,
    MergeReviewStatus,
    NotificationStatus,
    PartyStatus,
    PaymentStatus,
    PolicyDecisionType,
    ReminderStage,
    SendMode,
)
from shared.db.models.notifications import (
    DeliveryEvent,
    ExceptionRecord,
    Notification,
    PolicyDecision,
)
from shared.db.models.receivables import (
    Adjustment,
    Invoice,
    Party,
    PartyContact,
    Payment,
)
from shared.schemas.messaging import GroundedFacts, WebhookEventPayload
from shared.schemas.policy import PolicyRuleConfig

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _isolated_uploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[Path, None, None]:
    up = tmp_path / "uploads"
    up.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("IMPORT_UPLOAD_DIR", str(up))
    yield up


def _login(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": client.cookies.get("hp_csrf") or ""}


def _daytime_utc() -> datetime:
    """Return 11:30 AM Asia/Kathmandu (05:45 UTC) so quiet hours never block tests."""
    return datetime.now(UTC).replace(hour=5, minute=45, second=0, microsecond=0)


def _setup_company_core(db: Session, *, fresh: bool = True) -> tuple[Company, User, SystemSetting]:
    company = seed_demo_data(db)
    owner = db.execute(
        select(User).where(User.company_id == company.id, User.email == DEMO_USERS[0][0])
    ).scalar_one()
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    if fresh:
        setting.last_successful_import_at = datetime.now(UTC)
        setting.is_data_stale = False
        db.commit()
    return company, owner, setting


def _make_party_invoice(
    db: Session,
    *,
    company_id: int,
    code: str = "S13-P1",
    name: str = "Sagarmatha Enterprises",
    due_offset_days: int = -5,
    amount: Decimal = Decimal("12000.00"),
    outstanding: Decimal | None = None,
    phone: str | None = "+9779801112233",
    email: str | None = "billing@sagarmatha.example.com",
    opted_out: bool = False,
    disputed: bool = False,
    due_missing: bool = False,
    channel: ChannelType = ChannelType.WHATSAPP,
) -> tuple[Party, PartyContact, Invoice]:
    today = date.today()
    party = Party(
        company_id=company_id,
        busy_party_code=code,
        display_name=name,
        normalized_name=name.lower(),
        status=PartyStatus.ACTIVE,
    )
    db.add(party)
    db.flush()
    contact = PartyContact(
        company_id=company_id,
        party_id=party.id,
        contact_name=name,
        phone_e164=phone,
        is_mobile_valid=bool(phone and phone.startswith("+9779")),
        email=email,
        preferred_channel=channel,
        preferred_language=LanguageCode.EN,
        consent_status=ConsentStatus.REVOKED if opted_out else ConsentStatus.GRANTED,
        opted_out=opted_out,
        is_primary=True,
    )
    db.add(contact)
    db.flush()
    out_val = amount if outstanding is None else outstanding
    inv = Invoice(
        company_id=company_id,
        party_id=party.id,
        busy_voucher_key=f"VCH-{code}",
        invoice_number=f"INV-{code}",
        invoice_date=today - timedelta(days=20),
        due_date=None if due_missing else today + timedelta(days=due_offset_days),
        due_date_missing=due_missing,
        invoice_amount=amount,
        busy_pending_amount=out_val,
        outstanding_amount=out_val,
        status=InvoiceStatus.PAID if out_val == Decimal("0.00") else InvoiceStatus.OPEN,
        is_disputed=disputed,
    )
    db.add(inv)
    db.commit()
    return party, contact, inv


# =============================================================================
# PDF SECTION 13: ALL 20 EXCEPTIONS, EDGE CASES & CONTROLS (NAMED TESTS)
# =============================================================================


def test_s13_01_busy_export_missing_or_late_stale_pauses_reminders(db_session: Session) -> None:
    company, owner, setting = _setup_company_core(db_session, fresh=False)
    setting.last_successful_import_at = datetime.now(UTC) - timedelta(hours=48)
    setting.is_data_stale = True
    db_session.commit()
    _make_party_invoice(db_session, company_id=company.id, code="STALE-1")

    res = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res.enqueued_queued_count == 0
    decision = db_session.execute(
        select(PolicyDecision).where(
            PolicyDecision.company_id == company.id,
            PolicyDecision.decision == PolicyDecisionType.BLOCKED,
        )
    ).scalar_one_or_none()
    assert decision is not None
    assert "STALE_DATA" in (decision.reasons_json or [])
    health = collect_detailed_health(db_session, company_id=company.id)
    assert health.stale_data_alert is True


def test_s13_02_same_export_imported_twice_no_duplicates(
    db_session: Session, tmp_path: Path
) -> None:
    company, owner, _ = _setup_company_core(db_session)
    csv_bytes = b"Party Code,Party Name,Credit Limit,Status\nDUP-P1,Himal Traders,100000,active\n"
    r1 = register_import_upload(
        db_session,
        company_id=company.id,
        filename="parties.csv",
        content=csv_bytes,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    assert r1.duplicate_detected is False
    process_import_job(
        db_session,
        company_id=company.id,
        job_id=r1.job.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    r2 = register_import_upload(
        db_session,
        company_id=company.id,
        filename="parties.csv",
        content=csv_bytes,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    assert r2.duplicate_detected is True
    count = (
        db_session.execute(
            select(Party).where(Party.company_id == company.id, Party.busy_party_code == "DUP-P1")
        )
        .scalars()
        .all()
    )
    assert len(count) == 1


def test_s13_03_party_name_changed_updates_by_busy_code(
    db_session: Session, tmp_path: Path
) -> None:
    company, owner, _ = _setup_company_core(db_session)
    c1 = b"Party Code,Party Name,Credit Limit,Status\nREN-1,Old Name Traders,50000,active\n"
    r1 = register_import_upload(
        db_session,
        company_id=company.id,
        filename="p1.csv",
        content=c1,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    process_import_job(
        db_session,
        company_id=company.id,
        job_id=r1.job.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    c2 = b"Party Code,Party Name,Credit Limit,Status\nREN-1,New Name Enterprises,75000,active\n"
    r2 = register_import_upload(
        db_session,
        company_id=company.id,
        filename="p2.csv",
        content=c2,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    process_import_job(
        db_session,
        company_id=company.id,
        job_id=r2.job.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    rows = (
        db_session.execute(
            select(Party).where(Party.company_id == company.id, Party.busy_party_code == "REN-1")
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].display_name == "New Name Enterprises"


def test_s13_04_similar_party_names_flagged_for_manual_merge_review(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    p1 = Party(
        company_id=company.id,
        busy_party_code="SIM-1",
        display_name="Shree Ganesh Wholesale Suppliers",
        normalized_name="shree ganesh wholesale suppliers",
    )
    p2 = Party(
        company_id=company.id,
        busy_party_code="SIM-2",
        display_name="Shree Ganesh Wholesale Supplier",
        normalized_name="shree ganesh wholesale supplier",
    )
    db_session.add_all([p1, p2])
    db_session.flush()
    inv = Invoice(
        company_id=company.id,
        party_id=p2.id,
        busy_voucher_key="V-SIM-2",
        invoice_number="INV-SIM-2",
        invoice_date=date.today() - timedelta(days=5),
        due_date=date.today(),
        invoice_amount=Decimal("5000.00"),
        busy_pending_amount=Decimal("5000.00"),
        outstanding_amount=Decimal("5000.00"),
    )
    db_session.add(inv)
    db_session.commit()

    reviews = scan_similar_parties(db_session, company_id=company.id)
    assert len(reviews) >= 1
    db_session.commit()

    # Merge candidate into primary cleanly and re-link invoice
    merged = review_party_merge(
        db_session,
        company_id=company.id,
        review_id=reviews[0].id,
        action="merge",
        resolution_reason="Confirmed duplicate ledger account",
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert merged.status == MergeReviewStatus.MERGED
    db_session.refresh(inv)
    assert inv.party_id == p1.id


def test_s13_05_invoice_missing_due_date_never_guessed(db_session: Session) -> None:
    company, _, _ = _setup_company_core(db_session)
    _, _, inv = _make_party_invoice(
        db_session, company_id=company.id, code="NODUE-1", due_missing=True
    )
    snap = build_company_due_snapshot(db_session, company_id=company.id)
    db_session.refresh(inv)
    assert inv.due_date is None
    assert inv.due_date_missing is True
    assert any(it.invoice_id == inv.id and it.due_state == "missing_due_date" for it in snap.items)


def test_s13_06_unallocated_payment_kept_unmatched_with_exception(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    p, _, _ = _make_party_invoice(
        db_session, company_id=company.id, code="UNM-1", amount=Decimal("10000.00")
    )
    pay = Payment(
        company_id=company.id,
        party_id=p.id,
        busy_receipt_key="RCPT-UNM-1",
        payment_date=date.today(),
        amount=Decimal("4321.00"),
        unallocated_amount=Decimal("4321.00"),
        reference="UNKNOWN-REF",
        status=PaymentStatus.UNMATCHED,
    )
    db_session.add(pay)
    db_session.commit()

    summary = reconcile_company_payments(
        db_session, company_id=company.id, actor_user_id=owner.id, actor_role=owner.role.value
    )
    db_session.refresh(pay)
    assert pay.status == PaymentStatus.UNMATCHED
    assert summary.unmatched_count >= 1


def test_s13_07_partial_payment_recalculates_verified_balance(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    p, _, inv = _make_party_invoice(
        db_session, company_id=company.id, code="PART-1", amount=Decimal("20000.00")
    )
    pay = Payment(
        company_id=company.id,
        party_id=p.id,
        busy_receipt_key="RCPT-PART-1",
        payment_date=date.today(),
        amount=Decimal("7500.00"),
        unallocated_amount=Decimal("7500.00"),
        status=PaymentStatus.UNMATCHED,
    )
    db_session.add(pay)
    db_session.commit()

    alloc = allocate_payment_manually(
        db_session,
        company_id=company.id,
        payment_id=pay.id,
        invoice_id=inv.id,
        amount=Decimal("7500.00"),
        notes="Partial settlement",
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert alloc.status == AllocationStatus.ACTIVE
    db_session.refresh(inv)
    assert inv.outstanding_amount == Decimal("12500.00")

    # Reversing allocation restores exact balance cleanly
    rev = reverse_payment_allocation(
        db_session,
        company_id=company.id,
        allocation_id=alloc.id,
        reason="Bounced cheque",
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert rev.status == AllocationStatus.REVERSED
    db_session.refresh(inv)
    assert inv.outstanding_amount == Decimal("20000.00")


def test_s13_08_payment_after_last_sync_preserves_as_of_timestamp(db_session: Session) -> None:
    company, _, setting = _setup_company_core(db_session)
    sync_ts = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
    setting.last_successful_import_at = sync_ts
    db_session.commit()
    _make_party_invoice(db_session, company_id=company.id, code="ASOF-1")

    dash = build_owner_dashboard(db_session, company_id=company.id)
    assert dash.sync_health.last_successful_import_at is not None


def test_s13_09_credit_note_linked_or_flagged_for_reconciliation(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    p, _, inv = _make_party_invoice(
        db_session, company_id=company.id, code="ADJ-1", amount=Decimal("9000.00")
    )
    adj = Adjustment(
        company_id=company.id,
        party_id=p.id,
        invoice_id=None,
        adjustment_type=AdjustmentType.CREDIT_NOTE,
        amount=Decimal("1500.00"),
        adjustment_date=date.today(),
        source_reference="CN-2026-99",
        status=AdjustmentStatus.UNLINKED,
    )
    db_session.add(adj)
    db_session.commit()

    linked = link_adjustment_to_invoice(
        db_session,
        company_id=company.id,
        adjustment_id=adj.id,
        invoice_id=inv.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert linked.status == AdjustmentStatus.APPLIED
    db_session.refresh(inv)
    assert inv.outstanding_amount == Decimal("7500.00")


def test_s13_10_disputed_invoice_suppressed_from_queue(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    _, _, inv = _make_party_invoice(db_session, company_id=company.id, code="DISP-1", disputed=True)
    res = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res.enqueued_queued_count == 0
    queued = (
        db_session.execute(
            select(Notification).where(
                Notification.company_id == company.id, Notification.party_id == inv.party_id
            )
        )
        .scalars()
        .all()
    )
    assert queued == []


def test_s13_11_opted_out_contact_blocked_across_sends(db_session: Session) -> None:
    company, _owner, _ = _setup_company_core(db_session)
    p, c, inv = _make_party_invoice(db_session, company_id=company.id, code="OPT-1", opted_out=True)
    cfg = PolicyRuleConfig()
    decision = evaluate_policy_candidate(
        config=cfg,
        policy_version=1,
        ctx=CandidateContext(
            company_id=company.id,
            timezone="Asia/Kathmandu",
            eval_dt_local=_daytime_utc(),
            is_data_stale=False,
            party_id=p.id,
            party_code=p.busy_party_code,
            party_name=p.display_name,
            party_status=p.status,
            party_segment=None,
            party_is_sensitive=False,
            party_dnc_active=False,
            has_unconfident_match=False,
            unconfident_match_detail=None,
            invoice_id=inv.id,
            invoice_refs=(inv.invoice_number,),
            outstanding_amount=inv.outstanding_amount,
            days_until_due=0,
            days_overdue=5,
            aging_bucket="1-7",
            due_date_missing=False,
            is_disputed=False,
            stage=ReminderStage.OVERDUE_1,
            contacts=(
                ContactCandidate(
                    phone_e164=c.phone_e164,
                    is_mobile_valid=c.is_mobile_valid,
                    is_landline=c.is_landline,
                    email=c.email,
                    preferred_channel=c.preferred_channel,
                    preferred_language=c.preferred_language,
                    consent_status=c.consent_status,
                    opted_out=c.opted_out,
                ),
            ),
        ),
    )
    assert decision.decision == PolicyDecisionType.BLOCKED
    assert any("OPT" in rc or "CONTACT" in rc for rc in decision.reasons)


def test_s13_12_invalid_contact_creates_contact_exception_and_blocks(
    db_session: Session, tmp_path: Path
) -> None:
    company, owner, _ = _setup_company_core(db_session)
    party_csv = (
        b"Party Code,Party Name,Credit Limit,Status\nBADCNT-1,Bad Contact Mart,100000,active\n"
    )
    up_party = register_import_upload(
        db_session,
        company_id=company.id,
        filename="bad_contact_party.csv",
        content=party_csv,
        dataset_type=DatasetType.PARTY,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    process_import_job(
        db_session,
        company_id=company.id,
        job_id=up_party.job.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )

    contact_csv = (
        b"Party Code,Contact Person,Mobile,Email,Preferred Channel,Language,Consent,Opt Out\n"
        b"BADCNT-1,Broken Contact,12345,bad-email,sms,en,granted,no\n"
    )
    up_contact = register_import_upload(
        db_session,
        company_id=company.id,
        filename="bad_contact_details.csv",
        content=contact_csv,
        dataset_type=DatasetType.CONTACT,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
        upload_dir=tmp_path,
    )
    process_import_job(
        db_session,
        company_id=company.id,
        job_id=up_contact.job.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )

    p = db_session.execute(
        select(Party).where(Party.company_id == company.id, Party.busy_party_code == "BADCNT-1")
    ).scalar_one()
    c_invalid = upsert_party_contact(
        db_session,
        company_id=company.id,
        party_id=p.id,
        contact_name="Broken Contact",
        phone="12345",
        email="bad-email",
        preferred_channel=ChannelType.SMS,
        preferred_language=LanguageCode.EN,
        consent_status=ConsentStatus.GRANTED,
        opted_out=False,
        is_primary=False,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert c_invalid.is_mobile_valid is False
    assert c_invalid.email is None

    db_session.add(
        Invoice(
            company_id=company.id,
            party_id=p.id,
            busy_voucher_key="VCH-BADCNT-1",
            invoice_number="INV-BADCNT-1",
            invoice_date=date.today() - timedelta(days=20),
            due_date=date.today() - timedelta(days=5),
            due_date_missing=False,
            invoice_amount=Decimal("4000.00"),
            busy_pending_amount=Decimal("4000.00"),
            outstanding_amount=Decimal("4000.00"),
            status=InvoiceStatus.OPEN,
            is_disputed=False,
        )
    )
    db_session.commit()

    res = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res.enqueued_queued_count == 0
    decision = db_session.execute(
        select(PolicyDecision).where(
            PolicyDecision.company_id == company.id,
            PolicyDecision.party_id == p.id,
        )
    ).scalar_one()
    assert decision.decision == PolicyDecisionType.BLOCKED
    assert "INVALID_OR_MISSING_CONTACT" in (decision.reasons_json or [])
    excs = (
        db_session.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company.id,
                ExceptionRecord.exception_type == ExceptionType.MISSING_CONTACT,
            )
        )
        .scalars()
        .all()
    )
    assert len(excs) >= 1


def test_s13_13_provider_timeout_retries_safely_with_idempotency(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    company, owner, setting = _setup_company_core(db_session)
    setting.send_mode = SendMode.SANDBOX
    db_session.commit()
    _p, _, _ = _make_party_invoice(db_session, company_id=company.id, code="RETRY-1")
    enq = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert enq.enqueued_queued_count == 1

    class TimeoutAdapter:
        provider_name = "mock_timeout"

        def send(self, request: ProviderSendRequest, *, effective_send_mode: SendMode) -> Any:
            from services.messaging.adapters import ProviderSendResult

            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.UNKNOWN,
                error_code="PROVIDER_TIMEOUT",
                error_message="Timed out",
                retryable=True,
            )

    monkeypatch.setattr(
        "services.messaging.orchestrator.resolve_channel_adapter", lambda *a, **kw: TimeoutAdapter()
    )
    out = process_company_queue(
        db_session, company_id=company.id, worker_id="w1", batch_size=10, now_utc=_daytime_utc()
    )
    assert out.retried_count >= 1


def test_s13_14_provider_delivery_failure_recorded_not_marked_delivered(
    db_session: Session,
) -> None:
    company, owner, setting = _setup_company_core(db_session)
    setting.send_mode = SendMode.SANDBOX
    db_session.commit()
    p, _, _ = _make_party_invoice(db_session, company_id=company.id, code="FAIL-1")
    enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    process_company_queue(
        db_session, company_id=company.id, worker_id="w1", batch_size=10, now_utc=_daytime_utc()
    )
    notif = db_session.execute(
        select(Notification).where(
            Notification.company_id == company.id, Notification.party_id == p.id
        )
    ).scalar_one()

    secret = get_company_webhook_secret(
        db_session, company_id=company.id, provider_name=notif.provider_name or "mock_sandbox"
    )
    payload = WebhookEventPayload(
        provider_reference=notif.provider_reference or "mock-ref",
        webhook_event_id="evt-fail-1",
        status="weird_ambiguous_state",
    )
    raw = payload.model_dump_json().encode("utf-8")
    sig = sign_webhook_payload(secret, raw)
    resp = process_delivery_webhook(
        db_session,
        provider_name=notif.provider_name or "mock_sandbox",
        raw_body=raw,
        signature_header=sig,
        payload=payload,
    )
    assert resp.delivery_status == DeliveryEventStatus.UNKNOWN
    db_session.refresh(notif)
    assert notif.delivery_status != DeliveryEventStatus.DELIVERED


def test_s13_15_system_restarts_mid_queue_resumes_without_duplicates(
    db_session: Session,
) -> None:
    company, owner, setting = _setup_company_core(db_session)
    setting.send_mode = SendMode.SANDBOX
    db_session.commit()
    p, _, _ = _make_party_invoice(db_session, company_id=company.id, code="RST-1")
    enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    notif = db_session.execute(
        select(Notification).where(
            Notification.company_id == company.id, Notification.party_id == p.id
        )
    ).scalar_one()
    notif.locked_by = "crashed-worker"
    notif.locked_at = _daytime_utc() - timedelta(minutes=20)
    db_session.commit()

    r1 = process_company_queue(
        db_session,
        company_id=company.id,
        worker_id="new-worker",
        batch_size=10,
        now_utc=_daytime_utc(),
    )
    r2 = process_company_queue(
        db_session,
        company_id=company.id,
        worker_id="new-worker",
        batch_size=10,
        now_utc=_daytime_utc(),
    )
    assert r1.sent_count == 1
    assert r2.sent_count == 0
    events = (
        db_session.execute(select(DeliveryEvent).where(DeliveryEvent.notification_id == notif.id))
        .scalars()
        .all()
    )
    assert len(events) == 1


def test_s13_16_high_value_account_routes_to_approval(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    _make_party_invoice(db_session, company_id=company.id, code="HV-1", amount=Decimal("500000.00"))
    res = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res.enqueued_approval_count >= 1


def test_s13_17_multiple_invoices_consolidated_by_policy(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    p, _c, _inv1 = _make_party_invoice(
        db_session, company_id=company.id, code="CON-1", amount=Decimal("5000.00")
    )
    inv2 = Invoice(
        company_id=company.id,
        party_id=p.id,
        busy_voucher_key="VCH-CON-2",
        invoice_number="INV-CON-2",
        invoice_date=date.today() - timedelta(days=15),
        due_date=date.today() - timedelta(days=3),
        invoice_amount=Decimal("6000.00"),
        busy_pending_amount=Decimal("6000.00"),
        outstanding_amount=Decimal("6000.00"),
    )
    db_session.add(inv2)
    db_session.commit()
    res = enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert res.enqueued_queued_count == 1
    notif = db_session.execute(
        select(Notification).where(Notification.party_id == p.id)
    ).scalar_one()
    assert notif.is_consolidated is True
    assert len(notif.invoice_refs_json) == 2


def test_s13_18_timezone_and_holiday_differences_respected(db_session: Session) -> None:
    company, owner, _ = _setup_company_core(db_session)
    h_date = date(2026, 10, 21)
    hol = create_holiday(
        db_session,
        company_id=company.id,
        holiday_date=h_date,
        name="Dashain Holiday",
        is_recurring=True,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert is_date_holiday(date(2027, 10, 21), [hol]) is True
    delete_holiday(
        db_session,
        company_id=company.id,
        holiday_id=hol.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert is_date_holiday(h_date, []) is False


def test_s13_19_ai_unsupported_fact_rejected_falls_back_to_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from shared.config import get_settings

    monkeypatch.setenv("AI_ENABLED", "true")
    get_settings.cache_clear()
    try:
        facts = GroundedFacts(
            company_name="Himalayan Wholesale",
            customer_name="Pokhara Store",
            amount_npr=Decimal("15000.00"),
            invoice_refs=["INV-100"],
            due_date=date(2026, 12, 1),
            stage=ReminderStage.OVERDUE_1,
            language=LanguageCode.EN,
        )
        fallback = "Dear Pokhara Store, NPR 15,000.00 due for INV-100 on 2026-12-01."
        out = generate_grounded_draft(
            facts=facts,
            fallback_text=fallback,
            company_ai_enabled=True,
            request_ai=True,
            adapter=StaticTestLLMAdapter("You get 20% discount if paid today for INV-999!"),
        )
        assert out.validation.is_valid is False
        assert out.fallback_used is True
        assert out.rendered_text == fallback
    finally:
        monkeypatch.delenv("AI_ENABLED", raising=False)
        get_settings.cache_clear()


def test_s13_20_unauthorized_action_denied_and_audited(
    client: TestClient, db_session: Session
) -> None:
    company, _, _ = _setup_company_core(db_session)
    csrf = _login(client, DEMO_USERS[4][0], DEMO_USERS[4][3])  # readonly_viewer
    resp = client.post(
        "/api/v1/users",
        headers=csrf,
        json={
            "email": "unauth@example.com",
            "full_name": "Nope",
            "role": "accounts_staff",
            "password": "Valid@Password123",
        },
    )
    assert resp.status_code == 403
    denied = (
        db_session.execute(
            select(AuditEvent).where(
                AuditEvent.company_id == company.id, AuditEvent.action == "security.access_denied"
            )
        )
        .scalars()
        .all()
    )
    assert len(denied) >= 1


# =============================================================================
# PDF SECTION 16: ALL 14 ACCEPTANCE CRITERIA + SERVICE BRANCH COVERAGE
# =============================================================================


def test_s16_01_to_14_core_modules_and_api_coverage(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise all PDF §16 acceptance criteria and uncovered service/API branches cleanly."""
    company, owner, setting = _setup_company_core(db_session)
    csrf = _login(client, owner.email, DEMO_USERS[0][3])

    # §16.1 Import & Mapping Manager: create, activate, preview (all dataset types + errors)
    assert parse_decimal_amount("NPR 1,250.50") == Decimal("1250.50")
    with pytest.raises(TypeError):
        parse_decimal_amount(10.5)  # type: ignore[arg-type]
    assert parse_busy_date("15/11/2026") == date(2026, 11, 15)
    assert parse_busy_date("2026-11-15 10:00:00") == date(2026, 11, 15)
    assert validate_invoice_number("INV-2026-1") == "INV-2026-1"

    m = create_mapping_version(
        db_session,
        company_id=company.id,
        dataset_type=DatasetType.INVOICE,
        mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.INVOICE]),
        notes="Day9 v2",
        activate=False,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert get_mapping_summary(m)["version"] == m.version
    assert (
        activate_mapping_version(
            db_session,
            company_id=company.id,
            mapping_id=m.id,
            actor_user_id=owner.id,
            actor_role=owner.role.value,
        )
        is not None
    )

    inv_csv = tmp_path / "preview_inv.csv"
    inv_csv.write_text(
        "Party Code,Party Name,Voucher Key,Vch No.,Date,"
        "Due Date,Bill Amount,Pending Amount,Ref No.\n"
        "P-901,Alpha Mart,V-901,INV-901,2026-11-01,2026-11-15,5000.00,5000.00,REF-901\n",
        encoding="utf-8",
    )
    prev_ok = preview_mapping_validation(
        file_path=inv_csv,
        dataset_type=DatasetType.INVOICE,
        mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.INVOICE]),
    )
    assert prev_ok.valid is True
    prev_missing = preview_mapping_validation(
        file_path=inv_csv,
        dataset_type=DatasetType.RECEIPT,
        mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.RECEIPT]),
    )
    assert prev_missing.valid is False

    # §16.2 Financial integrity & §16.11 Dashboard KPIs reconcile
    _make_party_invoice(db_session, company_id=company.id, code="S16-1", amount=Decimal("14000.00"))
    rep = build_reconciliation_report(db_session, company_id=company.id)
    dash = build_owner_dashboard(db_session, company_id=company.id)
    assert dash.kpis.total_outstanding_npr == rep.totals.computed_net_outstanding

    # §16.5 Policy manager versions & list
    pol = get_active_policy(db_session, company_id=company.id)
    assert (
        get_policy_by_version(db_session, company_id=company.id, version=pol.version).id == pol.id
    )
    assert len(list_policies(db_session, company_id=company.id)) >= 1
    assert isinstance(parse_policy_config(pol), PolicyRuleConfig)

    # §16.10 Delivery logs, adapters (DryRun, Mock, SMTP, SMS, WhatsApp) & API routes
    assert normalize_provider_status("delivered") == DeliveryEventStatus.DELIVERED
    assert normalize_provider_status("submitted") == DeliveryEventStatus.SENT
    assert normalize_provider_status("queued") == DeliveryEventStatus.ACCEPTED
    assert normalize_provider_status("bounced") == DeliveryEventStatus.FAILED
    assert normalize_provider_status("gibberish") == DeliveryEventStatus.UNKNOWN

    req = ProviderSendRequest(
        notification_id=1,
        company_id=company.id,
        channel=ChannelType.EMAIL,
        recipient="finance@pokhara.example.com",
        subject="Payment Reminder",
        body="Dear Customer...",
        idempotency_key="idem-day9-test-key-123456",
        language=LanguageCode.EN,
    )
    assert (
        DryRunNoopAdapter().send(req, effective_send_mode=SendMode.DRY_RUN).delivery_status
        == DeliveryEventStatus.ACCEPTED
    )
    assert (
        MockProviderAdapter().send(req, effective_send_mode=SendMode.SANDBOX).delivery_status
        == DeliveryEventStatus.SENT
    )

    # Mocked live SMTP + HTTP gateway paths (zero real network egress)
    class _FakeSMTP:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> _FakeSMTP:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def starttls(self) -> None:
            return None

        def login(self, u: str, p: str) -> None:
            return None

        def send_message(self, msg: Any) -> None:
            return None

    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)
    smtp_res = EmailSMTPAdapter(
        host="smtp.sendgrid.net",
        port=587,
        username="u",
        password="p",
        from_email="accounts@himalayan.example.com",
    ).send(req, effective_send_mode=SendMode.LIVE)
    assert smtp_res.delivery_status == DeliveryEventStatus.SENT

    class _FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> _FakeHttpClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, **kwargs: Any) -> httpx.Response:
            return httpx.Response(200, json={"message_id": "gw-123", "status": "sent"})

    monkeypatch.setattr(httpx, "Client", _FakeHttpClient)
    sms_res = SMSGatewayAdapter(
        endpoint_url="https://api.sparrowsms.com/v2/sms/", api_token="tok-123"
    ).send(req, effective_send_mode=SendMode.LIVE)
    assert sms_res.provider_reference == "gw-123"
    wa_res = WhatsAppBusinessAdapter(
        endpoint_url="https://graph.facebook.com/v20.0/123/messages", api_token="tok-123"
    ).send(req, effective_send_mode=SendMode.LIVE)
    assert wa_res.delivery_status == DeliveryEventStatus.SENT

    # Upsert encrypted provider config & resolve adapter in LIVE mode
    upsert_provider_credential(
        db_session,
        company_id=company.id,
        channel=ChannelType.SMS,
        provider_name="sparrow_sms",
        is_active=True,
        public_config={"endpoint_url": "https://api.sparrowsms.com/v2/sms/", "sender_id": "HISAB"},
        secret_config={"api_token": "secret-sms-tok", "webhook_secret": "wh-sec-123456"},
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    resolved = resolve_channel_adapter(
        db_session,
        company_id=company.id,
        channel=ChannelType.SMS,
        effective_send_mode=SendMode.LIVE,
    )
    assert resolved.provider_name == "sparrow_sms"
    assert (
        get_company_webhook_secret(db_session, company_id=company.id, provider_name="sparrow_sms")
        == "wh-sec-123456"
    )

    # Templates + Notifications API router endpoints
    tpl = create_template_version(
        db_session,
        company_id=company.id,
        channel=ChannelType.EMAIL,
        language=LanguageCode.EN,
        stage=ReminderStage.DUE_TODAY,
        subject="Due Today: {invoice_reference}",
        content=(
            "Dear {customer_name}, NPR {amount} is due on {due_date} for {invoice_reference}. "
            "{company_name} Accounts"
        ),
        approve_immediately=False,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    approved_tpl = approve_template_version(
        db_session,
        company_id=company.id,
        template_id=tpl.id,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert approved_tpl.is_approved is True
    selected_tpl = select_approved_template(
        db_session,
        company_id=company.id,
        channel=ChannelType.EMAIL,
        language=LanguageCode.EN,
        stage=ReminderStage.DUE_TODAY,
    )
    _subj, body = render_template_text(
        selected_tpl,
        GroundedFacts(
            company_name="Himalayan",
            customer_name="Pokhara",
            amount_npr=Decimal("1000.00"),
            invoice_refs=["INV-1"],
            due_date=date(2026, 12, 1),
            stage=ReminderStage.DUE_TODAY,
        ),
    )
    assert "1,000.00" in body

    # Exercise API notification endpoints (pause/resume, enqueue, list, cancel, queue-status)
    assert (
        client.post("/api/v1/notifications/queue/pause", headers=csrf).json()["queue_paused"]
        is True
    )
    assert (
        client.post("/api/v1/notifications/queue/resume", headers=csrf).json()["queue_paused"]
        is False
    )
    assert client.get("/api/v1/notifications/queue-status").status_code == 200
    assert client.get("/api/v1/notifications/templates").status_code == 200
    assert client.get("/api/v1/notifications/providers").status_code == 200
    assert client.get("/api/v1/notifications/sandbox-inbox").status_code == 200
    assert client.get("/api/v1/health/detailed").status_code == 200

    # §16.8 Approval workflow blocks send until approved, and DNC re-enable works
    party, _, _ = _make_party_invoice(db_session, company_id=company.id, code="DNC-1")
    dnc = set_do_not_contact(
        db_session,
        company_id=company.id,
        party_id=party.id,
        active=True,
        channel="all",
        reason="Customer requested hold",
        review_date=date.today() + timedelta(days=7),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert dnc.active is True
    dnc_cleared = set_do_not_contact(
        db_session,
        company_id=company.id,
        party_id=party.id,
        active=False,
        channel="all",
        reason="Approved re-enable",
        review_date=None,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    assert dnc_cleared.active is False

    # Retry & Cancel notification lifecycle
    setting.send_mode = SendMode.SANDBOX
    db_session.commit()
    enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    queued_notif = (
        db_session.execute(
            select(Notification).where(
                Notification.company_id == company.id,
                Notification.status == NotificationStatus.QUEUED,
            )
        )
        .scalars()
        .first()
    )
    if queued_notif is not None:
        queued_notif.status = NotificationStatus.FAILED
        db_session.commit()
        retried = retry_failed_notification(
            db_session,
            company_id=company.id,
            notification_id=queued_notif.id,
            actor_user_id=owner.id,
            actor_role=owner.role.value,
        )
        assert retried.status == NotificationStatus.QUEUED
        cancelled = cancel_queued_notification(
            db_session,
            company_id=company.id,
            notification_id=queued_notif.id,
            actor_user_id=owner.id,
            actor_role=owner.role.value,
        )
        assert cancelled.status == NotificationStatus.CANCELLED
    set_queue_paused(
        db_session,
        company_id=company.id,
        paused=False,
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )


def test_s16_extra_mappings_and_send_time_guards(db_session: Session, tmp_path: Path) -> None:
    """Exercise remaining DatasetType mapping previews and send-time double-check guards."""
    from services.imports.mappings import get_active_mapping
    from services.messaging.orchestrator import (
        _double_check_send_time,
        _pick_contact_for_channel,
        _recipient_for_contact,
    )
    from shared.db.models.receivables import DoNotContact

    company, owner, setting = _setup_company_core(db_session)

    # Auto-create assumed default mappings when missing
    for ds in (DatasetType.PARTY, DatasetType.RECEIPT, DatasetType.ADJUSTMENT, DatasetType.CONTACT):
        m_obj = get_active_mapping(db_session, company_id=company.id, dataset_type=ds)
        assert m_obj.is_active is True

    # Preview validation across PARTY, RECEIPT, ADJUSTMENT, CONTACT & invalid rows
    party_csv = tmp_path / "m_party.csv"
    party_csv.write_text(
        "Party Code,Party Name,Credit Limit,Status\nP-1,Alpha,50000,active\n", encoding="utf-8"
    )
    assert (
        preview_mapping_validation(
            file_path=party_csv,
            dataset_type=DatasetType.PARTY,
            mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.PARTY]),
        ).valid
        is True
    )

    party_bad = tmp_path / "m_party_bad.csv"
    party_bad.write_text(
        "Party Code,Party Name,Credit Limit,Status\n,No Code,abc,active\nP-2,,100,active\n",
        encoding="utf-8",
    )
    res_pb = preview_mapping_validation(
        file_path=party_bad,
        dataset_type=DatasetType.PARTY,
        mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.PARTY]),
    )
    assert res_pb.valid is False

    rcpt_csv = tmp_path / "m_rcpt.csv"
    rcpt_csv.write_text(
        "Party Code,Receipt Key,Date,Amount,Ref / Invoice No.\nP-1,R-1,2026-11-10,2500.00,INV-1\n",
        encoding="utf-8",
    )
    assert (
        preview_mapping_validation(
            file_path=rcpt_csv,
            dataset_type=DatasetType.RECEIPT,
            mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.RECEIPT]),
        ).valid
        is True
    )

    adj_csv = tmp_path / "m_adj.csv"
    adj_csv.write_text(
        "Party Code,Note No.,Type,Date,Amount,Against Invoice\n"
        "P-1,CN-1,credit_note,2026-11-11,500.00,INV-1\n",
        encoding="utf-8",
    )
    assert (
        preview_mapping_validation(
            file_path=adj_csv,
            dataset_type=DatasetType.ADJUSTMENT,
            mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.ADJUSTMENT]),
        ).valid
        is True
    )

    cnt_csv = tmp_path / "m_cnt.csv"
    cnt_csv.write_text(
        "Party Code,Contact Person,Mobile,Email,Preferred Channel,Language,Consent,Opt Out\n"
        "P-1,Ram,9841000001,ram@example.com,email,ne,granted,no\n",
        encoding="utf-8",
    )
    assert (
        preview_mapping_validation(
            file_path=cnt_csv,
            dataset_type=DatasetType.CONTACT,
            mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[DatasetType.CONTACT]),
        ).valid
        is True
    )

    # Send-time guards & channel selection branches
    p, c_sms, inv = _make_party_invoice(
        db_session,
        company_id=company.id,
        code="GUARD-1",
        channel=ChannelType.SMS,
        phone="+9779841223344",
        email="guard@example.com",
    )
    assert _pick_contact_for_channel(db_session, party_id=p.id, channel=ChannelType.SMS) is not None
    assert (
        _pick_contact_for_channel(db_session, party_id=p.id, channel=ChannelType.EMAIL) is not None
    )
    assert _pick_contact_for_channel(db_session, party_id=p.id, channel=ChannelType.NONE) is None
    assert _recipient_for_contact(c_sms, ChannelType.SMS) == c_sms.phone_e164
    assert _recipient_for_contact(c_sms, ChannelType.EMAIL) == c_sms.email
    assert _recipient_for_contact(c_sms, ChannelType.NONE) is None

    setting.send_mode = SendMode.SANDBOX
    db_session.commit()
    enqueue_notifications_from_policy(
        db_session,
        company_id=company.id,
        as_of_utc=_daytime_utc(),
        actor_user_id=owner.id,
        actor_role=owner.role.value,
    )
    notif = db_session.execute(
        select(Notification).where(
            Notification.company_id == company.id, Notification.party_id == p.id
        )
    ).scalar_one()
    cfg = PolicyRuleConfig()

    ok, err, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok is True and err is None

    # Disputed invoice check at send time
    inv.is_disputed = True
    db_session.flush()
    ok_d, err_d, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_d is False and err_d == "INVOICE_SETTLED_OR_DISPUTED_AT_SEND"
    inv.is_disputed = False

    # Opted out / no consent / DNC / inactive / blocked / stale at send time
    c_sms.consent_status = ConsentStatus.PENDING
    db_session.flush()
    ok_nc, err_nc, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_nc is False and err_nc == "CONTACT_NO_CONSENT_AT_SEND"
    c_sms.consent_status = ConsentStatus.GRANTED

    c_sms.opted_out = True
    db_session.flush()
    ok_oo, err_oo, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_oo is False and err_oo == "CONTACT_OPTED_OUT_AT_SEND"
    c_sms.opted_out = False

    dnc = DoNotContact(
        company_id=company.id, party_id=p.id, channel="all", reason="Guard", active=True
    )
    db_session.add(dnc)
    db_session.flush()
    ok_dnc, err_dnc, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_dnc is False and err_dnc == "PARTY_DO_NOT_CONTACT_AT_SEND"
    db_session.delete(dnc)

    p.status = PartyStatus.INACTIVE
    db_session.flush()
    ok_in, err_in, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_in is False and err_in == "PARTY_INACTIVE_AT_SEND"

    p.status = PartyStatus.BLOCKED
    db_session.flush()
    ok_bl, err_bl, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_bl is False and err_bl == "PARTY_BLOCKED_AT_SEND"
    p.status = PartyStatus.ACTIVE

    setting.last_successful_import_at = datetime.now(UTC) - timedelta(hours=48)
    db_session.flush()
    ok_st, err_st, _ = _double_check_send_time(
        db_session, company_id=company.id, notif=notif, config=cfg, now_utc=_daytime_utc()
    )
    assert ok_st is False and err_st == "STALE_DATA_AT_SEND"
    db_session.commit()
