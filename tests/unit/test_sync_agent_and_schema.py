"""Unit tests verifying MySQL 8 schema coverage, sync agent signing, and worker claiming."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import shared.db.models  # noqa: F401
from apps.worker.celery_app import claim_due_notifications
from shared.db.base import Base
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    LanguageCode,
    NotificationStatus,
    PolicyDecisionType,
    ReminderStage,
    UserRole,
)
from shared.db.models.notifications import Notification, Policy, PolicyDecision
from shared.db.models.receivables import Party, PartyContact
from shared.security.encryption import verify_agent_signature
from shared.security.passwords import hash_password

pytestmark = pytest.mark.unit


def test_all_proposal_and_operational_tables_registered() -> None:
    expected_tables = {
        # PDF Section 9 (19 entities) + AuditChainHead
        "companies",
        "users",
        "parties",
        "party_contacts",
        "import_jobs",
        "import_row_issues",
        "invoices",
        "payments",
        "payment_allocations",
        "adjustments",
        "policies",
        "policy_decisions",
        "message_templates",
        "notifications",
        "delivery_events",
        "approval_tasks",
        "exceptions",
        "audit_events",
        "audit_chain_heads",
        "system_jobs",
        # Day 1 additional tables (6 entities)
        "refresh_tokens",
        "column_mappings",
        "holidays",
        "do_not_contacts",
        "provider_credentials",
        "system_settings",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))

    # Every tenant table except 'companies' must carry company_id
    for table_name, table in Base.metadata.tables.items():
        if table_name != "companies":
            assert "company_id" in table.c, f"{table_name} missing company_id"

    # Key unique constraints
    notif_uqs = {c.name for c in Base.metadata.tables["notifications"].constraints}
    assert "uq_notifications_company_idempotency" in notif_uqs

    inv_uqs = {c.name for c in Base.metadata.tables["invoices"].constraints}
    assert "uq_invoices_company_busy_key" in inv_uqs


def test_sync_agent_checksum_and_signed_headers(tmp_path: Path) -> None:
    agent_path = Path("apps/sync-agent/agent.py")
    spec = importlib.util.spec_from_file_location("sync_agent_module", agent_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(spec.name, None)

    sample = tmp_path / "outstanding.csv"
    sample.write_text("Party,Amount\nA,100.00\n", encoding="utf-8")
    digest = mod.compute_file_sha256(sample)
    assert len(digest) == 64

    cfg = mod.AgentConfig(
        api_base_url="http://localhost:8000/api/v1",
        company_id=1,
        key_id="agent-01",
        hmac_secret="super-secret-agent-key",
        watch_dir=tmp_path,
        archive_dir=tmp_path,
    )
    body = b'{"dataset":"invoice"}'
    headers = mod.build_signed_headers(
        config=cfg,
        method="POST",
        path="/api/v1/imports/upload",
        body_bytes=body,
    )
    assert headers["X-Agent-Key-Id"] == "agent-01"
    assert verify_agent_signature(
        secret="super-secret-agent-key",
        method="POST",
        path="/api/v1/imports/upload",
        timestamp=headers["X-Agent-Timestamp"],
        body_bytes=body,
        provided_signature=headers["X-Agent-Signature"],
    )


def test_worker_claim_due_notifications(db_session: Session) -> None:
    company = Company(name="Worker Test Co", slug="worker-test-co")
    db_session.add(company)
    db_session.flush()
    db_session.add(SystemSetting(company_id=company.id))
    user = User(
        company_id=company.id,
        email="owner@worker.test",
        full_name="Owner",
        role=UserRole.OWNER_ADMIN,
        password_hash=hash_password("Owner@Hisab2026!"),
    )
    db_session.add(user)
    party = Party(
        company_id=company.id,
        busy_party_code="P001",
        display_name="Everest Traders",
        normalized_name="everest traders",
    )
    db_session.add(party)
    db_session.flush()
    contact = PartyContact(
        company_id=company.id,
        party_id=party.id,
        phone_e164="+9779841234567",
        is_mobile_valid=True,
        consent_status=ConsentStatus.GRANTED,
    )
    policy = Policy(company_id=company.id, version=1, is_active=True, rule_config_json={})
    db_session.add_all([contact, policy])
    db_session.flush()

    decision = PolicyDecision(
        company_id=company.id,
        policy_id=policy.id,
        policy_version=1,
        party_id=party.id,
        stage=ReminderStage.DUE_TODAY,
        decision=PolicyDecisionType.ELIGIBLE,
        reasons_json=["all_checks_passed"],
        input_snapshot_json={"outstanding": "1500.00"},
    )
    db_session.add(decision)
    db_session.flush()

    now = datetime.now(UTC)
    due_notif = Notification(
        company_id=company.id,
        party_id=party.id,
        contact_id=contact.id,
        policy_decision_id=decision.id,
        invoice_refs_json=["INV-001"],
        channel=ChannelType.WHATSAPP,
        stage=ReminderStage.DUE_TODAY,
        language=LanguageCode.EN,
        content_snapshot="Reminder",
        idempotency_key="k1" * 32,
        scheduled_at=now - timedelta(minutes=1),
        status=NotificationStatus.QUEUED,
    )
    future_notif = Notification(
        company_id=company.id,
        party_id=party.id,
        contact_id=contact.id,
        policy_decision_id=decision.id,
        invoice_refs_json=["INV-002"],
        channel=ChannelType.WHATSAPP,
        stage=ReminderStage.DUE_TODAY,
        language=LanguageCode.EN,
        content_snapshot="Reminder future",
        idempotency_key="k2" * 32,
        scheduled_at=now + timedelta(hours=2),
        status=NotificationStatus.QUEUED,
    )
    db_session.add_all([due_notif, future_notif])
    db_session.commit()

    claimed = claim_due_notifications(db_session, worker_id="worker-1")
    db_session.commit()

    assert [n.id for n in claimed] == [due_notif.id]
    refreshed_due = db_session.execute(
        select(Notification).where(Notification.id == due_notif.id)
    ).scalar_one()
    assert refreshed_due.status == NotificationStatus.SENDING
    assert refreshed_due.locked_by == "worker-1"
