"""Day 8 integration tests: 8 reports + CSV/XLSX/PDF Devanagari & formula safety + Admin & RBAC."""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.messaging.adapters import upsert_provider_credential
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    ConsentStatus,
    DatasetType,
    DeliveryEventStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    ImportStatus,
    InvoiceStatus,
    LanguageCode,
    NotificationStatus,
    PartyStatus,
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
    DoNotContact,
    ImportJob,
    Invoice,
    Party,
    PartyContact,
)


def _login(client: TestClient, email: str, password: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    csrf = client.cookies.get("hp_csrf") or ""
    assert csrf
    return csrf


def _role_creds(role: UserRole) -> tuple[str, str]:
    email, _, _, pw = next(u for u in DEMO_USERS if u[2] == role)
    return email, pw


@pytest.mark.integration
def test_day8_all_8_reports_json_csv_xlsx_pdf_devanagari_and_formula_safety(
    client: TestClient, db_session: Session
) -> None:
    """All 8 PDF 11.4 reports & CSV/XLSX/PDF exports sanitize formulas & handle Nepali UTF-8."""
    seed_demo_data(db_session)
    company = db_session.execute(select(Company)).scalar_one()
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.last_successful_import_at = datetime.now(UTC) - timedelta(hours=1)
    setting.is_data_stale = False

    today = date(2026, 12, 9)

    p_ne = Party(
        company_id=company.id,
        busy_party_code="NP-001",
        display_name="सगरमाथा ट्रेडर्स",
        normalized_name="sagarmatha traders",
        status=PartyStatus.ACTIVE,
    )
    p_inj = Party(
        company_id=company.id,
        busy_party_code="INJ-002",
        display_name="=CMD|' /C calc'!A0",
        normalized_name="cmd calc",
        status=PartyStatus.ACTIVE,
    )
    db_session.add_all([p_ne, p_inj])
    db_session.flush()

    c1 = PartyContact(
        company_id=company.id,
        party_id=p_ne.id,
        contact_name="रमेश श्रेष्ठ",
        phone_e164="+9779801112233",
        is_mobile_valid=True,
        preferred_channel=ChannelType.WHATSAPP,
        preferred_language=LanguageCode.NE,
        consent_status=ConsentStatus.GRANTED,
        is_primary=True,
    )
    c2 = PartyContact(
        company_id=company.id,
        party_id=p_inj.id,
        phone_e164="+9779802223344",
        is_mobile_valid=True,
        preferred_channel=ChannelType.SMS,
        preferred_language=LanguageCode.EN,
        consent_status=ConsentStatus.REVOKED,
        opted_out=True,
        is_primary=True,
    )
    db_session.add_all([c1, c2])
    db_session.flush()

    db_session.add(
        DoNotContact(
            company_id=company.id,
            party_id=p_inj.id,
            channel="all",
            reason="+SUM(1,2) formula check hold",
            active=True,
        )
    )

    inv1 = Invoice(
        company_id=company.id,
        party_id=p_ne.id,
        busy_voucher_key="V-NP-1",
        invoice_number="INV-NP-1",
        invoice_date=today - timedelta(days=20),
        due_date=today - timedelta(days=5),
        invoice_amount=Decimal("15000.00"),
        busy_pending_amount=Decimal("15000.00"),
        outstanding_amount=Decimal("15000.00"),
        status=InvoiceStatus.OPEN,
    )
    inv2 = Invoice(
        company_id=company.id,
        party_id=p_inj.id,
        busy_voucher_key="V-INJ-1",
        invoice_number="=HYPERLINK(\"http://evil\",\"INV\")",
        invoice_date=today - timedelta(days=10),
        due_date=today,
        invoice_amount=Decimal("5000.00"),
        busy_pending_amount=Decimal("5000.00"),
        outstanding_amount=Decimal("5000.00"),
        status=InvoiceStatus.OPEN,
    )
    db_session.add_all([inv1, inv2])
    db_session.flush()

    policy = db_session.execute(
        select(Policy).where(Policy.company_id == company.id, Policy.is_active.is_(True))
    ).scalar_one()
    dec = PolicyDecision(
        company_id=company.id,
        policy_id=policy.id,
        policy_version=policy.version,
        party_id=p_ne.id,
        invoice_id=inv1.id,
        stage=ReminderStage.OVERDUE_1,
        decision=PolicyDecisionType.ELIGIBLE,
        reasons_json=["ELIGIBLE"],
        input_snapshot_json={},
    )
    db_session.add(dec)
    db_session.flush()

    n_ok = Notification(
        company_id=company.id,
        party_id=p_ne.id,
        contact_id=c1.id,
        policy_decision_id=dec.id,
        invoice_refs_json=["INV-NP-1"],
        channel=ChannelType.WHATSAPP,
        stage=ReminderStage.OVERDUE_1,
        language=LanguageCode.NE,
        content_snapshot="आदरणीय सगरमाथा ट्रेडर्स, बक्यौता रू 15000.00 कृपया तिर्नुहोस्।",
        amount_npr_snapshot=Decimal("15000.00"),
        idempotency_key="d8-ok-1",
        scheduled_at=datetime.now(UTC),
        sent_at=datetime.now(UTC),
        status=NotificationStatus.DELIVERED,
        delivery_status=DeliveryEventStatus.DELIVERED,
    )
    n_fail = Notification(
        company_id=company.id,
        party_id=p_inj.id,
        contact_id=c2.id,
        policy_decision_id=dec.id,
        invoice_refs_json=["INV-INJ"],
        channel=ChannelType.SMS,
        stage=ReminderStage.DUE_TODAY,
        language=LanguageCode.EN,
        content_snapshot="-1+1@evil",
        amount_npr_snapshot=Decimal("5000.00"),
        idempotency_key="d8-fail-2",
        scheduled_at=datetime.now(UTC),
        status=NotificationStatus.FAILED,
        delivery_status=DeliveryEventStatus.FAILED,
        failure_reason="Simulated provider timeout",
    )
    db_session.add_all([n_ok, n_fail])
    db_session.flush()

    db_session.add(
        ApprovalTask(
            company_id=company.id,
            notification_id=n_ok.id,
            trigger_reason="HIGH_VALUE",
            decision=ApprovalDecision.APPROVED,
        )
    )
    db_session.add(
        ExceptionRecord(
            company_id=company.id,
            exception_type=ExceptionType.DISPUTED_BALANCE,
            linked_entity_type="invoice",
            linked_entity_id=str(inv2.id),
            severity=ExceptionSeverity.MEDIUM,
            status=ExceptionStatus.OPEN,
            details="Rate review",
        )
    )
    db_session.add(
        ImportJob(
            company_id=company.id,
            dataset_type=DatasetType.INVOICE,
            source_file="busy_day8.csv",
            file_checksum="sha256day8",
            total_rows=2,
            accepted_rows=2,
            status=ImportStatus.COMPLETED,
        )
    )
    db_session.commit()

    owner_email, owner_pw = _role_creds(UserRole.OWNER_ADMIN)
    _login(client, owner_email, owner_pw)

    report_types = [
        "outstanding",
        "due_overdue",
        "reminder_activity",
        "delivery_failure",
        "reconciliation",
        "import_sync_health",
        "approval_exception",
        "audit",
    ]
    for rtype in report_types:
        r_json = client.get(f"/api/v1/reports/{rtype}?as_of_date={today.isoformat()}")
        assert r_json.status_code == 200, f"{rtype}: {r_json.text}"
        body = r_json.json()
        if rtype == "reconciliation":
            assert "totals" in body
            assert len(body["party_rows"]) >= 1
        else:
            assert body["report_type"] == rtype
            assert len(body["columns"]) >= 4
            assert len(body["rows"]) >= 1

    # Verify CSV Devanagari + formula escaping
    r_csv = client.get(
        f"/api/v1/reports/outstanding/export?format=csv&as_of_date={today.isoformat()}"
    )
    assert r_csv.status_code == 200
    csv_text = r_csv.content.decode("utf-8-sig")
    assert "सगरमाथा ट्रेडर्स" in csv_text
    assert "'=CMD|' /C calc'!A0" in csv_text

    # Verify XLSX Devanagari + formula escaping + explicit string cell type
    r_xlsx = client.get(
        f"/api/v1/reports/outstanding/export?format=xlsx&as_of_date={today.isoformat()}"
    )
    assert r_xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(r_xlsx.content))
    ws = wb.active
    assert ws is not None
    cell_vals = [str(cell.value or "") for row in ws.iter_rows(min_row=5) for cell in row]
    assert "सगरमाथा ट्रेडर्स" in cell_vals
    assert "'=CMD|' /C calc'!A0" in cell_vals
    for row in ws.iter_rows(min_row=5):
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("'="):
                assert cell.data_type == "s"

    # Verify PDF magic header + valid non-empty document for Devanagari & failed-sends report
    for rtype in ("outstanding", "reminder_activity", "due_overdue"):
        r_pdf = client.get(
            f"/api/v1/reports/{rtype}/export?format=pdf&as_of_date={today.isoformat()}"
        )
        assert r_pdf.status_code == 200
        assert r_pdf.headers["content-type"] == "application/pdf"
        assert r_pdf.content.startswith(b"%PDF")
        assert len(r_pdf.content) > 1000

    # Global DNC endpoint returns both party DNC hold & opted-out contact
    r_dnc = client.get("/api/v1/parties/dnc?active_only=true")
    assert r_dnc.status_code == 200
    dnc_data = r_dnc.json()
    assert len(dnc_data["dnc_holds"]) == 1
    assert len(dnc_data["opted_out_contacts"]) == 1


