"""Tests for zero-hallucination bilingual Copilot and real messaging diagnostics/adapters."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.messaging.adapters import (
    ProviderSendRequest,
    SMSGatewayAdapter,
    WhatsAppBusinessAdapter,
)
from shared.db.models.core import AuditEvent, Company, SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    DataMode,
    DeliveryEventStatus,
    InvoiceStatus,
    LanguageCode,
    PartyStatus,
    SendMode,
    UserRole,
)
from shared.db.models.receivables import Invoice, Party, PartyContact
from shared.security.passwords import hash_password

pytestmark = pytest.mark.integration


def _login(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": client.cookies.get("hp_csrf") or ""}


def test_copilot_bilingual_grounding_diagnostics_and_actions(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEND_MODE", "live")
    company = seed_demo_data(db_session)
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.send_mode = SendMode.SANDBOX
    setting.queue_paused = True
    setting.last_successful_import_at = datetime.now(UTC)
    setting.is_data_stale = False

    today = date.today()
    p1 = Party(
        company_id=company.id,
        busy_party_code="PTY-0001",
        display_name="Sagarmatha Wholesale Trading Pvt. Ltd.",
        normalized_name="sagarmatha wholesale trading pvt ltd",
        status=PartyStatus.ACTIVE,
    )
    p2 = Party(
        company_id=company.id,
        busy_party_code="PTY-0002",
        display_name="Everest Traders",
        normalized_name="everest traders",
        status=PartyStatus.ACTIVE,
    )
    db_session.add_all([p1, p2])
    db_session.flush()
    db_session.add_all(
        [
            PartyContact(
                company_id=company.id,
                party_id=p1.id,
                contact_name="Sagarmatha Accounts",
                phone_e164="+9779801112233",
                is_mobile_valid=True,
                preferred_channel=ChannelType.WHATSAPP,
                preferred_language=LanguageCode.NE,
                consent_status=ConsentStatus.GRANTED,
                opted_out=False,
                is_primary=True,
            ),
            PartyContact(
                company_id=company.id,
                party_id=p2.id,
                contact_name="Everest Accounts",
                phone_e164="+9779802223344",
                is_mobile_valid=True,
                preferred_channel=ChannelType.SMS,
                preferred_language=LanguageCode.EN,
                consent_status=ConsentStatus.GRANTED,
                opted_out=False,
                is_primary=True,
            ),
            Invoice(
                company_id=company.id,
                party_id=p1.id,
                busy_voucher_key="V-CP-1",
                invoice_number="INV-CP-001",
                invoice_date=today - timedelta(days=20),
                due_date=today - timedelta(days=7),
                due_date_missing=False,
                invoice_amount=Decimal("25000.00"),
                busy_pending_amount=Decimal("25000.00"),
                outstanding_amount=Decimal("25000.00"),
                status=InvoiceStatus.OPEN,
                is_disputed=False,
            ),
            Invoice(
                company_id=company.id,
                party_id=p2.id,
                busy_voucher_key="V-CP-2",
                invoice_number="INV-CP-002",
                invoice_date=today - timedelta(days=15),
                due_date=today - timedelta(days=4),
                due_date_missing=False,
                invoice_amount=Decimal("12000.00"),
                busy_pending_amount=Decimal("12000.00"),
                outstanding_amount=Decimal("12000.00"),
                status=InvoiceStatus.OPEN,
                is_disputed=False,
            ),
        ]
    )
    db_session.commit()

    csrf = _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    # 0. Pure greetings return greeting-only reply with zero unsolicited cards
    r_hi = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "namaste", "language": "auto"},
    )
    assert r_hi.status_code == 200
    assert r_hi.json()["intent"] == "greeting"
    assert r_hi.json()["language"] == "ne"
    assert r_hi.json()["cards"] == []

    r_hello = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "hello", "language": "auto"},
    )
    assert r_hello.status_code == 200
    assert r_hello.json()["intent"] == "greeting"
    assert r_hello.json()["language"] == "en"
    assert r_hello.json()["cards"] == []

    # Off-topic query stays honest without dumping ledger data
    r_oos = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "What is the football score today?", "language": "en"},
    )
    assert r_oos.status_code == 200
    assert r_oos.json()["intent"] == "out_of_scope"
    assert r_oos.json()["cards"] == []

    # Question-specific intents: due today & approvals
    r_due = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "due today", "language": "en"},
    )
    assert r_due.status_code == 200
    assert r_due.json()["intent"] == "due_today"

    r_app = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "pending approvals", "language": "en"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["intent"] == "approvals_status"

    # 1. Roman Nepali query: who owes how much?
    r_owe = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "kasko kati baki xa sabai dekhaunus", "language": "auto"},
    )
    assert r_owe.status_code == 200, r_owe.text
    d_owe = r_owe.json()
    assert d_owe["grounded"] is True
    assert d_owe["language"] == "ne"
    assert d_owe["intent"] == "who_owes_what"
    assert len(d_owe["cards"]) >= 1
    assert Decimal(d_owe["facts_used"]["total_outstanding_npr"]) > 0

    # 2. Nepali Devanagari collection priority + suggestions
    r_col = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "आज कसलाई payment उठाउनु पर्छ सुझाव दिनुहोस्", "language": "auto"},
    )
    assert r_col.status_code == 200
    d_col = r_col.json()
    assert d_col["language"] == "ne"
    assert d_col["intent"] == "collection_plan"
    assert any(a["action_id"] == "resume_and_run_queue" for a in d_col["recommended_actions"])

    # 3. Party lookup + multi-turn follow-up
    party = (
        db_session.execute(
            select(Party).where(Party.company_id == company.id).order_by(Party.id.asc())
        )
        .scalars()
        .first()
    )
    assert party is not None

    r_party = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": f"Show details for {party.busy_party_code}", "language": "en"},
    )
    assert r_party.status_code == 200
    d_party = r_party.json()
    assert d_party["intent"] == "party_detail"
    assert d_party["active_party_id"] == party.id
    assert d_party["facts_used"]["busy_party_code"] == party.busy_party_code

    # 4. Unknown/non-existent party never hallucinates a balance
    r_unknown = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "NonExistentPhantomTraders999 ko kati baki xa?", "language": "ne"},
    )
    assert r_unknown.status_code == 200
    assert "NonExistentPhantomTraders999" not in r_unknown.json()["reply"]

    # 5. Messaging diagnostics explains queued/paused blockers
    r_diag = client.post(
        "/api/v1/assistant/chat",
        headers=csrf,
        json={"message": "message kina aai raxaina?", "language": "auto"},
    )
    assert r_diag.status_code == 200
    d_diag = r_diag.json()
    assert d_diag["intent"] == "messaging_diagnostics"
    assert d_diag["language"] == "ne"
    codes = {b["code"] for b in d_diag["facts_used"]["blockers"]}
    assert "QUEUE_PAUSED" in codes

    # 6. Execute resume_and_run_queue action safely via Copilot
    r_act = client.post(
        "/api/v1/assistant/action",
        headers=csrf,
        json={"action_id": "resume_and_run_queue", "language": "ne"},
    )
    assert r_act.status_code == 200, r_act.text
    assert r_act.json()["ok"] is True

    db_session.refresh(setting)
    assert setting.queue_paused is False

    # 7. RBAC: readonly viewer cannot execute queue actions
    viewer = next(u for u in DEMO_USERS if u[2] == UserRole.READONLY_VIEWER)
    v_csrf = _login(client, viewer[0], viewer[3])
    r_v_act = client.post(
        "/api/v1/assistant/action",
        headers=v_csrf,
        json={"action_id": "resume_and_run_queue", "language": "en"},
    )
    assert r_v_act.status_code == 403


def test_copilot_tenant_isolation(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    comp_b = Company(
        name="Isolated Co B", slug="iso-co-b", timezone="Asia/Kathmandu", currency="NPR"
    )
    db_session.add(comp_b)
    db_session.flush()
    user_b = User(
        company_id=comp_b.id,
        email="owner@isob.example.com",
        full_name="Owner B",
        role=UserRole.OWNER_ADMIN,
        password_hash=hash_password("OwnerB@123!"),
        is_active=True,
    )
    db_session.add(user_b)
    db_session.add(
        SystemSetting(company_id=comp_b.id, data_mode=DataMode.DEMO, send_mode=SendMode.SANDBOX)
    )
    db_session.commit()

    csrf_b = _login(client, "owner@isob.example.com", "OwnerB@123!")
    r = client.post(
        "/api/v1/assistant/chat",
        headers=csrf_b,
        json={"message": "Who owes how much?", "language": "en"},
    )
    assert r.status_code == 200
    assert Decimal(r.json()["facts_used"]["total_outstanding_npr"]) == Decimal("0.00")


def test_real_provider_payload_formats_and_test_send(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    company = seed_demo_data(db_session)
    csrf = _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    captured: list[dict[str, Any]] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: dict[str, Any]) -> None:
            self.status_code = status_code
            self._body = body
            self.content = b"{}"
            self.text = "{}"

        def json(self) -> dict[str, Any]:
            return self._body

    class _FakeClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def post(self, url: str, **kwargs: Any) -> _FakeResp:
            captured.append({"url": url, **kwargs})
            if "graph.facebook.com" in url:
                return _FakeResp(200, {"messages": [{"id": "wamid.META123"}]})
            if "twilio.com" in url:
                return _FakeResp(201, {"sid": "SM_TWILIO_999", "status": "queued"})
            return _FakeResp(200, {"id": "sparrow-msg-1", "status": "sent"})

    monkeypatch.setattr(httpx, "Client", _FakeClient)

    req = ProviderSendRequest(
        notification_id=1,
        company_id=company.id,
        channel=ChannelType.WHATSAPP,
        recipient="+9779801112233",
        subject=None,
        body="Namaste, payment due NPR 5,000.00.",
        idempotency_key="idem-real-test-1",
        language=LanguageCode.EN,
    )

    wa_res = WhatsAppBusinessAdapter(
        provider_name="meta_whatsapp",
        endpoint_url="https://graph.facebook.com/v21.0/123456789/messages",
        api_token="wa-secret-token",
        sender_id="123456789",
    ).send(req, effective_send_mode=SendMode.LIVE)
    assert wa_res.delivery_status == DeliveryEventStatus.SENT
    assert wa_res.provider_reference == "wamid.META123"
    assert captured[-1]["json"]["messaging_product"] == "whatsapp"
    assert captured[-1]["json"]["to"] == "9779801112233"

    sms_req = ProviderSendRequest(
        notification_id=2,
        company_id=company.id,
        channel=ChannelType.SMS,
        recipient="+9779801112233",
        subject=None,
        body="Due NPR 5,000.00",
        idempotency_key="idem-real-test-2",
        language=LanguageCode.EN,
    )
    sp_res = SMSGatewayAdapter(
        provider_name="sparrow_sms",
        endpoint_url="https://api.sparrowsms.com/v2/sms/",
        api_token="sparrow-tok",
        sender_id="HisabPilot",
    ).send(sms_req, effective_send_mode=SendMode.LIVE)
    assert sp_res.delivery_status == DeliveryEventStatus.SENT
    assert captured[-1]["json"]["to"] == "9801112233"
    assert captured[-1]["json"]["token"] == "sparrow-tok"

    tw_res = SMSGatewayAdapter(
        provider_name="twilio_sms",
        endpoint_url="https://api.twilio.com/2010-04-01/Accounts/AC123/Messages.json",
        api_token="tw-auth-tok",
        sender_id="+15005550006",
        account_sid="AC123",
    ).send(sms_req, effective_send_mode=SendMode.LIVE)
    assert tw_res.provider_reference == "SM_TWILIO_999"
    assert captured[-1]["data"]["To"] == "+9779801112233"
    assert captured[-1]["auth"] == ("AC123", "tw-auth-tok")

    # End-to-end diagnose + sandbox test-send endpoint
    r_diag = client.get("/api/v1/notifications/diagnose")
    assert r_diag.status_code == 200
    assert "blockers" in r_diag.json()

    r_ts = client.post(
        "/api/v1/notifications/test-send",
        headers=csrf,
        json={
            "channel": "whatsapp",
            "recipient": "+9779801112233",
            "message": "Direct sandbox verification test",
            "use_live_provider": False,
        },
    )
    assert r_ts.status_code == 200, r_ts.text
    assert r_ts.json()["mode_used"] == "sandbox"
    assert r_ts.json()["delivery_status"] == "sent"

    # Audit event logged for test_sent
    aud = (
        db_session.execute(
            select(AuditEvent).where(
                AuditEvent.company_id == company.id,
                AuditEvent.action == "notification.test_sent",
            )
        )
        .scalars()
        .first()
    )
    assert aud is not None
