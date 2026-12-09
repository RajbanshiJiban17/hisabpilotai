"""Day 7 integration & performance tests: KPI ground truth, pagination, CSV export, & 10k perf."""

from __future__ import annotations

import statistics
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.reporting.reconciliation_report import build_reconciliation_report
from shared.db.models.core import Company, SystemSetting
from shared.db.models.enums import (
    AllocationMethod,
    AllocationStatus,
    ApprovalDecision,
    ChannelType,
    ConfidenceLevel,
    ConsentStatus,
    DatasetType,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    ImportStatus,
    InvoiceStatus,
    LanguageCode,
    NotificationStatus,
    PartyStatus,
    PaymentStatus,
    PolicyDecisionType,
    ReminderStage,
    UserRole,
)
from shared.db.models.notifications import (
    ApprovalTask,
    ExceptionRecord,
    Notification,
    Policy,
    PolicyDecision,
)
from shared.db.models.receivables import (
    ImportJob,
    Invoice,
    Party,
    PartyContact,
    Payment,
    PaymentAllocation,
)


def _login(client: TestClient, email: str, password: str) -> None:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text


@pytest.mark.integration
def test_owner_dashboard_kpis_and_paged_apis_match_db_ground_truth(
    client: TestClient, db_session: Session
) -> None:
    """Every KPI, ageing bucket, funnel count, top debtor & paged total equals DB ground truth."""
    seed_demo_data(db_session)
    company = db_session.execute(select(Company)).scalar_one()
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    now = datetime.now(UTC)
    setting.last_successful_import_at = now - timedelta(hours=2)
    setting.last_agent_heartbeat_at = now - timedelta(minutes=15)
    setting.is_data_stale = False

    today = date(2026, 12, 8)

    p1 = Party(
        company_id=company.id,
        busy_party_code="D7-P1",
        display_name="Sagarmatha Traders",
        normalized_name="sagarmatha traders",
        status=PartyStatus.ACTIVE,
    )
    p2 = Party(
        company_id=company.id,
        busy_party_code="D7-P2",
        display_name="Annapurna Distributors",
        normalized_name="annapurna distributors",
        status=PartyStatus.ACTIVE,
    )
    db_session.add_all([p1, p2])
    db_session.flush()

    c1 = PartyContact(
        company_id=company.id,
        party_id=p1.id,
        phone_e164="+9779801234567",
        is_mobile_valid=True,
        preferred_channel=ChannelType.WHATSAPP,
        preferred_language=LanguageCode.EN,
        consent_status=ConsentStatus.GRANTED,
        is_primary=True,
    )
    db_session.add(c1)
    db_session.flush()

    # Seed bills across all buckets + paid + disputed
    bills = [
        # due today: 10000.00
        Invoice(
            company_id=company.id,
            party_id=p1.id,
            busy_voucher_key="D7-V1",
            invoice_number="INV-TODAY",
            invoice_date=today - timedelta(days=10),
            due_date=today,
            invoice_amount=Decimal("10000.00"),
            busy_pending_amount=Decimal("10000.00"),
            outstanding_amount=Decimal("10000.00"),
            status=InvoiceStatus.OPEN,
        ),
        # upcoming within 7d (+3d): 5000.00
        Invoice(
            company_id=company.id,
            party_id=p1.id,
            busy_voucher_key="D7-V2",
            invoice_number="INV-UP7",
            invoice_date=today - timedelta(days=5),
            due_date=today + timedelta(days=3),
            invoice_amount=Decimal("5000.00"),
            busy_pending_amount=Decimal("5000.00"),
            outstanding_amount=Decimal("5000.00"),
            status=InvoiceStatus.OPEN,
        ),
        # upcoming outside 7d (+12d): 7000.00 (still in "upcoming" bucket, outside 7d window!)
        Invoice(
            company_id=company.id,
            party_id=p2.id,
            busy_voucher_key="D7-V3",
            invoice_number="INV-UP12",
            invoice_date=today - timedelta(days=2),
            due_date=today + timedelta(days=12),
            invoice_amount=Decimal("7000.00"),
            busy_pending_amount=Decimal("7000.00"),
            outstanding_amount=Decimal("7000.00"),
            status=InvoiceStatus.OPEN,
        ),
        # overdue 1-7 (-4d): 12000.00
        Invoice(
            company_id=company.id,
            party_id=p1.id,
            busy_voucher_key="D7-V4",
            invoice_number="INV-OD4",
            invoice_date=today - timedelta(days=20),
            due_date=today - timedelta(days=4),
            invoice_amount=Decimal("12000.00"),
            busy_pending_amount=Decimal("12000.00"),
            outstanding_amount=Decimal("12000.00"),
            status=InvoiceStatus.OPEN,
        ),
        # overdue 60+ (-75d): 25000.00 (disputed)
        Invoice(
            company_id=company.id,
            party_id=p2.id,
            busy_voucher_key="D7-V5",
            invoice_number="INV-OD75",
            invoice_date=today - timedelta(days=90),
            due_date=today - timedelta(days=75),
            invoice_amount=Decimal("25000.00"),
            busy_pending_amount=Decimal("25000.00"),
            outstanding_amount=Decimal("25000.00"),
            is_disputed=True,
            dispute_reason="Rate difference",
            status=InvoiceStatus.DISPUTED,
        ),
        # missing due date: 3000.00
        Invoice(
            company_id=company.id,
            party_id=p2.id,
            busy_voucher_key="D7-V6",
            invoice_number="INV-NODUE",
            invoice_date=today - timedelta(days=3),
            due_date=None,
            due_date_missing=True,
            invoice_amount=Decimal("3000.00"),
            busy_pending_amount=Decimal("3000.00"),
            outstanding_amount=Decimal("3000.00"),
            status=InvoiceStatus.OPEN,
        ),
        # paid bill: 0.00 outstanding (must NOT be counted as open)
        Invoice(
            company_id=company.id,
            party_id=p1.id,
            busy_voucher_key="D7-V7",
            invoice_number="INV-PAID",
            invoice_date=today - timedelta(days=15),
            due_date=today - timedelta(days=1),
            invoice_amount=Decimal("8000.00"),
            busy_pending_amount=Decimal("0.00"),
            outstanding_amount=Decimal("0.00"),
            status=InvoiceStatus.PAID,
        ),
    ]
    db_session.add_all(bills)
    db_session.flush()

    pay = Payment(
        company_id=company.id,
        party_id=p1.id,
        busy_receipt_key="D7-RCPT-1",
        payment_date=today,
        amount=Decimal("10000.00"),
        unallocated_amount=Decimal("2000.00"),
        is_advance=True,
        status=PaymentStatus.PARTIAL,
    )
    db_session.add(pay)
    db_session.flush()
    db_session.add(
        PaymentAllocation(
            company_id=company.id,
            payment_id=pay.id,
            invoice_id=bills[6].id,
            allocated_amount=Decimal("8000.00"),
            matching_method=AllocationMethod.EXACT_REF,
            confidence_level=ConfidenceLevel.EXACT,
            status=AllocationStatus.ACTIVE,
        )
    )

    policy = db_session.execute(
        select(Policy).where(Policy.company_id == company.id, Policy.is_active.is_(True))
    ).scalar_one()
    dec = PolicyDecision(
        company_id=company.id,
        policy_id=policy.id,
        policy_version=policy.version,
        party_id=p1.id,
        invoice_id=bills[0].id,
        stage=ReminderStage.DUE_TODAY,
        decision=PolicyDecisionType.ELIGIBLE,
        reasons_json=["ELIGIBLE"],
        input_snapshot_json={},
    )
    db_session.add(dec)
    db_session.flush()

    n_sent = Notification(
        company_id=company.id,
        party_id=p1.id,
        contact_id=c1.id,
        policy_decision_id=dec.id,
        invoice_refs_json=["INV-TODAY"],
        channel=ChannelType.WHATSAPP,
        stage=ReminderStage.DUE_TODAY,
        language=LanguageCode.EN,
        content_snapshot="Reminder due today NPR 10000.00",
        idempotency_key="d7-k1",
        scheduled_at=now,
        sent_at=now,
        status=NotificationStatus.SENT,
    )
    n_app = Notification(
        company_id=company.id,
        party_id=p1.id,
        contact_id=c1.id,
        policy_decision_id=dec.id,
        invoice_refs_json=["INV-OD4"],
        channel=ChannelType.WHATSAPP,
        stage=ReminderStage.OVERDUE_1,
        language=LanguageCode.EN,
        content_snapshot="Approval pending reminder",
        idempotency_key="d7-k2",
        scheduled_at=now,
        status=NotificationStatus.AWAITING_APPROVAL,
    )
    db_session.add_all([n_sent, n_app])
    db_session.flush()

    db_session.add(
        ApprovalTask(
            company_id=company.id,
            notification_id=n_app.id,
            trigger_reason="TEST_RULE",
            decision=ApprovalDecision.PENDING,
        )
    )
    db_session.add(
        ExceptionRecord(
            company_id=company.id,
            exception_type=ExceptionType.DISPUTED_BALANCE,
            linked_entity_type="invoice",
            linked_entity_id=str(bills[4].id),
            severity=ExceptionSeverity.HIGH,
            status=ExceptionStatus.OPEN,
            details="Rate difference",
        )
    )
    db_session.add(
        ImportJob(
            company_id=company.id,
            dataset_type=DatasetType.INVOICE,
            source_file="bad.csv",
            file_checksum="hashbad",
            status=ImportStatus.FAILED,
        )
    )
    db_session.commit()

    owner_email, _, _, owner_pw = next(u for u in DEMO_USERS if u[2] == UserRole.OWNER_ADMIN)
    _login(client, owner_email, owner_pw)

    r_dash = client.get(
        f"/api/v1/reports/owner-dashboard?upcoming_days=7&as_of_date={today.isoformat()}"
    )
    assert r_dash.status_code == 200, r_dash.text
    dash = r_dash.json()

    reconciliation = build_reconciliation_report(
        db_session, company_id=company.id, as_of_date=today
    )
    kpis = dash["kpis"]
    # Ground truth total = 10000+5000+7000+12000+25000+3000 = 62000.00 across 6 open bills
    assert Decimal(kpis["total_outstanding_npr"]) == Decimal("62000.00")
    assert Decimal(kpis["total_outstanding_npr"]) == reconciliation.totals.computed_net_outstanding
    assert kpis["open_invoices_count"] == 6
    assert Decimal(kpis["due_today_npr"]) == Decimal("10000.00")
    assert kpis["due_today_count"] == 1
    assert Decimal(kpis["upcoming_due_npr"]) == Decimal("5000.00")
    assert kpis["upcoming_due_count"] == 1
    assert Decimal(kpis["overdue_npr"]) == Decimal("37000.00")
    assert kpis["overdue_count"] == 2
    assert Decimal(kpis["due_date_missing_npr"]) == Decimal("3000.00")
    assert kpis["due_date_missing_count"] == 1
    assert kpis["open_exceptions_count"] == 1
    assert kpis["pending_approvals_count"] == 1
    assert kpis["failed_imports_count"] == 1

    # Verify top debtors ordering: Annapurna (35000) > Sagarmatha (27000)
    assert dash["top_debtors"][0]["party_id"] == p2.id
    assert Decimal(dash["top_debtors"][0]["outstanding_npr"]) == Decimal("35000.00")
    assert dash["top_debtors"][1]["party_id"] == p1.id
    assert Decimal(dash["top_debtors"][1]["outstanding_npr"]) == Decimal("27000.00")

    # Reminder funnel counts match DB
    assert dash["reminder_funnel"]["sent"] == 1
    assert dash["reminder_funnel"]["awaiting_approval"] == 1

    # Server-paginated invoices & aging filter + CSV export check
    r_inv_paged = client.get(
        f"/api/v1/invoices/paged?aging_bucket=60%2B&as_of_date={today.isoformat()}&page=1&page_size=10"
    )
    assert r_inv_paged.status_code == 200
    inv_p = r_inv_paged.json()
    assert inv_p["total"] == 1
    assert inv_p["items"][0]["invoice_number"] == "INV-OD75"
    assert Decimal(inv_p["summary"]["total_outstanding_npr"]) == Decimal("25000.00")

    r_csv = client.get(f"/api/v1/invoices/export?as_of_date={today.isoformat()}")
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    assert "INV-OD75" in r_csv.text

    # Party detail includes reminder history & ledger_totals
    r_party_detail = client.get(f"/api/v1/parties/{p1.id}")
    assert r_party_detail.status_code == 200
    p_det = r_party_detail.json()
    assert len(p_det["notifications"]) == 2
    assert Decimal(p_det["ledger_totals"]["total_outstanding"]) == Decimal("27000.00")


