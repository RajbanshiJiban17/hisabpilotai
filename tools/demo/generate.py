"""Deterministic synthetic BUSY export generator for development and testing.

Usage:
    python -m tools.demo.generate --parties 300 --seed 42 --out ./exports/demo
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook

NEPALI_PREFIXES = [
    "Everest",
    "Annapurna",
    "Sagarmatha",
    "Himalayan",
    "Lumbini",
    "Pokhara",
    "Bagmati",
    "Koshi",
    "Gandaki",
    "Karnali",
    "Janakpur",
    "Birgunj",
    "Biratnagar",
    "Butwal",
    "Narayani",
    "Chitwan",
    "Patan",
    "Bhaktapur",
    "Dharan",
    "Hetauda",
]

BUSINESS_SUFFIXES = [
    "Traders Pvt. Ltd.",
    "Distributors",
    "Wholesale Mart",
    "Enterprises",
    "Suppliers",
    "Trading Co.",
    "Kirana & General Store",
    "Agro & Provisions",
]

CONTACT_FIRST_NAMES = [
    "Suman",
    "Ramesh",
    "Prakash",
    "Sita",
    "Gita",
    "Bikash",
    "Nabin",
    "Kiran",
    "Dipak",
    "Anita",
    "Sunita",
    "Manoj",
    "Rajesh",
    "Hari",
    "Sabina",
]

CONTACT_LAST_NAMES = [
    "Shrestha",
    "Adhikari",
    "Thapa",
    "Karki",
    "Gurung",
    "Tamang",
    "Poudel",
    "Maharjan",
    "Bhattarai",
    "Subedi",
    "Joshi",
    "Yadav",
]


@dataclass(frozen=True)
class GeneratedParty:
    code: str
    name: str
    credit_limit: Decimal
    status: str


def _write_xlsx(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title="BUSY_Export")
    ws.append(headers)
    for row in rows:
        ws.append(row)
    wb.save(path)


def _write_csv(
    path: Path,
    headers: list[str],
    rows: list[list[object]],
    encoding: str = "utf-8",
) -> None:
    with path.open("w", newline="", encoding=encoding) as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(rows)


def _money_str(val: Decimal) -> str:
    return f"{val.quantize(Decimal('0.01'))}"


def generate_demo_dataset(
    *,
    num_parties: int = 300,
    seed: int = 42,
    out_dir: Path,
) -> dict[str, int]:
    rng = random.Random(seed)  # noqa: S311  # nosec B311 - deterministic synthetic demo data
    base_date = date(2026, 11, 20)
    out_dir.mkdir(parents=True, exist_ok=True)
    day2_dir = out_dir / "day2"
    bad_dir = out_dir / "bad_files"
    day2_dir.mkdir(parents=True, exist_ok=True)
    bad_dir.mkdir(parents=True, exist_ok=True)

    parties: list[GeneratedParty] = []
    for idx in range(1, num_parties + 1):
        code = f"PTY-{idx:04d}"
        if idx == 1:
            name = "Sagarmatha Wholesale Trading Pvt. Ltd."
        elif idx == 2:
            # Edge case: two parties with very similar names
            name = "Sagarmatha Wholesale Trading Co."
        else:
            prefix = NEPALI_PREFIXES[(idx * 7 + rng.randint(0, 5)) % len(NEPALI_PREFIXES)]
            suffix = BUSINESS_SUFFIXES[(idx * 3 + rng.randint(0, 3)) % len(BUSINESS_SUFFIXES)]
            name = f"{prefix} {suffix} {idx}"
        credit_limit = Decimal(rng.choice([50000, 100000, 250000, 500000, 1000000]))
        status = "Inactive" if idx == num_parties else "Active"
        parties.append(
            GeneratedParty(code=code, name=name, credit_limit=credit_limit, status=status)
        )

    # 1. party_master.xlsx
    party_headers = ["Party Code", "Party Name", "Credit Limit", "Status"]
    party_rows: list[list[object]] = [
        [p.code, p.name, _money_str(p.credit_limit), p.status] for p in parties
    ]
    _write_xlsx(out_dir / "party_master.xlsx", party_headers, party_rows)

    # 2. contacts.csv (with opted-out, invalid mobile, landline, Nepali/English preferences)
    contact_headers = [
        "Party Code",
        "Contact Person",
        "Mobile",
        "Email",
        "Preferred Channel",
        "Language",
        "Consent",
        "Opt Out",
    ]
    contact_rows: list[list[object]] = []
    for idx, p in enumerate(parties, start=1):
        person = f"{rng.choice(CONTACT_FIRST_NAMES)} {rng.choice(CONTACT_LAST_NAMES)}"
        prefix = rng.choice(["984", "985", "980", "981", "974", "976", "961"])
        tail = f"{rng.randint(1000000, 9999999)}"
        mobile = f"+977{prefix}{tail}" if idx % 3 == 0 else f"{prefix}{tail}"
        email = f"accounts{idx}@merchant{idx}.com.np"
        channel = rng.choice(["WhatsApp", "SMS", "Email"])
        lang = "ne" if idx % 3 == 0 else "en"
        consent = "Granted"
        opt_out = "No"

        if idx == 5:
            # Edge case: opted-out customer
            opt_out = "Yes"
            consent = "Revoked"
        elif idx == 6:
            # Edge case: invalid phone & email
            mobile = "12345"
            email = "invalid-email"
        elif idx == 7:
            # Edge case: landline only (flagged non-messageable)
            mobile = "01-4412345"
        elif idx == 8:
            # Edge case: missing contact details
            mobile = ""
            email = ""

        contact_rows.append([p.code, person, mobile, email, channel, lang, consent, opt_out])

    _write_csv(out_dir / "contacts.csv", contact_headers, contact_rows)

    # 3. outstanding_invoices.csv (~1,500 invoices for 300 parties = 5 per party)
    inv_headers = [
        "Party Code",
        "Party Name",
        "Voucher Key",
        "Vch No.",
        "Date",
        "Due Date",
        "Bill Amount",
        "Pending Amount",
        "Ref No.",
    ]
    inv_rows: list[list[object]] = []
    created_invoices: list[tuple[GeneratedParty, str, str, date, Decimal, Decimal]] = []
    vch_seq = 1
    for p_idx, p in enumerate(parties, start=1):
        inv_count = 5
        for k in range(inv_count):
            vkey = f"VCH-2026-{vch_seq:05d}"
            inv_no = f"INV/{2083}/{vch_seq:05d}"
            inv_date = base_date - timedelta(days=rng.randint(5, 95))
            due_dt: date | None = inv_date + timedelta(days=rng.choice([15, 30, 45]))
            bill_amt = Decimal(rng.randint(25, 450) * 100)
            if p_idx == 10 and k == 0:
                # High-value account (> NPR 250,000)
                bill_amt = Decimal("375000.00")
            pending_amt = bill_amt
            ref = f"REF-{vch_seq:05d}"

            # Edge cases
            if p_idx == 3 and k == 0:
                # Invoice without due date (do not guess)
                due_dt = None
                due_str = ""
            elif k % 3 == 1 and due_dt is not None:
                # Mix date formats (DD/MM/YYYY and DD-MM-YYYY) like real BUSY exports
                due_str = due_dt.strftime("%d/%m/%Y")
            elif due_dt is not None:
                due_str = due_dt.strftime("%Y-%m-%d")
            else:
                due_str = ""

            if p_idx == 4 and k == 0:
                # Disputed invoice
                ref = "DISPUTED-QUALITY-CLAIM"

            # Partial payment case (will also have a matching receipt below)
            if p_idx == 11 and k == 0:
                pending_amt = (bill_amt * Decimal("0.40")).quantize(Decimal("0.01"))

            inv_date_str = (
                inv_date.strftime("%d-%m-%Y") if vch_seq % 4 == 0 else inv_date.strftime("%Y-%m-%d")
            )
            inv_rows.append(
                [
                    p.code,
                    p.name,
                    vkey,
                    inv_no,
                    inv_date_str,
                    due_str,
                    _money_str(bill_amt),
                    _money_str(pending_amt),
                    ref,
                ]
            )
            created_invoices.append((p, vkey, inv_no, inv_date, bill_amt, pending_amt))
            vch_seq += 1

    # Seed 2 intentional duplicate rows inside outstanding_invoices.csv for quarantine testing
    inv_rows.append(list(inv_rows[0]))
    inv_rows.append(list(inv_rows[1]))
    _write_csv(out_dir / "outstanding_invoices.csv", inv_headers, inv_rows)

    # 4. receipts.xlsx (~800 receipts)
    rcpt_headers = [
        "Party Code",
        "Party Name",
        "Receipt Key",
        "Date",
        "Amount",
        "Ref / Invoice No.",
    ]
    rcpt_rows: list[list[object]] = []
    target_receipts = max(10, int(len(created_invoices) * 800 / 1500))
    for r_idx in range(1, target_receipts + 1):
        rkey = f"RCPT-2026-{r_idx:05d}"
        if r_idx == 1:
            # Explicit partial payment matching PTY-0011 invoice 0
            p, _, inv_no, inv_date, bill_amt, pending_amt = next(
                item for item in created_invoices if item[0].code == "PTY-0011"
            )
            amt = (bill_amt - pending_amt).quantize(Decimal("0.01"))
            r_date = (inv_date + timedelta(days=5)).strftime("%Y-%m-%d")
            rcpt_rows.append([p.code, p.name, rkey, r_date, _money_str(amt), inv_no])
        elif r_idx == 2:
            # Edge case: unallocatable payment (blank / unknown ref)
            p = parties[11]
            rcpt_rows.append(
                [p.code, p.name, rkey, base_date.strftime("%Y-%m-%d"), "12500.00", "UNMATCHED-CHQ"]
            )
        elif r_idx == 3:
            # Edge case: advance payment (no invoice yet)
            p = parties[12]
            rcpt_rows.append(
                [
                    p.code,
                    p.name,
                    rkey,
                    base_date.strftime("%Y-%m-%d"),
                    "50000.00",
                    "ADVANCE-DEPOSIT",
                ]
            )
        else:
            p, _, inv_no, inv_date, bill_amt, _ = created_invoices[
                (r_idx * 2) % len(created_invoices)
            ]
            amt = (bill_amt * Decimal("0.50")).quantize(Decimal("0.01"))
            r_date = (inv_date + timedelta(days=rng.randint(1, 12))).strftime("%Y-%m-%d")
            rcpt_rows.append([p.code, p.name, rkey, r_date, _money_str(amt), inv_no])

    _write_xlsx(out_dir / "receipts.xlsx", rcpt_headers, rcpt_rows)

    # 5. credit_notes.csv (linked + unlinked credit notes)
    cn_headers = ["Party Code", "Note No.", "Type", "Date", "Amount", "Against Invoice"]
    cn_rows: list[list[object]] = [
        [
            created_invoices[20][0].code,
            "CN-2026-0001",
            "credit_note",
            base_date.strftime("%Y-%m-%d"),
            "1500.00",
            created_invoices[20][2],
        ],
        [
            parties[14].code,
            "CN-2026-0002",
            "credit_note",
            base_date.strftime("%Y-%m-%d"),
            "2200.00",
            "",  # unlinked credit note -> flagged for reconciliation
        ],
    ]
    _write_csv(out_dir / "credit_notes.csv", cn_headers, cn_rows)

    # Known ground truth totals for verification against reconciled DB & reports
    party_gross_totals: dict[str, str] = {}
    party_pending_totals: dict[str, str] = {}
    for p, _, _, _, bill_amt, pending_amt in created_invoices:
        party_gross_totals[p.code] = _money_str(
            Decimal(party_gross_totals.get(p.code, "0.00")) + bill_amt
        )
        party_pending_totals[p.code] = _money_str(
            Decimal(party_pending_totals.get(p.code, "0.00")) + pending_amt
        )

    ground_truth = {
        "seed": seed,
        "num_parties": len(parties),
        "num_invoices": len(created_invoices),
        "num_receipts": len(rcpt_rows),
        "gross_invoice_total": _money_str(
            sum((x[4] for x in created_invoices), start=Decimal("0.00"))
        ),
        "busy_exported_pending_total": _money_str(
            sum((x[5] for x in created_invoices), start=Decimal("0.00"))
        ),
        "receipts_total": _money_str(
            sum((Decimal(str(r[4])) for r in rcpt_rows), start=Decimal("0.00"))
        ),
        "linked_credit_notes_total": "1500.00",
        "unlinked_credit_notes_total": "2200.00",
        "advance_receipt_amount": "50000.00",
        "unmatched_receipt_amount": "12500.00",
        "party_gross_totals": party_gross_totals,
        "party_pending_totals": party_pending_totals,
    }
    (out_dir / "ground_truth.json").write_text(
        json.dumps(ground_truth, indent=2), encoding="utf-8"
    )

    # --- Day 2 re-import dataset ---
    day2_date = base_date + timedelta(days=1)
    day2_party_rows = [list(r) for r in party_rows]
    # Changed party name on PTY-0010 (same busy_party_code, must update, NOT create duplicate)
    day2_party_rows[9][1] = f"{day2_party_rows[9][1]} (Renamed)"
    _write_xlsx(day2_dir / "party_master.xlsx", party_headers, day2_party_rows)

    day2_inv_rows: list[list[object]] = [
        # Updated balance on existing VCH-2026-00001
        [
            created_invoices[0][0].code,
            created_invoices[0][0].name,
            created_invoices[0][1],
            created_invoices[0][2],
            created_invoices[0][3].strftime("%Y-%m-%d"),
            (created_invoices[0][3] + timedelta(days=30)).strftime("%Y-%m-%d"),
            _money_str(created_invoices[0][4]),
            _money_str((created_invoices[0][4] * Decimal("0.50")).quantize(Decimal("0.01"))),
            "UPDATED-BALANCE",
        ],
        # Brand new Day 2 invoice
        [
            parties[0].code,
            parties[0].name,
            f"VCH-2026-{vch_seq + 1:05d}",
            f"INV/2083/{vch_seq + 1:05d}",
            day2_date.strftime("%Y-%m-%d"),
            (day2_date + timedelta(days=30)).strftime("%Y-%m-%d"),
            "25000.00",
            "25000.00",
            "DAY2-NEW",
        ],
    ]
    _write_csv(day2_dir / "outstanding_invoices.csv", inv_headers, day2_inv_rows)

    day2_rcpt_rows: list[list[object]] = [
        [
            created_invoices[0][0].code,
            created_invoices[0][0].name,
            f"RCPT-2026-{target_receipts + 1:05d}",
            day2_date.strftime("%Y-%m-%d"),
            _money_str((created_invoices[0][4] * Decimal("0.50")).quantize(Decimal("0.01"))),
            created_invoices[0][2],
        ]
    ]
    _write_xlsx(day2_dir / "receipts.xlsx", rcpt_headers, day2_rcpt_rows)
    _write_csv(day2_dir / "credit_notes.csv", cn_headers, cn_rows)
    _write_csv(day2_dir / "contacts.csv", contact_headers, contact_rows)

    # --- Bad files negative test set ---
    _write_csv(
        bad_dir / "missing_columns.csv",
        ["Party Code", "Vch No.", "Bill Amount"],
        [["PTY-0001", "INV/BAD/1", "1000.00"]],
    )
    _write_csv(
        bad_dir / "duplicate_rows.csv",
        inv_headers,
        [inv_rows[0], inv_rows[0]],
    )
    _write_csv(
        bad_dir / "bad_dates.csv",
        inv_headers,
        [
            [
                "PTY-0001",
                parties[0].name,
                "VCH-BAD-DATE-1",
                "INV/BAD/2",
                "2026-02-30",
                "not-a-date",
                "1000.00",
                "1000.00",
                "BAD-DATE",
            ]
        ],
    )
    _write_csv(
        bad_dir / "negative_amounts.csv",
        inv_headers,
        [
            [
                "PTY-0001",
                parties[0].name,
                "VCH-NEG-1",
                "INV/BAD/3",
                "2026-11-01",
                "2026-11-30",
                "-500.00",
                "-500.00",
                "NEG-AMT",
            ]
        ],
    )
    _write_csv(
        bad_dir / "text_in_amount.csv",
        inv_headers,
        [
            [
                "PTY-0001",
                parties[0].name,
                "VCH-TXT-1",
                "INV/BAD/4",
                "2026-11-01",
                "2026-11-30",
                "N/A",
                "ABC",
                "TXT-AMT",
            ]
        ],
    )
    # Wrong encoding (invalid UTF-8 bytes)
    (bad_dir / "wrong_encoding.csv").write_bytes(
        b"Party Code,Party Name,Voucher Key,Vch No.,Date,Due Date,Bill Amount,Pending Amount\n"
        b"PTY-0001,Bad\xff\xfeName,VCH-ENC-1,INV/BAD/5,2026-11-01,2026-11-30,100.00,100.00\n"
    )

    return {
        "parties": len(party_rows),
        "contacts": len(contact_rows),
        "invoices": len(inv_rows),
        "receipts": len(rcpt_rows),
        "credit_notes": len(cn_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic BUSY-like demo exports.")
    parser.add_argument("--parties", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("./exports/demo"))
    args = parser.parse_args()
    counts = generate_demo_dataset(num_parties=args.parties, seed=args.seed, out_dir=args.out)
    print(f"Generated BUSY demo dataset in {args.out}: {counts}")


if __name__ == "__main__":
    main()
