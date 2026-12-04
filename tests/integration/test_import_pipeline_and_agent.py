"""Integration tests for Day 2 import pipeline, idempotency, bad files, mapping, and agent API."""

from __future__ import annotations

import json
import time
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from scripts.seed_demo import seed_demo_data
from shared.db.models.core import Company, SystemSetting
from shared.db.models.enums import ImportStatus, InvoiceStatus, UserRole
from shared.db.models.receivables import (
    Adjustment,
    ImportRowIssue,
    Invoice,
    Party,
    PartyContact,
    Payment,
)
from shared.security.encryption import decrypt_secret, sign_agent_request
from shared.security.passwords import hash_password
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


def _login_as(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    csrf = client.cookies.get("hp_csrf") or ""
    return {"X-CSRF-Token": csrf}


def _upload_file(
    client: TestClient,
    headers: dict[str, str],
    file_path: Path,
    dataset_type: str,
) -> dict[str, object]:
    with file_path.open("rb") as fh:
        resp = client.post(
            "/api/v1/imports/upload",
            headers=headers,
            data={"dataset_type": dataset_type, "auto_process": "true"},
            files={"file": (file_path.name, fh, "application/octet-stream")},
        )
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def test_demo_import_idempotent_and_day2_changes(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    company = seed_demo_data(db_session)
    demo_dir = tmp_path / "demo_exports"
    generate_demo_dataset(num_parties=40, seed=42, out_dir=demo_dir)

    headers = _login_as(client, "manager@himalayan.example.com", "Manager@Hisab2026!")

    # Import full Day 1 set
    res_party = _upload_file(client, headers, demo_dir / "party_master.xlsx", "party")
    assert res_party["duplicate_detected"] is False
    assert res_party["job"]["status"] == "completed"  # type: ignore[index]

    res_contacts = _upload_file(client, headers, demo_dir / "contacts.csv", "contact")
    assert res_contacts["job"]["accepted_rows"] == 40  # type: ignore[index]

    res_inv = _upload_file(client, headers, demo_dir / "outstanding_invoices.csv", "invoice")
    # 200 valid + 2 intentional duplicate rows quarantined
    assert res_inv["job"]["status"] == "completed_with_issues"  # type: ignore[index]
    assert res_inv["job"]["accepted_rows"] == 200  # type: ignore[index]
    assert res_inv["job"]["quarantined_rows"] == 2  # type: ignore[index]

    res_rcpt = _upload_file(client, headers, demo_dir / "receipts.xlsx", "receipt")
    assert res_rcpt["job"]["status"] == "completed"  # type: ignore[index]

    res_cn = _upload_file(client, headers, demo_dir / "credit_notes.csv", "adjustment")
    assert res_cn["job"]["status"] == "completed"  # type: ignore[index]

    # Snapshot DB counts
    party_cnt = db_session.execute(select(func.count(Party.id))).scalar_one()
    inv_cnt = db_session.execute(select(func.count(Invoice.id))).scalar_one()
    rcpt_cnt = db_session.execute(select(func.count(Payment.id))).scalar_one()
    adj_cnt = db_session.execute(select(func.count(Adjustment.id))).scalar_one()
    issue_cnt = db_session.execute(select(func.count(ImportRowIssue.id))).scalar_one()
    assert party_cnt == 40
    assert inv_cnt == 200

    # Re-importing the exact same invoice file produces identical DB state
    res_inv_dup = _upload_file(client, headers, demo_dir / "outstanding_invoices.csv", "invoice")
    assert res_inv_dup["duplicate_detected"] is True
    assert db_session.execute(select(func.count(Party.id))).scalar_one() == party_cnt
    assert db_session.execute(select(func.count(Invoice.id))).scalar_one() == inv_cnt
    assert db_session.execute(select(func.count(Payment.id))).scalar_one() == rcpt_cnt
    assert db_session.execute(select(func.count(Adjustment.id))).scalar_one() == adj_cnt
    assert db_session.execute(select(func.count(ImportRowIssue.id))).scalar_one() == issue_cnt

    # Check seeded edge cases in DB
    no_due = (
        db_session.execute(
            select(Invoice).where(
                Invoice.company_id == company.id, Invoice.due_date_missing.is_(True)
            )
        )
        .scalars()
        .all()
    )
    assert len(no_due) >= 1

    disputed = (
        db_session.execute(
            select(Invoice).where(Invoice.company_id == company.id, Invoice.is_disputed.is_(True))
        )
        .scalars()
        .all()
    )
    assert len(disputed) >= 1

    opted_out = (
        db_session.execute(
            select(PartyContact).where(
                PartyContact.company_id == company.id, PartyContact.opted_out.is_(True)
            )
        )
        .scalars()
        .all()
    )
    assert len(opted_out) >= 1

    # Day 2 delta: PTY-0010 name changed (no duplicate), 1 new invoice + 1 updated balance
    day2_party = _upload_file(client, headers, demo_dir / "day2" / "party_master.xlsx", "party")
    assert day2_party["duplicate_detected"] is False
    assert db_session.execute(select(func.count(Party.id))).scalar_one() == 40
    pty10 = db_session.execute(
        select(Party).where(Party.company_id == company.id, Party.busy_party_code == "PTY-0010")
    ).scalar_one()
    assert pty10.display_name.endswith("(Renamed)")

    day2_inv = _upload_file(
        client, headers, demo_dir / "day2" / "outstanding_invoices.csv", "invoice"
    )
    assert day2_inv["job"]["accepted_rows"] == 2  # type: ignore[index]
    assert db_session.execute(select(func.count(Invoice.id))).scalar_one() == 201
    vch1 = db_session.execute(
        select(Invoice).where(
            Invoice.company_id == company.id, Invoice.busy_voucher_key == "VCH-2026-00001"
        )
    ).scalar_one()
    assert vch1.status == InvoiceStatus.PARTIAL
    assert vch1.outstanding_amount < vch1.invoice_amount

    # Freshness updated to fresh
    fresh = client.get("/api/v1/imports/freshness")
    assert fresh.status_code == 200
    assert fresh.json()["is_stale"] is False


def test_bad_files_rejected_or_quarantined_without_corrupt_state(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    company = seed_demo_data(db_session)
    demo_dir = tmp_path / "demo_bad"
    generate_demo_dataset(num_parties=15, seed=7, out_dir=demo_dir)
    bad_dir = demo_dir / "bad_files"

    headers = _login_as(client, "manager@himalayan.example.com", "Manager@Hisab2026!")
    # Seed parties first so invoice rows reach field validation
    _upload_file(client, headers, demo_dir / "party_master.xlsx", "party")

    # 1. wrong_encoding.csv -> HTTP 400 at security check
    with (bad_dir / "wrong_encoding.csv").open("rb") as fh:
        enc_resp = client.post(
            "/api/v1/imports/upload",
            headers=headers,
            data={"dataset_type": "invoice", "auto_process": "true"},
            files={"file": ("wrong_encoding.csv", fh, "text/csv")},
        )
    assert enc_resp.status_code == 400
    assert "ENCODING_ERROR" in enc_resp.json()["detail"]

    # 2. missing_columns.csv -> FAILED job, zero partial writes
    missing_res = _upload_file(client, headers, bad_dir / "missing_columns.csv", "invoice")
    assert missing_res["job"]["status"] == ImportStatus.FAILED.value  # type: ignore[index]
    assert "MISSING_REQUIRED_COLUMNS" in missing_res["job"]["error_summary"]  # type: ignore[index]

    # 3. duplicate_rows.csv -> 1 accepted, 1 quarantined
    dup_res = _upload_file(client, headers, bad_dir / "duplicate_rows.csv", "invoice")
    assert dup_res["job"]["accepted_rows"] == 1  # type: ignore[index]
    assert dup_res["job"]["quarantined_rows"] == 1  # type: ignore[index]

    # 4-6. bad_dates.csv, negative_amounts.csv, text_in_amount.csv -> quarantined with exact codes
    for fname, expected_code in [
        ("bad_dates.csv", "INVALID_DATE"),
        ("negative_amounts.csv", "NEGATIVE_AMOUNT"),
        ("text_in_amount.csv", "INVALID_AMOUNT"),
    ]:
        res = _upload_file(client, headers, bad_dir / fname, "invoice")
        assert res["job"]["accepted_rows"] == 0  # type: ignore[index]
        assert res["job"]["quarantined_rows"] == 1  # type: ignore[index]
        detail = client.get(f"/api/v1/imports/{res['job']['id']}")  # type: ignore[index]
        assert detail.status_code == 200
        assert detail.json()["issues"][0]["issue_code"] == expected_code

    # Only the 1 valid row from duplicate_rows.csv entered invoices (zero corrupt invoices)
    inv_rows = (
        db_session.execute(select(Invoice).where(Invoice.company_id == company.id)).scalars().all()
    )
    assert len(inv_rows) == 1
    assert inv_rows[0].invoice_amount > Decimal("0.00")


def test_mapping_preview_activation_and_sync_agent_hmac_and_isolation(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    company = seed_demo_data(db_session)
    headers = _login_as(client, "manager@himalayan.example.com", "Manager@Hisab2026!")

    # Custom BUSY CSV with non-default column names
    custom_csv = tmp_path / "custom_parties.csv"
    custom_csv.write_text(
        "LedgerCode,LedgerName,MaxCredit,State\nC-100,Custom Nepal Traders,75000.00,Active\n",
        encoding="utf-8",
    )
    custom_map = {
        "busy_party_code": "LedgerCode",
        "display_name": "LedgerName",
        "credit_limit": "MaxCredit",
        "status": "State",
    }

    with custom_csv.open("rb") as fh:
        prev_resp = client.post(
            "/api/v1/imports/mappings/preview",
            headers=headers,
            data={"dataset_type": "party", "mapping_json": json.dumps(custom_map)},
            files={"file": ("custom_parties.csv", fh, "text/csv")},
        )
    assert prev_resp.status_code == 200, prev_resp.text
    assert prev_resp.json()["valid"] is True
    assert prev_resp.json()["sample_valid_count"] == 1

    # Save and activate v2 mapping
    create_map = client.post(
        "/api/v1/imports/mappings",
        headers=headers,
        json={
            "dataset_type": "party",
            "mapping_json": custom_map,
            "notes": "Confirmed sample export",
            "activate": True,
        },
    )
    assert create_map.status_code == 201
    assert create_map.json()["version"] == 2
    assert create_map.json()["is_assumed_default"] is False

    # Sync agent HMAC-signed heartbeat & upload
    setting = db_session.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one()
    secret = decrypt_secret(setting.sync_agent_hmac_secret_enc or "")
    ts = str(int(time.time()))
    hb_body = json.dumps(
        {"agent_version": "0.2.0", "watched_dir_ok": True, "pending_files_count": 0}
    ).encode()
    hb_sig = sign_agent_request(
        secret=secret,
        method="POST",
        path="/api/v1/imports/agent/heartbeat",
        timestamp=ts,
        body_bytes=hb_body,
    )
    hb_resp = client.post(
        "/api/v1/imports/agent/heartbeat",
        content=hb_body,
        headers={
            "Content-Type": "application/json",
            "X-Agent-Key-Id": setting.sync_agent_key_id or "",
            "X-Agent-Timestamp": ts,
            "X-Agent-Signature": hb_sig,
        },
    )
    assert hb_resp.status_code == 200
    assert hb_resp.json()["ok"] is True

    # Invalid agent signature fails closed (401)
    bad_hb = client.post(
        "/api/v1/imports/agent/heartbeat",
        content=hb_body,
        headers={
            "Content-Type": "application/json",
            "X-Agent-Key-Id": setting.sync_agent_key_id or "",
            "X-Agent-Timestamp": ts,
            "X-Agent-Signature": "0" * 64,
        },
    )
    assert bad_hb.status_code == 401

    # RBAC negative check: readonly_viewer cannot upload or create mappings
    viewer_headers = _login_as(client, "viewer@himalayan.example.com", "Viewer@Hisab2026!")
    with custom_csv.open("rb") as fh:
        denied = client.post(
            "/api/v1/imports/upload",
            headers=viewer_headers,
            data={"dataset_type": "party"},
            files={"file": ("custom_parties.csv", fh, "text/csv")},
        )
    assert denied.status_code == 403

    # Cross-company isolation on /imports/{job_id}
    headers_a = _login_as(client, "manager@himalayan.example.com", "Manager@Hisab2026!")
    up_a = _upload_file(client, headers_a, custom_csv, "party")
    job_a_id = up_a["job"]["id"]  # type: ignore[index]

    comp_b = Company(name="Company B", slug="company-b")
    db_session.add(comp_b)
    db_session.flush()
    db_session.add(SystemSetting(company_id=comp_b.id))
    from shared.db.models.core import User

    db_session.add(
        User(
            company_id=comp_b.id,
            email="mgr@compb.example.com",
            full_name="Mgr B",
            role=UserRole.ACCOUNTS_MANAGER,
            password_hash=hash_password("ManagerB@2026!"),
        )
    )
    db_session.commit()

    _login_as(client, "mgr@compb.example.com", "ManagerB@2026!")
    assert client.get("/api/v1/imports").json() == []
    assert client.get(f"/api/v1/imports/{job_a_id}").status_code == 404
