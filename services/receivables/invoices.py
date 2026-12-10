"""Decimal-safe Invoice & Aging Engine with dispute and adjustment controls."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models.core import Company
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
)
from shared.db.models.notifications import ExceptionRecord
from shared.db.models.receivables import Adjustment, Invoice, PaymentAllocation
from shared.security.audit import AuditService

TWO_DP = Decimal("0.01")
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class InvoiceBalanceBreakdown:
    invoice_amount: Decimal
    allocated_amount: Decimal
    credit_adjustments: Decimal
    debit_adjustments: Decimal
    raw_outstanding: Decimal
    outstanding_amount: Decimal
    overpayment_amount: Decimal
    has_negative_anomaly: bool


def compute_invoice_outstanding(
    *,
    invoice_amount: Decimal,
    allocated_amount: Decimal = ZERO,
    credit_adjustments: Decimal = ZERO,
    debit_adjustments: Decimal = ZERO,
) -> InvoiceBalanceBreakdown:
    """Compute exact Decimal invoice outstanding without silently going negative.

    Formula:
        raw = invoice_amount - allocated_amount - credit_adjustments + debit_adjustments
    """
    inv = invoice_amount.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    alloc = allocated_amount.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    credits = credit_adjustments.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    debits = debit_adjustments.quantize(TWO_DP, rounding=ROUND_HALF_UP)

    raw = (inv - alloc - credits + debits).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    if raw < ZERO:
        return InvoiceBalanceBreakdown(
            invoice_amount=inv,
            allocated_amount=alloc,
            credit_adjustments=credits,
            debit_adjustments=debits,
            raw_outstanding=raw,
            outstanding_amount=ZERO,
            overpayment_amount=(-raw).quantize(TWO_DP, rounding=ROUND_HALF_UP),
            has_negative_anomaly=True,
        )
    return InvoiceBalanceBreakdown(
        invoice_amount=inv,
        allocated_amount=alloc,
        credit_adjustments=credits,
        debit_adjustments=debits,
        raw_outstanding=raw,
        outstanding_amount=raw,
        overpayment_amount=ZERO,
        has_negative_anomaly=False,
    )


def compute_due_aging(
    *,
    due_date: date | None,
    due_date_missing: bool,
    as_of_date: date,
) -> tuple[int, str]:
    """Return (days_overdue, aging_bucket) without guessing missing due dates."""
    if due_date_missing or due_date is None:
        return 0, "due_date_missing"
    delta = (as_of_date - due_date).days
    if delta < 0:
        return 0, "upcoming"
    if delta == 0:
        return 0, "due_today"
    if delta <= 7:
        return delta, "1-7"
    if delta <= 15:
        return delta, "8-15"
    if delta <= 30:
        return delta, "16-30"
    if delta <= 60:
        return delta, "31-60"
    return delta, "60+"


def company_today(db: Session, company_id: int) -> date:
    """Return today's local date in the company's configured timezone."""
    tz_name = (
        db.execute(select(Company.timezone).where(Company.id == company_id)).scalar_one_or_none()
        or "Asia/Kathmandu"
    )
    return datetime.now(ZoneInfo(tz_name)).date()


def derive_invoice_status(
    *,
    invoice_amount: Decimal,
    outstanding_amount: Decimal,
    is_disputed: bool,
    current_status: InvoiceStatus,
) -> InvoiceStatus:
    """Derive invoice lifecycle status consistently from verified state."""
    if current_status == InvoiceStatus.CANCELLED:
        return InvoiceStatus.CANCELLED
    if is_disputed:
        return InvoiceStatus.DISPUTED
    if outstanding_amount <= ZERO:
        return InvoiceStatus.PAID
    if outstanding_amount < invoice_amount:
        return InvoiceStatus.PARTIAL
    return InvoiceStatus.OPEN


def _ensure_balance_exception(
    db: Session,
    *,
    company_id: int,
    invoice: Invoice,
    details: str,
) -> None:
    existing = db.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company_id,
            ExceptionRecord.exception_type == ExceptionType.DISPUTED_BALANCE,
            ExceptionRecord.linked_entity_type == "invoice",
            ExceptionRecord.linked_entity_id == str(invoice.id),
            ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            ExceptionRecord(
                company_id=company_id,
                exception_type=ExceptionType.DISPUTED_BALANCE,
                linked_entity_type="invoice",
                linked_entity_id=str(invoice.id),
                severity=ExceptionSeverity.HIGH,
                status=ExceptionStatus.OPEN,
                details=details,
            )
        )


def recalculate_invoice_balance(
    db: Session,
    *,
    company_id: int,
    invoice: Invoice,
    raise_exception_on_negative: bool = True,
) -> InvoiceBalanceBreakdown:
    """Recompute and persist an invoice's outstanding_amount and status from active rows."""
    alloc_rows = (
        db.execute(
            select(PaymentAllocation.allocated_amount).where(
                PaymentAllocation.company_id == company_id,
                PaymentAllocation.invoice_id == invoice.id,
                PaymentAllocation.status == AllocationStatus.ACTIVE,
            )
        )
        .scalars()
        .all()
    )
    allocated_sum = sum(alloc_rows, start=ZERO)

    adj_rows = (
        db.execute(
            select(Adjustment).where(
                Adjustment.company_id == company_id,
                Adjustment.invoice_id == invoice.id,
                Adjustment.status == AdjustmentStatus.APPLIED,
            )
        )
        .scalars()
        .all()
    )
    credits = ZERO
    debits = ZERO
    for adj in adj_rows:
        if adj.adjustment_type == AdjustmentType.DEBIT_NOTE:
            debits += adj.amount
        else:
            credits += adj.amount

    breakdown = compute_invoice_outstanding(
        invoice_amount=invoice.invoice_amount,
        allocated_amount=allocated_sum,
        credit_adjustments=credits,
        debit_adjustments=debits,
    )

    if breakdown.has_negative_anomaly and raise_exception_on_negative:
        _ensure_balance_exception(
            db,
            company_id=company_id,
            invoice=invoice,
            details=(
                f"Invoice {invoice.invoice_number} over-allocated/adjusted: "
                f"bill={breakdown.invoice_amount}, allocated={breakdown.allocated_amount}, "
                f"credits={breakdown.credit_adjustments}, excess={breakdown.overpayment_amount}"
            ),
        )

    invoice.outstanding_amount = breakdown.outstanding_amount
    invoice.status = derive_invoice_status(
        invoice_amount=invoice.invoice_amount,
        outstanding_amount=breakdown.outstanding_amount,
        is_disputed=invoice.is_disputed,
        current_status=invoice.status,
    )
    return breakdown


