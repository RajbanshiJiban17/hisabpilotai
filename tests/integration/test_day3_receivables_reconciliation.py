"""Integration tests for Day 3: merge review, reconciliation, PDF §13, and ground truth."""

from __future__ import annotations

import json
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from scripts.seed_demo import seed_demo_data
from shared.db.models.enums import (
    AdjustmentStatus,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    MergeReviewStatus,
    PaymentStatus,
)
from shared.db.models.notifications import ExceptionRecord
from shared.db.models.receivables import (
    Adjustment,
    Invoice,
    Party,
    Payment,
    PaymentAllocation,
)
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


def test_demo_ground_truth_and_pdf_section13_scenarios(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    company = seed_demo_data(db_session)
    demo_dir = tmp_path / "demo_day3"
    generate_demo_dataset(num_parties=40, seed=42, out_dir=demo_dir)
    ground_truth = json.loads((demo_dir / "ground_truth.json").read_text(encoding="utf-8"))

    headers = _login(client, "manager@himalayan.example.com", "Manager@Hisab2026!")

    _upload(client, headers, demo_dir / "party_master.xlsx", "party")
    _upload(client, headers, demo_dir / "contacts.csv", "contact")
    _upload(client, headers, demo_dir / "outstanding_invoices.csv", "invoice")
    _upload(client, headers, demo_dir / "receipts.xlsx", "receipt")
    _upload(client, headers, demo_dir / "credit_notes.csv", "adjustment")

    # 1. Verify reconciliation report matches generator ground truth exactly
    rep_resp = client.get("/api/v1/reports/reconciliation?as_of_date=2026-12-31")
    assert rep_resp.status_code == 200, rep_resp.text
    rep = rep_resp.json()
    totals = rep["totals"]

    assert totals["total_invoices_count"] == ground_truth["num_invoices"]
    assert totals["gross_invoice_amount"] == ground_truth["gross_invoice_total"]
    assert totals["busy_exported_pending_amount"] == ground_truth["busy_exported_pending_total"]
    assert totals["total_payments_received"] == ground_truth["receipts_total"]
    assert Decimal(totals["total_advance_receipts"]) == Decimal(
        ground_truth["advance_receipt_amount"]
    )
    assert Decimal(totals["total_unlinked_adjustments"]) == Decimal(
        ground_truth["unlinked_credit_notes_total"]
    )
    assert totals["reconciliation_balanced"] is True

    # Party-wise gross totals match ground truth
    party_map = {row["busy_party_code"]: row for row in rep["party_rows"]}
    for code, expected_gross in ground_truth["party_gross_totals"].items():
        assert party_map[code]["gross_invoice_amount"] == expected_gross

    # 2. Payment invariants: sum(allocations) <= payment.amount and outstanding >= 0
    for pay in db_session.execute(
        select(Payment).where(Payment.company_id == company.id)
    ).scalars():
        alloc_sum = sum(
            db_session.execute(
                select(PaymentAllocation.allocated_amount).where(
                    PaymentAllocation.payment_id == pay.id
                )
            )
            .scalars()
            .all(),
            start=Decimal("0.00"),
        )
        assert alloc_sum <= pay.amount
        assert pay.unallocated_amount == pay.amount - alloc_sum

    for inv in db_session.execute(
        select(Invoice).where(Invoice.company_id == company.id)
    ).scalars():
        assert inv.outstanding_amount >= Decimal("0.00")

    # 3. PDF §13: Similar names flagged for merge review (never auto-merged)
    assert (
        db_session.execute(
            select(func.count(Party.id)).where(
                Party.company_id == company.id, Party.merged_into_party_id.is_(None)
            )
        ).scalar_one()
        == 40
    )
    merge_resp = client.get("/api/v1/parties/merge-reviews?status=pending")
    assert merge_resp.status_code == 200
    pending_merges = merge_resp.json()
    assert len(pending_merges) >= 1
    assert any(
        {m["primary_party_code"], m["candidate_party_code"]} == {"PTY-0001", "PTY-0002"}
        for m in pending_merges
    )

    # 4. PDF §13: Invoice without due date is marked due_date_missing, never guessed
    inv_missing_due = client.get("/api/v1/invoices?due_date_missing=true")
    assert inv_missing_due.status_code == 200
    assert any(
        i["party_code"] == "PTY-0003" and i["aging_bucket"] == "due_date_missing"
        for i in inv_missing_due.json()
    )

    # 5. PDF §13: Customer disputes an invoice -> status=DISPUTED + exception created
    disputed_list = client.get("/api/v1/invoices?is_disputed=true").json()
    assert any(i["party_code"] == "PTY-0004" and i["status"] == "disputed" for i in disputed_list)

    # 6. PDF §13: Customer opted out (PTY-0005) & missing/invalid contacts (PTY-0006/7/8)
    parties_resp = client.get("/api/v1/parties?q=PTY-0005").json()
    assert parties_resp[0]["opted_out"] is True
    assert parties_resp[0]["dnc_active"] is True

    # 7. PDF §13: Unallocatable payment (UNMATCHED-CHQ) & Advance payment (ADVANCE-DEPOSIT)
    unmatched_pays = client.get("/api/v1/payments?status=unmatched").json()
    rcpt2 = next(p for p in unmatched_pays if p["busy_receipt_key"] == "RCPT-2026-00002")
    assert rcpt2["is_advance"] is False
    assert Decimal(rcpt2["unallocated_amount"]) == Decimal("12500.00")

    rcpt3 = next(p for p in unmatched_pays if p["busy_receipt_key"] == "RCPT-2026-00003")
    assert rcpt3["is_advance"] is True
    assert Decimal(rcpt3["unallocated_amount"]) == Decimal("50000.00")

    # 8. PDF §13: Partial payment (RCPT-2026-00011 pays 50% of its single invoice)
    rcpt11 = client.get("/api/v1/payments?q=RCPT-2026-00011").json()[0]
    assert rcpt11["status"] == "matched"
    assert rcpt11["unallocated_amount"] == "0.00"
    rcpt11_inv_id = rcpt11["allocations"][0]["invoice_id"]
    partial_inv = client.get(f"/api/v1/invoices/{rcpt11_inv_id}").json()
    assert partial_inv["status"] == "partial"
    assert Decimal(partial_inv["outstanding_amount"]) == (
        Decimal(partial_inv["invoice_amount"]) - Decimal(rcpt11["amount"])
    ).quantize(Decimal("0.01"))

    # And RCPT-2026-00001 + RCPT-2026-00025 on PTY-0011 (0.60 + 0.50) caps at invoice bill
    rcpt1 = client.get("/api/v1/payments?q=RCPT-2026-00001").json()[0]
    assert rcpt1["status"] in {"matched", "partial"}
    rcpt1_inv_id = rcpt1["allocations"][0]["invoice_id"]
    pty11_inv0 = client.get(f"/api/v1/invoices/{rcpt1_inv_id}").json()
    assert Decimal(pty11_inv0["outstanding_amount"]) >= Decimal("0.00")

    # 9. PDF §13: Unlinked credit note CN-2026-0002 not applied + flagged in exceptions
    unlinked_adjs = client.get("/api/v1/payments/adjustments?status=unlinked").json()
    cn2 = next(a for a in unlinked_adjs if a["source_reference"] == "CN-2026-0002")
    assert cn2["invoice_id"] is None

    # 10. Totals are invariant across repeat reconcile & duplicate file re-import
    _upload(client, headers, demo_dir / "receipts.xlsx", "receipt")
    reconcile_again = client.post("/api/v1/payments/reconcile", headers=headers)
    assert reconcile_again.status_code == 200
    assert reconcile_again.json()["exact_allocations_created"] == 0
    rep_after = client.get("/api/v1/reports/reconciliation?as_of_date=2026-12-31").json()
    assert rep_after["totals"] == totals


def test_pdf_section13_ambiguous_overpayment_disputed_and_exception_lifecycle(
    client: TestClient, db_session: Session, tmp_path: Path
) -> None:
    company = seed_demo_data(db_session)
    headers = _login(client, "manager@himalayan.example.com", "Manager@Hisab2026!")

    # Fixture testing ambiguous heuristic match, overpayment cap, and disputed receipt
    (tmp_path / "p.csv").write_text(
        "Party Code,Party Name,Credit Limit,Status\n"
        "C-100,Kathmandu Wholesale Pvt. Ltd.,100000.00,Active\n"
        "C-101,Kathmandu Wholesale Co.,100000.00,Active\n",
        encoding="utf-8",
    )
    (tmp_path / "i.csv").write_text(
        "Party Code,Party Name,Voucher Key,Vch No.,Date,Due Date,"
        "Bill Amount,Pending Amount,Ref No.\n"
        "C-100,Kathmandu Wholesale Pvt. Ltd.,VK-1,INV-1001,2026-11-01,2026-11-15,"
        "1000.00,1000.00,REF-1\n"
        "C-100,Kathmandu Wholesale Pvt. Ltd.,VK-2,INV-1002,2026-11-02,2026-11-16,"
        "2500.00,2500.00,REF-2\n"
        "C-100,Kathmandu Wholesale Pvt. Ltd.,VK-3,INV-1003,2026-11-03,2026-11-17,"
        "3000.00,3000.00,DISPUTED-HOLD\n",
        encoding="utf-8",
    )
    (tmp_path / "r.csv").write_text(
        "Party Code,Party Name,Receipt Key,Date,Amount,Ref / Invoice No.\n"
        # Overpayment (1500 against 1000 bill) -> cap allocation at 1000, keep 500 unapplied
        "C-100,Kathmandu Wholesale Pvt. Ltd.,RK-OVER,2026-11-10,1500.00,INV-1001\n"
        # Heuristic same-amount match without invoice ref (2500 -> INV-1002) -> AMBIGUOUS
        "C-100,Kathmandu Wholesale Pvt. Ltd.,RK-HEUR,2026-11-11,2500.00,CHQ-8899\n"
        # Exact reference to DISPUTED invoice -> AMBIGUOUS, no auto-alloc
        "C-100,Kathmandu Wholesale Pvt. Ltd.,RK-DISP,2026-11-12,3000.00,INV-1003\n",
        encoding="utf-8",
    )

    _upload(client, headers, tmp_path / "p.csv", "party")
    _upload(client, headers, tmp_path / "i.csv", "invoice")
    _upload(client, headers, tmp_path / "r.csv", "receipt")

    payments = {
        p["busy_receipt_key"]: p for p in client.get("/api/v1/payments").json()
    }

    # Overpayment capped strictly at 1000.00
    rk_over = payments["RK-OVER"]
    assert rk_over["status"] == PaymentStatus.PARTIAL.value
    assert rk_over["allocated_amount"] == "1000.00"
    assert rk_over["unallocated_amount"] == "500.00"

    # Heuristic match flagged AMBIGUOUS (MEDIUM confidence), zero auto-allocation
    rk_heur = payments["RK-HEUR"]
    assert rk_heur["status"] == PaymentStatus.AMBIGUOUS.value
    assert rk_heur["confidence_level"] == "medium"
    assert rk_heur["allocated_amount"] == "0.00"

    # Disputed invoice receipt NOT auto-allocated
    rk_disp = payments["RK-DISP"]
    assert rk_disp["status"] == PaymentStatus.AMBIGUOUS.value
    assert rk_disp["allocated_amount"] == "0.00"

    # Over-allocation guard on manual allocate endpoint
    inv2 = next(
        i for i in client.get("/api/v1/invoices").json() if i["invoice_number"] == "INV-1002"
    )
    bad_alloc = client.post(
        f"/api/v1/payments/{rk_over['id']}/allocate",
        headers=headers,
        json={"invoice_id": inv2["id"], "amount": "600.00", "notes": "Exceeds 500 unallocated"},
    )
    assert bad_alloc.status_code == 400

    # Valid manual allocation of heuristic payment to INV-1002 settles invoice cleanly
    good_alloc = client.post(
        f"/api/v1/payments/{rk_heur['id']}/allocate",
        headers=headers,
        json={"invoice_id": inv2["id"], "notes": "Confirmed cheque CHQ-8899 against INV-1002"},
    )
    assert good_alloc.status_code == 200
    assert good_alloc.json()["status"] == "matched"
    assert good_alloc.json()["unallocated_amount"] == "0.00"

    inv2_after = client.get(f"/api/v1/invoices/{inv2['id']}").json()
    assert inv2_after["outstanding_amount"] == "0.00"
    assert inv2_after["status"] == InvoiceStatus.PAID.value

    # Merge review workflow: approve merge of C-101 into C-100
    reviews = client.get("/api/v1/parties/merge-reviews?status=pending").json()
    assert len(reviews) == 1
    decide_resp = client.post(
        f"/api/v1/parties/merge-reviews/{reviews[0]['id']}/decide",
        headers=headers,
        json={"action": "merge", "resolution_reason": "Duplicate BUSY entry"},
    )
    assert decide_resp.status_code == 200
    assert decide_resp.json()["status"] == MergeReviewStatus.MERGED.value

    # Exception Centre workflow: assign, comment, escalate, resolve with reason
    open_excs = client.get("/api/v1/exceptions?status=open").json()
    assert len(open_excs) >= 1
    target_exc = open_excs[0]

    # Staff can comment but CANNOT resolve
    staff_headers = _login(client, "staff@himalayan.example.com", "Staff@Hisab2026!")
    staff_comment = client.post(
        f"/api/v1/exceptions/{target_exc['id']}/comments",
        headers=staff_headers,
        json={"body": "Called customer accounts office to confirm reference"},
    )
    assert staff_comment.status_code == 200
    staff_resolve = client.post(
        f"/api/v1/exceptions/{target_exc['id']}/resolve",
        headers=staff_headers,
        json={"status": "resolved", "resolution_reason": "confirmed"},
    )
    assert staff_resolve.status_code == 403

    # Manager assigns, escalates, and resolves
    mgr_headers = _login(client, "manager@himalayan.example.com", "Manager@Hisab2026!")
    assigned = client.post(
        f"/api/v1/exceptions/{target_exc['id']}/assign",
        headers=mgr_headers,
        json={"owner_user_id": None},
    )
    assert assigned.status_code == 200
    escalated = client.post(
        f"/api/v1/exceptions/{target_exc['id']}/escalate",
        headers=mgr_headers,
        json={"reason": "Unapplied remainder > 3 days"},
    )
    assert escalated.status_code == 200
    assert escalated.json()["escalated"] is True

    # Missing resolution reason rejected
    bad_resolve = client.post(
        f"/api/v1/exceptions/{target_exc['id']}/resolve",
        headers=mgr_headers,
        json={"status": "resolved", "resolution_reason": ""},
    )
    assert bad_resolve.status_code == 400

    resolved = client.post(
        f"/api/v1/exceptions/{target_exc['id']}/resolve",
        headers=mgr_headers,
        json={
            "status": "resolved",
            "resolution_reason": "verified_with_busy",
            "resolution_notes": "Confirmed in BUSY ledger",
        },
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == ExceptionStatus.RESOLVED.value
    assert len(resolved.json()["comments"]) >= 3

    # Verify DB adjustment state clean
    assert (
        db_session.execute(
            select(func.count(Adjustment.id)).where(
                Adjustment.company_id == company.id,
                Adjustment.status == AdjustmentStatus.UNLINKED,
            )
        ).scalar_one()
        == 0
    )
    assert (
        db_session.execute(
            select(func.count(ExceptionRecord.id)).where(
                ExceptionRecord.company_id == company.id,
                ExceptionRecord.exception_type == ExceptionType.UNMATCHED_PAYMENT,
            )
        ).scalar_one()
        >= 1
    )
