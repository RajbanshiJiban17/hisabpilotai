"""Day 10 verification: deployment artifacts, PDF §16.1 Go-Live checklist, alerting, & docs pack."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.worker.celery_app import monitor_operational_health
from scripts.export_docs_pdf_pack import DOC_ORDER, build_docs_pdf_pack
from scripts.seed_demo import seed_demo_data
from services.reporting.health import evaluate_and_emit_operational_alerts
from shared.db.models.core import AuditEvent, Company, SystemJob, SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    DatasetType,
    ExceptionStatus,
    ExceptionType,
    ImportStatus,
    LanguageCode,
    PartyStatus,
    SystemJobStatus,
)
from shared.db.models.notifications import ExceptionRecord
from shared.db.models.receivables import ImportJob, Party, PartyContact
from tests.integration.test_day8_reports_admin_rbac import _login, upsert_provider_credential


def test_day10_production_infra_and_installers_present() -> None:
    """Verify production compose, TLS proxy, installers, backup scripts, & all docs exist."""
    root = Path(".").resolve()
    prod_compose = (root / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "no-new-privileges:true" in prod_compose
    assert "mem_limit:" in prod_compose
    assert "cpus:" in prod_compose
    assert 'max-size: "10m"' in prod_compose
    assert "user: appuser" in prod_compose
    assert "user: nextjs" in prod_compose
    assert "backup:" in prod_compose

    caddy_prod = (root / "infra/proxy/Caddyfile.prod").read_text(encoding="utf-8")
    assert "Strict-Transport-Security" in caddy_prod
    assert "tls {$TLS_MODE:internal}" in caddy_prod

    for rel in (
        "apps/sync-agent/install_windows_nssm.ps1",
        "apps/sync-agent/install_linux_systemd.sh",
        "infra/systemd/hisabpilot-sync-agent.service",
        "infra/systemd/hisabpilot-backup.service",
        "infra/systemd/hisabpilot-backup.timer",
        "infra/proxy/generate_lan_tls.sh",
        "infra/proxy/generate_lan_tls.ps1",
        "scripts/backup_mysql.sh",
        "scripts/restore_mysql.sh",
        "scripts/backup_mysql.ps1",
        "scripts/restore_mysql.ps1",
        "scripts/install_backup_schedule.ps1",
        "docs/api/openapi.json",
        "docs/HisabPilot-AI-v0.1.0-Docs-Pack.pdf",
    ):
        assert (root / rel).is_file(), f"Missing Day 10 deliverable: {rel}"

    for _, doc_rel in DOC_ORDER:
        assert (root / doc_rel).is_file(), f"Missing documentation file: {doc_rel}"

    pdf_bytes = (root / "docs/HisabPilot-AI-v0.1.0-Docs-Pack.pdf").read_bytes()
    assert pdf_bytes[:4] == b"%PDF"
    assert len(pdf_bytes) > 20_000


@pytest.mark.integration
def test_day10_go_live_pdf_16_1_and_monitoring_alerts(
    client: TestClient,
    db_session: Session,
    tmp_path: Path,
) -> None:
    """Verify PDF §16.1 8-item Go-Live checklist persistence and stale/failed-job alerting."""
    seed_demo_data(db_session)
    company = db_session.execute(select(Company)).scalar_one()
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    setting.is_data_stale = False
    setting.last_successful_import_at = datetime.now(UTC)

    party = Party(
        company_id=company.id,
        busy_party_code="D10-001",
        display_name="Janakpur Distributions",
        normalized_name="janakpur distributions",
        status=PartyStatus.ACTIVE,
    )
    db_session.add(party)
    db_session.flush()
    db_session.add(
        PartyContact(
            company_id=company.id,
            party_id=party.id,
            phone_e164="+9779801122334",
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
            source_file="party.csv",
            file_checksum="d10chk",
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
        secret_config={"password": "RAW-SECRET-VALUE"},
        actor_user_id=owner_id,
        actor_role="owner_admin",
    )
    db_session.commit()

    # /health returns version 0.1.0
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["version"] == "0.1.0"

    # Owner signs in & views all 8 PDF §16.1 items
    csrf = _login(client, "owner@himalayan.example.com", "Owner@Hisab2026!")
    ov = client.get("/api/v1/companies/current/admin-overview")
    assert ov.status_code == 200
    keys = [item["key"] for item in ov.json()["checklist"]]
    assert len(keys) == 9
    assert keys[:8] == [
        "s16_1_busy_mapping",
        "s16_1_totals_reconciled",
        "s16_1_policy_templates",
        "s16_1_contacts_channels_optout",
        "s16_1_approval_escalation_roles",
        "s16_1_backups_restore_tested",
        "s16_1_test_messages_scenarios",
        "s16_1_staff_trained_rollback",
    ]

    # Submit Go-Live approval with PDF §16.1 attestations + support contact + test date
    r_gl = client.post(
        "/api/v1/companies/current/go-live",
        json={
            "approve": True,
            "notes": "Handover pilot verified",
            "reconciliation_test_date": "2026-12-14",
            "support_contact": "Ram Sharma (+977-9801000001)",
            "attestations": {
                "s16_1_totals_reconciled": True,
                "s16_1_backups_restore_tested": True,
                "s16_1_test_messages_scenarios": True,
                "s16_1_staff_trained_rollback": True,
            },
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_gl.status_code == 200, r_gl.text

    ov_after = client.get("/api/v1/companies/current/admin-overview").json()
    assert all(item["passed"] for item in ov_after["checklist"])

    # Simulate stale import + failed SystemJob -> monitoring raises STALE_DATA & FAILED_JOB_ALERT
    setting.last_successful_import_at = datetime.now(UTC) - timedelta(hours=72)
    db_session.add(
        SystemJob(
            company_id=company.id,
            job_type="pipeline.send",
            schedule="35 2 * * *",
            run_status=SystemJobStatus.FAILED,
            retry_count=1,
            last_error="Simulated SMTP timeout",
            last_run_at=datetime.now(UTC),
        )
    )
    db_session.commit()

    alerts = evaluate_and_emit_operational_alerts(db_session, company_id=company.id)
    codes = {a.code for a in alerts}
    assert "STALE_DATA_ALERT" in codes
    assert "FAILED_JOB_ALERT" in codes

    detailed = client.get("/api/v1/health/detailed").json()
    assert detailed["stale_data_alert"] is True
    assert detailed["failed_job_alert"] is True
    assert {a["code"] for a in detailed["alerts"]} >= {"STALE_DATA_ALERT", "FAILED_JOB_ALERT"}

    stale_exc = db_session.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company.id,
            ExceptionRecord.exception_type == ExceptionType.STALE_DATA,
            ExceptionRecord.status == ExceptionStatus.OPEN,
        )
    ).scalar_one_or_none()
    assert stale_exc is not None

    audit_actions = set(
        db_session.execute(select(AuditEvent.action).where(AuditEvent.company_id == company.id))
        .scalars()
        .all()
    )
    assert {"monitoring.stale_data_alert", "monitoring.failed_job_alert"} <= audit_actions

    # Recover freshness -> STALE_DATA exception auto-resolves
    setting.last_successful_import_at = datetime.now(UTC)
    db_session.commit()
    evaluate_and_emit_operational_alerts(db_session, company_id=company.id)
    db_session.refresh(stale_exc)
    assert stale_exc.status == ExceptionStatus.RESOLVED

    # PDF pack exporter helper produces valid PDF & OpenAPI snapshot
    out_pdf = tmp_path / "pack.pdf"
    out_api = tmp_path / "openapi.json"
    pdf_p, api_p, route_cnt = build_docs_pdf_pack(
        repo_root=Path(".").resolve(),
        pdf_out=out_pdf,
        openapi_out=out_api,
    )
    assert pdf_p.read_bytes()[:4] == b"%PDF"
    assert route_cnt >= 90
    assert "openapi" in api_p.read_text(encoding="utf-8")
    assert callable(monitor_operational_health)
