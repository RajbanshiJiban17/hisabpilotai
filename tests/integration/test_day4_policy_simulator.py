"""Integration tests for Day 4 versioned policy, diff/rollback, simulator, and Celery job."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.worker.celery_app import run_daily_policy_evaluation
from scripts.seed_demo import seed_demo_data
from shared.db.models.core import AuditEvent
from shared.db.models.notifications import Notification, PolicyDecision
from tools.demo.generate import generate_demo_dataset

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _isolated_upload_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[Path, None, None]:
    up_dir = tmp_path / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("IMPORT_UPLOAD_DIR", str(up_dir))
    yield up_dir


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"X-CSRF-Token": client.cookies.get("hp_csrf") or ""}


def _upload(
    client: TestClient,
    headers: dict[str, str],
    file_path: Path,
    dataset_type: str,
) -> None:
    with file_path.open("rb") as fh:
        resp = client.post(
            "/api/v1/imports/upload",
            headers=headers,
            data={"dataset_type": dataset_type, "auto_process": "true"},
            files={"file": (file_path.name, fh, "application/octet-stream")},
        )
    assert resp.status_code == 200, resp.text


def test_policy_versioning_diff_rollback_audit_and_simulator(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    company = seed_demo_data(db_session)
    demo_dir = tmp_path / "demo_day4"
    generate_demo_dataset(num_parties=20, seed=42, out_dir=demo_dir)

    owner_headers = _login(client, "owner@himalayan.example.com", "Owner@Hisab2026!")
    _upload(client, owner_headers, demo_dir / "party_master.xlsx", "party")
    _upload(client, owner_headers, demo_dir / "contacts.csv", "contact")
    _upload(client, owner_headers, demo_dir / "outstanding_invoices.csv", "invoice")

    # 1. Accounts Manager cannot mutate policies (403) but CAN simulate (200)
    mgr_headers = _login(client, "manager@himalayan.example.com", "Manager@Hisab2026!")
    denied_create = client.post(
        "/api/v1/policies",
        headers=mgr_headers,
        json={"activate": True, "rule_config": {"cooldown_days": 5}},
    )
    assert denied_create.status_code == 403

    sim_mgr = client.post(
        "/api/v1/policies/simulate",
        headers=mgr_headers,
        json={"as_of_datetime": "2026-11-22T10:30:00+05:45", "limit": 20},
    )
    assert sim_mgr.status_code == 200, sim_mgr.text

    # 2. Owner creates invalid policy -> rejected 422
    owner_headers = _login(client, "owner@himalayan.example.com", "Owner@Hisab2026!")
    bad_policy = client.post(
        "/api/v1/policies",
        headers=owner_headers,
        json={"activate": True, "rule_config": {"quiet_hours_start": "25:99"}},
    )
    assert bad_policy.status_code == 422

    # 3. Owner creates v2 with different thresholds, checks diff & before/after audit
    v2_resp = client.post(
        "/api/v1/policies",
        headers=owner_headers,
        json={
            "activate": True,
            "rule_config": {
                "cooldown_days": 7,
                "min_outstanding_npr": "1000.00",
                "auto_send_max_amount_npr": "75000.00",
            },
        },
    )
    assert v2_resp.status_code == 201, v2_resp.text
    assert v2_resp.json()["version"] == 2
    assert v2_resp.json()["is_active"] is True

    diff_resp = client.get("/api/v1/policies/diff?from_version=1&to_version=2")
    assert diff_resp.status_code == 200
    changed_fields = {item["field"] for item in diff_resp.json()["changes"]}
    assert {"cooldown_days", "min_outstanding_npr", "auto_send_max_amount_npr"} <= changed_fields

    # Roll back to v1 and verify AuditEvent captured before & after
    rb_resp = client.post("/api/v1/policies/1/activate", headers=owner_headers)
    assert rb_resp.status_code == 200
    assert rb_resp.json()["is_active"] is True

    policy_audits = (
        db_session.execute(
            select(AuditEvent).where(
                AuditEvent.company_id == company.id,
                AuditEvent.entity_type == "policy",
                AuditEvent.action.in_(["policy.created", "policy.activated"]),
            )
        )
        .scalars()
        .all()
    )
    assert len(policy_audits) >= 2
    assert all(ev.before_json is not None and ev.after_json is not None for ev in policy_audits)

    # 4. Holiday calendar CRUD + Simulator dry-run across weekday, Saturday, holiday, quiet hour
    hol_resp = client.post(
        "/api/v1/policies/holidays",
        headers=owner_headers,
        json={"holiday_date": "2026-11-23", "name": "Special Bank Holiday", "is_recurring": False},
    )
    assert hol_resp.status_code == 201

    # Working Sunday 2026-11-22 10:30 +05:45
    sim_work_1 = client.post(
        "/api/v1/policies/simulate",
        headers=owner_headers,
        json={"as_of_datetime": "2026-11-22T10:30:00+05:45", "limit": 20},
    ).json()
    # Determinism check: identical call returns identical decisions
    sim_work_2 = client.post(
        "/api/v1/policies/simulate",
        headers=owner_headers,
        json={"as_of_datetime": "2026-11-22T10:30:00+05:45", "limit": 20},
    ).json()
    assert sim_work_1["decisions"] == sim_work_2["decisions"]
    assert sim_work_1["dry_run"] is True

    decisions_by_code = {d["party_code"]: d for d in sim_work_1["decisions"]}
    assert decisions_by_code["PTY-0005"]["decision"] == "blocked"
    assert decisions_by_code["PTY-0010"]["decision"] == "approval_required"
    assert "HIGH_VALUE_THRESHOLD" in decisions_by_code["PTY-0010"]["reasons"]

    # Per-invoice dry-run simulation verifies missing due date & disputed invoice exact blocking
    sim_per_inv = client.post(
        "/api/v1/policies/simulate",
        headers=owner_headers,
        json={
            "as_of_datetime": "2026-11-22T10:30:00+05:45",
            "draft_rule_config": {"consolidate_per_party": False},
            "limit": 20,
        },
    ).json()
    per_inv_decisions = sim_per_inv["decisions"]
    assert any(
        d["party_code"] == "PTY-0003"
        and d["decision"] == "blocked"
        and "DUE_DATE_MISSING" in d["reasons"]
        for d in per_inv_decisions
    )
    assert any(
        d["party_code"] == "PTY-0004"
        and d["decision"] == "blocked"
        and "INVOICE_DISPUTED" in d["reasons"]
        for d in per_inv_decisions
    )

    # Saturday weekly-off (2026-11-21)
    sim_sat = client.post(
        "/api/v1/policies/simulate",
        headers=owner_headers,
        json={"as_of_datetime": "2026-11-21T10:30:00+05:45", "limit": 20},
    ).json()
    assert sim_sat["summary_counts"]["eligible"] == 0
    assert sim_sat["summary_counts"]["scheduled"] >= 1

    # Public Holiday (2026-11-23)
    sim_hol = client.post(
        "/api/v1/policies/simulate",
        headers=owner_headers,
        json={"as_of_datetime": "2026-11-23T10:30:00+05:45", "limit": 20},
    ).json()
    assert sim_hol["summary_counts"]["eligible"] == 0
    assert any("PUBLIC_HOLIDAY" in d["reasons"] for d in sim_hol["decisions"])

    # Simulator MUST NEVER write Notification or PolicyDecision rows
    assert (
        db_session.execute(
            select(func.count(Notification.id)).where(Notification.company_id == company.id)
        ).scalar_one()
        == 0
    )
    assert (
        db_session.execute(
            select(func.count(PolicyDecision.id)).where(PolicyDecision.company_id == company.id)
        ).scalar_one()
        == 0
    )

    # 5. Due snapshot endpoint & daily Celery evaluation persistence
    snap = client.get("/api/v1/policies/due-snapshot")
    assert snap.status_code == 200
    assert snap.json()["total_open_invoices"] == 100

    eval_now = client.post("/api/v1/policies/evaluate-now", headers=owner_headers)
    assert eval_now.status_code == 200
    assert eval_now.json()["evaluated_count"] >= 1

    # Celery task callable directly in sync mode
    celery_res = run_daily_policy_evaluation(company_id=company.id)
    assert celery_res["companies_evaluated"] == 1

    decisions_list = client.get("/api/v1/policies/decisions").json()
    assert len(decisions_list) >= 1