@pytest.mark.integration
def test_day8_admin_overview_masking_go_live_gate_and_rbac_matrix(
    client: TestClient, db_session: Session
) -> None:
    """Admin overview masks secrets, enforces Go-Live gate before live send, and checks 5 roles."""
    seed_demo_data(db_session)
    company = db_session.execute(select(Company)).scalar_one()
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.sync_agent_key_id = "AGY-LIVE-KEY-9876"
    setting.sync_agent_hmac_secret_enc = "fernet-enc-placeholder"
    setting.is_data_stale = False

    party = Party(
        company_id=company.id,
        busy_party_code="GL-001",
        display_name="Lumbini Hardware",
        normalized_name="lumbini hardware",
        status=PartyStatus.ACTIVE,
    )
    db_session.add(party)
    db_session.flush()
    db_session.add(
        PartyContact(
            company_id=company.id,
            party_id=party.id,
            phone_e164="+9779803334455",
            is_mobile_valid=True,
            preferred_channel=ChannelType.WHATSAPP,
            preferred_language=LanguageCode.EN,
            consent_status=ConsentStatus.GRANTED,
            is_primary=True,
        )
    )
    db_session.add(
        ImportJob(
            company_id=company.id,
            dataset_type=DatasetType.PARTY,
            source_file="parties.csv",
            file_checksum="glchk1",
            total_rows=1,
            accepted_rows=1,
            status=ImportStatus.COMPLETED,
        )
    )
    owner_id = db_session.execute(select(User.id).limit(1)).scalar_one()
    upsert_provider_credential(
        db_session,
        company_id=company.id,
        channel=ChannelType.EMAIL,
        provider_name="smtp_ses",
        is_active=True,
        public_config={"host": "email-smtp.ap-south-1.amazonaws.com", "port": 587},
        secret_config={"password": "RAW-DO-NOT-LEAK-PASSWORD"},
        actor_user_id=owner_id,
        actor_role="owner_admin",
    )
    db_session.commit()

    # Non-owner roles cannot access Owner-only endpoints or Go-Live sign-off
    for restricted_role in (
        UserRole.ACCOUNTS_MANAGER,
        UserRole.ACCOUNTS_STAFF,
        UserRole.SUPERVISOR_APPROVER,
        UserRole.READONLY_VIEWER,
    ):
        em, pw = _role_creds(restricted_role)
        csrf = _login(client, em, pw)
        assert client.get("/api/v1/users").status_code == 403
        assert (
            client.post(
                "/api/v1/companies/current/go-live",
                json={"approve": True},
                headers={"X-CSRF-Token": csrf},
            ).status_code
            == 403
        )

    # Read-only viewer cannot export reports or upload imports or mutate policies
    v_email, v_pw = _role_creds(UserRole.READONLY_VIEWER)
    v_csrf = _login(client, v_email, v_pw)
    assert client.get("/api/v1/reports/outstanding/export?format=pdf").status_code == 403
    assert (
        client.patch(
            "/api/v1/companies/current/settings",
            json={"pilot_allowlist_json": ["+9779800000000"]},
            headers={"X-CSRF-Token": v_csrf},
        ).status_code
        == 403
    )

    # Owner signs in -> checks masked overview -> verifies Go-Live gate -> approves -> sets LIVE
    owner_email, owner_pw = _role_creds(UserRole.OWNER_ADMIN)
    o_csrf = _login(client, owner_email, owner_pw)

    r_admin = client.get("/api/v1/companies/current/admin-overview")
    assert r_admin.status_code == 200
    assert "RAW-DO-NOT-LEAK-PASSWORD" not in r_admin.text
    admin_body = r_admin.json()
    assert admin_body["sync_agent_key_id"] == "AGY****876"
    assert admin_body["masked_providers"][0]["has_secret"] is True

    # SEND_MODE=live fails BEFORE checklist approval
    r_pre = client.patch(
        "/api/v1/companies/current/settings",
        json={"send_mode": "live"},
        headers={"X-CSRF-Token": o_csrf},
    )
    assert r_pre.status_code == 400

    # Approve Go-Live Checklist -> then SEND_MODE=live succeeds
    r_gl = client.post(
        "/api/v1/companies/current/go-live",
        json={"approve": True, "notes": "Owner reviewed"},
        headers={"X-CSRF-Token": o_csrf},
    )
    assert r_gl.status_code == 200, r_gl.text
    assert r_gl.json()["go_live_approved"] is True

    r_live = client.patch(
        "/api/v1/companies/current/settings",
        json={"send_mode": "live"},
        headers={"X-CSRF-Token": o_csrf},
    )
    assert r_live.status_code == 200
    assert r_live.json()["send_mode"] == "live"