@pytest.mark.integration
def test_day7_10000_invoices_p95_under_300ms_and_explain_uses_indexes(
    client: TestClient, db_session: Session
) -> None:
    """With 10,500+ invoices, owner dashboard & paged APIs meet p95 < 300ms and use DB indexes."""
    seed_demo_data(db_session)
    company = db_session.execute(select(Company)).scalar_one()

    # Bulk insert 250 parties
    party_rows = [
        {
            "company_id": company.id,
            "busy_party_code": f"P10K-{i:04d}",
            "display_name": f"Scale Wholesale Partner {i}",
            "normalized_name": f"scale wholesale partner {i}",
            "status": PartyStatus.ACTIVE,
            "credit_limit": Decimal("500000.00"),
            "currency": "NPR",
            "is_sensitive": False,
        }
        for i in range(250)
    ]
    db_session.execute(insert(Party), party_rows)
    db_session.commit()
    party_ids = list(
        db_session.execute(select(Party.id).where(Party.company_id == company.id))
        .scalars()
        .all()
    )

    # Bulk insert 10,500 invoices cleanly
    base_today = date.today()
    inv_rows = []
    for idx in range(10500):
        pid = party_ids[idx % len(party_ids)]
        delta = (idx % 120) - 90
        amt = Decimal("1000.00") + Decimal(idx % 500)
        is_paid = idx % 10 == 0
        inv_rows.append(
            {
                "company_id": company.id,
                "party_id": pid,
                "busy_voucher_key": f"V10K-{idx:06d}",
                "invoice_number": f"INV10K-{idx:06d}",
                "invoice_date": base_today - timedelta(days=95),
                "due_date": base_today + timedelta(days=delta),
                "due_date_missing": False,
                "invoice_amount": amt,
                "busy_pending_amount": Decimal("0.00") if is_paid else amt,
                "outstanding_amount": Decimal("0.00") if is_paid else amt,
                "currency": "NPR",
                "is_disputed": False,
                "status": InvoiceStatus.PAID if is_paid else InvoiceStatus.OPEN,
            }
        )
    for start in range(0, len(inv_rows), 2500):
        db_session.execute(insert(Invoice), inv_rows[start : start + 2500])
    db_session.commit()

    # Verify index usage with EXPLAIN
    dialect = db_session.bind.dialect.name if db_session.bind is not None else "sqlite"
    if dialect == "mysql":
        explain_rows = db_session.execute(
            text(
                "EXPLAIN SELECT SUM(outstanding_amount), COUNT(id) FROM invoices "
                "WHERE company_id = :cid AND status NOT IN ('paid', 'cancelled') "
                "AND outstanding_amount > 0"
            ),
            {"cid": company.id},
        ).fetchall()
        assert explain_rows
        used_keys = {str(r[5]) for r in explain_rows if len(r) > 5 and r[5]}
        assert len(used_keys) >= 1, f"Expected MySQL index usage in EXPLAIN, got: {explain_rows}"

    owner_email, _, _, owner_pw = next(u for u in DEMO_USERS if u[2] == UserRole.OWNER_ADMIN)
    _login(client, owner_email, owner_pw)

    # Warmup once, then measure 15 iterations per endpoint
    client.get("/api/v1/reports/owner-dashboard")
    client.get("/api/v1/invoices/paged?page=1&page_size=25&sort_by=due_date&sort_dir=asc")
    client.get("/api/v1/parties/paged?page=1&page_size=25&sort_by=outstanding&sort_dir=desc")

    def _measure_p95(url: str) -> float:
        samples: list[float] = []
        for _ in range(15):
            t0 = time.perf_counter()
            r = client.get(url)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert r.status_code == 200
            samples.append(elapsed_ms)
        samples.sort()
        return statistics.quantiles(samples, n=20)[18]  # 95th percentile

    p95_dash = _measure_p95("/api/v1/reports/owner-dashboard")
    p95_inv = _measure_p95("/api/v1/invoices/paged?page=1&page_size=25&aging_bucket=60%2B")
    p95_party = _measure_p95("/api/v1/parties/paged?page=1&page_size=25")

    assert p95_dash < 300.0, f"Owner dashboard p95 too high: {p95_dash:.1f}ms"
    assert p95_inv < 300.0, f"Paged invoices p95 too high: {p95_inv:.1f}ms"
    assert p95_party < 300.0, f"Paged parties p95 too high: {p95_party:.1f}ms"