def set_invoice_dispute(
    db: Session,
    *,
    company_id: int,
    invoice_id: int,
    is_disputed: bool,
    reason: str,
    actor_user_id: int,
    actor_role: str,
) -> Invoice:
    """Toggle dispute hold on an invoice and synchronize Exception Centre & audit trail."""
    invoice = db.execute(
        select(Invoice).where(Invoice.company_id == company_id, Invoice.id == invoice_id)
    ).scalar_one_or_none()
    if invoice is None:
        raise ValueError("Invoice not found")

    before = {
        "is_disputed": invoice.is_disputed,
        "status": invoice.status.value,
        "dispute_reason": invoice.dispute_reason,
    }
    invoice.is_disputed = is_disputed
    invoice.dispute_reason = reason.strip() if is_disputed else None
    invoice.disputed_at = datetime.now(UTC) if is_disputed else None
    recalculate_invoice_balance(db, company_id=company_id, invoice=invoice)

    if is_disputed:
        _ensure_balance_exception(
            db,
            company_id=company_id,
            invoice=invoice,
            details=f"Invoice {invoice.invoice_number} disputed: {reason.strip()}",
        )
    else:
        open_exc = db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.exception_type == ExceptionType.DISPUTED_BALANCE,
                ExceptionRecord.linked_entity_type == "invoice",
                ExceptionRecord.linked_entity_id == str(invoice.id),
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        ).scalar_one_or_none()
        if open_exc is not None:
            open_exc.status = ExceptionStatus.RESOLVED
            open_exc.resolution_reason = "dispute_cleared"
            open_exc.resolution_notes = reason.strip()
            open_exc.resolved_by_user_id = actor_user_id
            open_exc.resolved_at = datetime.now(UTC)

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="invoice.dispute_updated",
        entity_type="invoice",
        entity_id=invoice.id,
        before=before,
        after={
            "is_disputed": invoice.is_disputed,
            "status": invoice.status.value,
            "dispute_reason": invoice.dispute_reason,
        },
    )
    db.commit()
    db.refresh(invoice)
    return invoice
