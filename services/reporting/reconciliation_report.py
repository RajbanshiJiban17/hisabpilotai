"""Party-wise and invoice-wise reconciliation report reconciling to source export totals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.receivables.invoices import (
    TWO_DP,
    ZERO,
    company_today,
    compute_due_aging,
    compute_invoice_outstanding,
)
from shared.db.models.enums import AdjustmentStatus, AdjustmentType, AllocationStatus
from shared.db.models.receivables import (
    Adjustment,
    Invoice,
    Party,
    Payment,
    PaymentAllocation,
)


@dataclass(frozen=True)
class PartyReconciliationRow:
    party_id: int
    busy_party_code: str
    display_name: str
    invoice_count: int
    gross_invoice_amount: Decimal
    busy_pending_amount: Decimal
    allocated_amount: Decimal
    linked_credit_amount: Decimal
    linked_debit_amount: Decimal
    computed_outstanding: Decimal
    unapplied_payment_amount: Decimal
    advance_amount: Decimal
    variance_vs_busy: Decimal


@dataclass(frozen=True)
class InvoiceReconciliationRow:
    invoice_id: int
    busy_voucher_key: str
    invoice_number: str
    party_id: int
    busy_party_code: str
    party_name: str
    invoice_date: date
    due_date: date | None
    due_date_missing: bool
    days_overdue: int
    aging_bucket: str
    invoice_amount: Decimal
    busy_pending_amount: Decimal
    allocated_amount: Decimal
    linked_adjustment_net: Decimal
    computed_outstanding: Decimal
    variance_vs_busy: Decimal
    status: str
    is_disputed: bool


@dataclass(frozen=True)
class CompanyReconciliationTotals:
    as_of_date: date
    total_invoices_count: int
    gross_invoice_amount: Decimal
    busy_exported_pending_amount: Decimal
    total_allocations_applied: Decimal
    total_linked_credits: Decimal
    total_linked_debits: Decimal
    computed_net_outstanding: Decimal
    variance_vs_busy_pending: Decimal
    total_payments_received: Decimal
    total_payments_allocated: Decimal
    total_unapplied_receipts: Decimal
    total_advance_receipts: Decimal
    total_unlinked_adjustments: Decimal
    reconciliation_balanced: bool


@dataclass(frozen=True)
class ReconciliationReport:
    totals: CompanyReconciliationTotals
    party_rows: list[PartyReconciliationRow]
    invoice_rows: list[InvoiceReconciliationRow]


def build_reconciliation_report(
    db: Session,
    *,
    company_id: int,
    as_of_date: date | None = None,
) -> ReconciliationReport:
    """Build deterministic party-wise & invoice-wise reconciliation report as of a date."""
    eff_date = as_of_date or company_today(db, company_id)

    parties = (
        db.execute(
            select(Party)
            .where(Party.company_id == company_id, Party.merged_into_party_id.is_(None))
            .order_by(Party.busy_party_code.asc())
        )
        .scalars()
        .all()
    )
    party_map = {p.id: p for p in parties}

    invoices = (
        db.execute(
            select(Invoice)
            .where(Invoice.company_id == company_id, Invoice.invoice_date <= eff_date)
            .order_by(Invoice.invoice_date.asc(), Invoice.id.asc())
        )
        .scalars()
        .all()
    )
    payments = (
        db.execute(
            select(Payment).where(
                Payment.company_id == company_id, Payment.payment_date <= eff_date
            )
        )
        .scalars()
        .all()
    )
    payment_ids = {p.id for p in payments}

    allocations = (
        db.execute(
            select(PaymentAllocation).where(
                PaymentAllocation.company_id == company_id,
                PaymentAllocation.status == AllocationStatus.ACTIVE,
            )
        )
        .scalars()
        .all()
    )
    adjustments = (
        db.execute(
            select(Adjustment).where(
                Adjustment.company_id == company_id,
                Adjustment.adjustment_date <= eff_date,
            )
        )
        .scalars()
        .all()
    )

    alloc_by_invoice: dict[int, Decimal] = {}
    alloc_by_payment: dict[int, Decimal] = {}
    for alloc in allocations:
        if alloc.payment_id not in payment_ids:
            continue
        alloc_by_invoice[alloc.invoice_id] = (
            alloc_by_invoice.get(alloc.invoice_id, ZERO) + alloc.allocated_amount
        )
        alloc_by_payment[alloc.payment_id] = (
            alloc_by_payment.get(alloc.payment_id, ZERO) + alloc.allocated_amount
        )

    credit_by_invoice: dict[int, Decimal] = {}
    debit_by_invoice: dict[int, Decimal] = {}
    unlinked_adj_total = ZERO
    for adj in adjustments:
        if adj.status == AdjustmentStatus.UNLINKED or adj.invoice_id is None:
            unlinked_adj_total += adj.amount
            continue
        if adj.adjustment_type == AdjustmentType.DEBIT_NOTE:
            debit_by_invoice[adj.invoice_id] = (
                debit_by_invoice.get(adj.invoice_id, ZERO) + adj.amount
            )
        else:
            credit_by_invoice[adj.invoice_id] = (
                credit_by_invoice.get(adj.invoice_id, ZERO) + adj.amount
            )

    invoice_rows: list[InvoiceReconciliationRow] = []
    party_acc: dict[int, dict[str, Decimal | int]] = {
        p.id: {
            "invoice_count": 0,
            "gross": ZERO,
            "busy_pending": ZERO,
            "alloc": ZERO,
            "credits": ZERO,
            "debits": ZERO,
            "computed": ZERO,
            "unapplied": ZERO,
            "advance": ZERO,
        }
        for p in parties
    }

    gross_total = ZERO
    busy_pending_total = ZERO
    alloc_applied_total = ZERO
    credits_total = ZERO
    debits_total = ZERO
    computed_total = ZERO

    for inv in invoices:
        alloc_sum = alloc_by_invoice.get(inv.id, ZERO)
        credit_sum = credit_by_invoice.get(inv.id, ZERO)
        debit_sum = debit_by_invoice.get(inv.id, ZERO)
        bd = compute_invoice_outstanding(
            invoice_amount=inv.invoice_amount,
            allocated_amount=alloc_sum,
            credit_adjustments=credit_sum,
            debit_adjustments=debit_sum,
        )
        busy_pending = (
            inv.busy_pending_amount
            if inv.busy_pending_amount is not None
            else inv.outstanding_amount
        ).quantize(TWO_DP, rounding=ROUND_HALF_UP)

        variance = (bd.outstanding_amount - busy_pending).quantize(
            TWO_DP, rounding=ROUND_HALF_UP
        )
        days_overdue, bucket = compute_due_aging(
            due_date=inv.due_date,
            due_date_missing=inv.due_date_missing,
            as_of_date=eff_date,
        )

        party = party_map.get(inv.party_id)
        p_code = party.busy_party_code if party else f"#{inv.party_id}"
        p_name = party.display_name if party else "Unknown"

        invoice_rows.append(
            InvoiceReconciliationRow(
                invoice_id=inv.id,
                busy_voucher_key=inv.busy_voucher_key,
                invoice_number=inv.invoice_number,
                party_id=inv.party_id,
                busy_party_code=p_code,
                party_name=p_name,
                invoice_date=inv.invoice_date,
                due_date=inv.due_date,
                due_date_missing=inv.due_date_missing,
                days_overdue=days_overdue,
                aging_bucket=bucket,
                invoice_amount=bd.invoice_amount,
                busy_pending_amount=busy_pending,
                allocated_amount=bd.allocated_amount,
                linked_adjustment_net=(debit_sum - credit_sum).quantize(
                    TWO_DP, rounding=ROUND_HALF_UP
                ),
                computed_outstanding=bd.outstanding_amount,
                variance_vs_busy=variance,
                status=inv.status.value,
                is_disputed=inv.is_disputed,
            )
        )

        gross_total += bd.invoice_amount
        busy_pending_total += busy_pending
        alloc_applied_total += bd.allocated_amount
        credits_total += credit_sum
        debits_total += debit_sum
        computed_total += bd.outstanding_amount

        if inv.party_id in party_acc:
            acc = party_acc[inv.party_id]
            acc["invoice_count"] = int(acc["invoice_count"]) + 1
            acc["gross"] = Decimal(acc["gross"]) + bd.invoice_amount
            acc["busy_pending"] = Decimal(acc["busy_pending"]) + busy_pending
            acc["alloc"] = Decimal(acc["alloc"]) + bd.allocated_amount
            acc["credits"] = Decimal(acc["credits"]) + credit_sum
            acc["debits"] = Decimal(acc["debits"]) + debit_sum
            acc["computed"] = Decimal(acc["computed"]) + bd.outstanding_amount

    total_pay_received = ZERO
    total_pay_allocated = ZERO
    total_unapplied = ZERO
    total_advance = ZERO

    for pay in payments:
        p_alloc = alloc_by_payment.get(pay.id, ZERO)
        p_unapplied = max(ZERO, (pay.amount - p_alloc).quantize(TWO_DP, rounding=ROUND_HALF_UP))
        total_pay_received += pay.amount
        total_pay_allocated += p_alloc
        if pay.is_advance:
            total_advance += p_unapplied
        else:
            total_unapplied += p_unapplied

        if pay.party_id is not None and pay.party_id in party_acc:
            acc = party_acc[pay.party_id]
            if pay.is_advance:
                acc["advance"] = Decimal(acc["advance"]) + p_unapplied
            else:
                acc["unapplied"] = Decimal(acc["unapplied"]) + p_unapplied

    party_rows: list[PartyReconciliationRow] = []
    for p in parties:
        acc = party_acc[p.id]
        inv_cnt = int(acc["invoice_count"])
        unapplied = Decimal(acc["unapplied"]).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        advance = Decimal(acc["advance"]).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        if inv_cnt == 0 and unapplied == ZERO and advance == ZERO:
            continue
        computed = Decimal(acc["computed"]).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        busy_pend = Decimal(acc["busy_pending"]).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        party_rows.append(
            PartyReconciliationRow(
                party_id=p.id,
                busy_party_code=p.busy_party_code,
                display_name=p.display_name,
                invoice_count=inv_cnt,
                gross_invoice_amount=Decimal(acc["gross"]).quantize(TWO_DP, rounding=ROUND_HALF_UP),
                busy_pending_amount=busy_pend,
                allocated_amount=Decimal(acc["alloc"]).quantize(TWO_DP, rounding=ROUND_HALF_UP),
                linked_credit_amount=Decimal(acc["credits"]).quantize(
                    TWO_DP, rounding=ROUND_HALF_UP
                ),
                linked_debit_amount=Decimal(acc["debits"]).quantize(TWO_DP, rounding=ROUND_HALF_UP),
                computed_outstanding=computed,
                unapplied_payment_amount=unapplied,
                advance_amount=advance,
                variance_vs_busy=(computed - busy_pend).quantize(TWO_DP, rounding=ROUND_HALF_UP),
            )
        )

    totals = CompanyReconciliationTotals(
        as_of_date=eff_date,
        total_invoices_count=len(invoice_rows),
        gross_invoice_amount=gross_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        busy_exported_pending_amount=busy_pending_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_allocations_applied=alloc_applied_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_linked_credits=credits_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_linked_debits=debits_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        computed_net_outstanding=computed_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        variance_vs_busy_pending=(computed_total - busy_pending_total).quantize(
            TWO_DP, rounding=ROUND_HALF_UP
        ),
        total_payments_received=total_pay_received.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_payments_allocated=total_pay_allocated.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_unapplied_receipts=total_unapplied.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_advance_receipts=total_advance.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        total_unlinked_adjustments=unlinked_adj_total.quantize(TWO_DP, rounding=ROUND_HALF_UP),
        reconciliation_balanced=(
            alloc_applied_total.quantize(TWO_DP) == total_pay_allocated.quantize(TWO_DP)
            and (total_pay_allocated + total_unapplied + total_advance).quantize(TWO_DP)
            == total_pay_received.quantize(TWO_DP)
        ),
    )
    return ReconciliationReport(totals=totals, party_rows=party_rows, invoice_rows=invoice_rows)
