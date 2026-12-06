"""Company-timezone-aware Due & Ageing Engine without silent due-date guessing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models.core import Company
from shared.db.models.enums import InvoiceStatus, ReminderStage
from shared.db.models.receivables import Invoice, Party

_RANGE_RE = re.compile(r"^(\d+)-(\d+)$")
_PLUS_RE = re.compile(r"^(\d+)\+$")

DEFAULT_AGEING_BUCKETS: tuple[str, ...] = ("1-7", "8-15", "16-30", "31-60", "60+")


@dataclass(frozen=True)
class AgeingBucketDef:
    label: str
    min_days: int
    max_days: int | None


@dataclass(frozen=True)
class InvoiceDueEvaluation:
    invoice_id: int
    party_id: int
    invoice_number: str
    due_date: date | None
    due_date_missing: bool
    as_of_date: date
    days_until_due: int | None
    days_overdue: int | None
    due_state: str  # "missing_due_date" | "not_due_yet" | "pre_due" | "due_today" | "overdue"
    aging_bucket: str
    suggested_stage: ReminderStage | None
    outstanding_amount: Decimal


@dataclass(frozen=True)
class CompanyDueSnapshot:
    company_id: int
    timezone: str
    calculation_timestamp: datetime
    as_of_date: date
    items: list[InvoiceDueEvaluation]
    bucket_totals: dict[str, Decimal]
    bucket_counts: dict[str, int]


def parse_ageing_buckets(labels: list[str] | tuple[str, ...]) -> list[AgeingBucketDef]:
    """Parse configured bucket labels such as ['1-7', '8-15', '16-30', '31-60', '60+']."""
    parsed: list[AgeingBucketDef] = []
    for raw in labels:
        label = raw.strip()
        m_range = _RANGE_RE.match(label)
        if m_range:
            lo, hi = int(m_range.group(1)), int(m_range.group(2))
            parsed.append(AgeingBucketDef(label=label, min_days=lo, max_days=hi))
            continue
        m_plus = _PLUS_RE.match(label)
        if m_plus:
            lo = int(m_plus.group(1))
            parsed.append(AgeingBucketDef(label=label, min_days=lo, max_days=None))
            continue
        raise ValueError(f"Unsupported ageing bucket label: '{label}'")
    parsed.sort(key=lambda b: b.min_days)
    return parsed


def assign_ageing_bucket(days_overdue: int, buckets: list[AgeingBucketDef]) -> str:
    """Assign an overdue day count to the configured ageing bucket."""
    if days_overdue <= 0:
        return "current"
    for b in buckets:
        if b.max_days is None:
            if days_overdue >= b.min_days:
                return b.label
        elif b.min_days <= days_overdue <= b.max_days:
            return b.label
    # If there is a trailing '+' bucket slightly above min_days boundary (e.g. '60+' for 60 vs 61)
    for b in reversed(buckets):
        if b.max_days is None and days_overdue >= b.min_days:
            return b.label
    return buckets[-1].label if buckets else "60+"


def evaluate_invoice_due_state(
    *,
    invoice_id: int,
    party_id: int,
    invoice_number: str,
    due_date: date | None,
    due_date_missing: bool,
    outstanding_amount: Decimal,
    as_of_date: date,
    buckets: list[AgeingBucketDef] | None = None,
    pre_due_days: list[int] | None = None,
    overdue_2_min_days: int = 16,
    final_notice_min_days: int = 45,
) -> InvoiceDueEvaluation:
    """Evaluate due/overdue state in company timezone without guessing missing due dates."""
    if due_date_missing or due_date is None:
        return InvoiceDueEvaluation(
            invoice_id=invoice_id,
            party_id=party_id,
            invoice_number=invoice_number,
            due_date=None,
            due_date_missing=True,
            as_of_date=as_of_date,
            days_until_due=None,
            days_overdue=None,
            due_state="missing_due_date",
            aging_bucket="due_date_missing",
            suggested_stage=None,
            outstanding_amount=outstanding_amount,
        )

    bucket_defs = buckets or parse_ageing_buckets(DEFAULT_AGEING_BUCKETS)
    pre_days = set(pre_due_days or [3, 1])

    diff = (due_date - as_of_date).days
    if diff > 0:
        stage: ReminderStage | None = ReminderStage.PRE_DUE if diff in pre_days else None
        due_state = "pre_due" if stage == ReminderStage.PRE_DUE else "not_due_yet"
        return InvoiceDueEvaluation(
            invoice_id=invoice_id,
            party_id=party_id,
            invoice_number=invoice_number,
            due_date=due_date,
            due_date_missing=False,
            as_of_date=as_of_date,
            days_until_due=diff,
            days_overdue=0,
            due_state=due_state,
            aging_bucket="upcoming",
            suggested_stage=stage,
            outstanding_amount=outstanding_amount,
        )

    if diff == 0:
        return InvoiceDueEvaluation(
            invoice_id=invoice_id,
            party_id=party_id,
            invoice_number=invoice_number,
            due_date=due_date,
            due_date_missing=False,
            as_of_date=as_of_date,
            days_until_due=0,
            days_overdue=0,
            due_state="due_today",
            aging_bucket="due_today",
            suggested_stage=ReminderStage.DUE_TODAY,
            outstanding_amount=outstanding_amount,
        )

    days_overdue = -diff
    bucket_label = assign_ageing_bucket(days_overdue, bucket_defs)
    if days_overdue >= final_notice_min_days:
        overdue_stage = ReminderStage.FINAL_NOTICE
    elif days_overdue >= overdue_2_min_days:
        overdue_stage = ReminderStage.OVERDUE_2
    else:
        overdue_stage = ReminderStage.OVERDUE_1

    return InvoiceDueEvaluation(
        invoice_id=invoice_id,
        party_id=party_id,
        invoice_number=invoice_number,
        due_date=due_date,
        due_date_missing=False,
        as_of_date=as_of_date,
        days_until_due=0,
        days_overdue=days_overdue,
        due_state="overdue",
        aging_bucket=bucket_label,
        suggested_stage=overdue_stage,
        outstanding_amount=outstanding_amount,
    )


def build_company_due_snapshot(
    db: Session,
    *,
    company_id: int,
    as_of_utc: datetime | None = None,
    bucket_labels: list[str] | None = None,
    pre_due_days: list[int] | None = None,
    overdue_2_min_days: int = 16,
    final_notice_min_days: int = 45,
) -> CompanyDueSnapshot:
    """Compute a reproducible, company-timezone-aware due and ageing snapshot."""
    calc_ts = as_of_utc or datetime.now(UTC)
    if calc_ts.tzinfo is None:
        calc_ts = calc_ts.replace(tzinfo=UTC)

    tz_name = (
        db.execute(select(Company.timezone).where(Company.id == company_id)).scalar_one_or_none()
        or "Asia/Kathmandu"
    )
    local_date = calc_ts.astimezone(ZoneInfo(tz_name)).date()
    buckets = parse_ageing_buckets(bucket_labels or list(DEFAULT_AGEING_BUCKETS))

    rows = (
        db.execute(
            select(Invoice)
            .join(Party, Invoice.party_id == Party.id)
            .where(
                Invoice.company_id == company_id,
                Party.merged_into_party_id.is_(None),
                Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
            )
            .order_by(Invoice.due_date.asc(), Invoice.id.asc())
        )
        .scalars()
        .all()
    )

    items: list[InvoiceDueEvaluation] = []
    bucket_totals: dict[str, Decimal] = {}
    bucket_counts: dict[str, int] = {}

    for inv in rows:
        ev = evaluate_invoice_due_state(
            invoice_id=inv.id,
            party_id=inv.party_id,
            invoice_number=inv.invoice_number,
            due_date=inv.due_date,
            due_date_missing=inv.due_date_missing,
            outstanding_amount=inv.outstanding_amount,
            as_of_date=local_date,
            buckets=buckets,
            pre_due_days=pre_due_days,
            overdue_2_min_days=overdue_2_min_days,
            final_notice_min_days=final_notice_min_days,
        )
        items.append(ev)
        bucket_totals[ev.aging_bucket] = (
            bucket_totals.get(ev.aging_bucket, Decimal("0.00")) + inv.outstanding_amount
        )
        bucket_counts[ev.aging_bucket] = bucket_counts.get(ev.aging_bucket, 0) + 1

    return CompanyDueSnapshot(
        company_id=company_id,
        timezone=tz_name,
        calculation_timestamp=calc_ts,
        as_of_date=local_date,
        items=items,
        bucket_totals=bucket_totals,
        bucket_counts=bucket_counts,
    )
