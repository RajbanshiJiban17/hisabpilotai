"""Payment reconciliation engine: exact auto-allocation, heuristic flagging, and advances."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.receivables.invoices import TWO_DP, ZERO, recalculate_invoice_balance
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationMethod,
    AllocationStatus,
    ConfidenceLevel,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    PaymentStatus,
)
from shared.db.models.notifications import ExceptionRecord
from shared.db.models.receivables import Adjustment, Invoice, Party, Payment, PaymentAllocation
from shared.security.audit import AuditService

_ADVANCE_KEYWORDS = ("ADVANCE", "DEPOSIT", "ON ACCOUNT", "PREPAY", "TOKEN")


@dataclass(frozen=True)
class ReconciliationSummary:
    processed_payments: int
    exact_allocations_created: int
    matched_count: int
    partial_count: int
    ambiguous_count: int
    unmatched_count: int
    advance_count: int
    unlinked_adjustments_flagged: int


def _effective_party_id(party_map: dict[int, Party], party_id: int | None) -> int | None:
    if party_id is None:
        return None
    cur = party_id
    seen: set[int] = set()
    while cur in party_map and party_map[cur].merged_into_party_id is not None:
        if cur in seen:
            break
        seen.add(cur)
        nxt = party_map[cur].merged_into_party_id
        if nxt is None:
            break
        cur = nxt
    return cur


def _active_payment_allocated(db: Session, *, company_id: int, payment_id: int) -> Decimal:
    rows = (
        db.execute(
            select(PaymentAllocation.allocated_amount).where(
                PaymentAllocation.company_id == company_id,
                PaymentAllocation.payment_id == payment_id,
                PaymentAllocation.status == AllocationStatus.ACTIVE,
            )
        )
        .scalars()
        .all()
    )
    return sum(rows, start=ZERO).quantize(TWO_DP, rounding=ROUND_HALF_UP)


def _sync_payment_totals(db: Session, *, company_id: int, payment: Payment) -> None:
    allocated = _active_payment_allocated(db, company_id=company_id, payment_id=payment.id)
    unallocated = (payment.amount - allocated).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    if unallocated < ZERO:
        unallocated = ZERO
    payment.unallocated_amount = unallocated
    if allocated > ZERO and unallocated == ZERO:
        payment.status = PaymentStatus.MATCHED
        payment.is_advance = False
    elif allocated > ZERO and unallocated > ZERO:
        payment.status = PaymentStatus.PARTIAL


def _ensure_exception(
    db: Session,
    *,
    company_id: int,
    exception_type: ExceptionType,
    linked_entity_type: str,
    linked_entity_id: str,
    severity: ExceptionSeverity,
    details: str,
) -> None:
    existing = db.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company_id,
            ExceptionRecord.exception_type == exception_type,
            ExceptionRecord.linked_entity_type == linked_entity_type,
            ExceptionRecord.linked_entity_id == linked_entity_id,
            ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            ExceptionRecord(
                company_id=company_id,
                exception_type=exception_type,
                linked_entity_type=linked_entity_type,
                linked_entity_id=linked_entity_id,
                severity=severity,
                status=ExceptionStatus.OPEN,
                details=details,
            )
        )


def _resolve_linked_payment_exceptions(
    db: Session,
    *,
    company_id: int,
    payment_id: int,
    reason: str,
    notes: str,
    actor_user_id: int | None,
) -> None:
    now = datetime.now(UTC)
    rows = (
        db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.linked_entity_type == "payment",
                ExceptionRecord.linked_entity_id == str(payment_id),
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        )
        .scalars()
        .all()
    )
    for exc in rows:
        exc.status = ExceptionStatus.RESOLVED
        exc.resolution_reason = reason
        exc.resolution_notes = notes
        exc.resolved_by_user_id = actor_user_id
        exc.resolved_at = now


def reconcile_company_payments(
    db: Session,
    *,
    company_id: int,
    actor_user_id: int | None = None,
    actor_role: str = "system",
) -> ReconciliationSummary:
    """Reconcile unallocated/unmatched payments deterministically with zero silent guessing.

    Rules:
    - Exact invoice number / BUSY voucher key match (with party consistency) -> auto-allocate
      capped strictly by min(payment.unallocated_amount, invoice.outstanding_amount).
    - Heuristic / multi-candidate / party-mismatch matches -> never auto-allocate; mark AMBIGUOUS
      and raise an Exception Centre item with explicit confidence level and candidate list.
    - Advance / deposit receipts -> kept separately (is_advance=True) without guessing an invoice.
    - Unmatched receipts or unlinked credit notes -> raise Exception Centre items for review.
    """
    parties = (
        db.execute(select(Party).where(Party.company_id == company_id)).scalars().all()
    )
    party_map = {p.id: p for p in parties}

    invoices = (
        db.execute(
            select(Invoice)
            .where(Invoice.company_id == company_id)
            .order_by(Invoice.invoice_date.asc(), Invoice.id.asc())
        )
        .scalars()
        .all()
    )
    for inv in invoices:
        recalculate_invoice_balance(db, company_id=company_id, invoice=inv)

    inv_by_number: dict[str, list[Invoice]] = {}
    inv_by_vkey: dict[str, Invoice] = {}
    inv_by_party: dict[int, list[Invoice]] = {}
    for inv in invoices:
        inv_by_number.setdefault(inv.invoice_number.strip().upper(), []).append(inv)
        inv_by_vkey[inv.busy_voucher_key.strip().upper()] = inv
        eff_pid = _effective_party_id(party_map, inv.party_id)
        if eff_pid is not None:
            inv_by_party.setdefault(eff_pid, []).append(inv)

    payments = (
        db.execute(
            select(Payment)
            .where(Payment.company_id == company_id)
            .order_by(Payment.payment_date.asc(), Payment.id.asc())
        )
        .scalars()
        .all()
    )

    exact_created = 0
    matched_count = 0
    partial_count = 0
    ambiguous_count = 0
    unmatched_count = 0
    advance_count = 0

    for pay in payments:
        _sync_payment_totals(db, company_id=company_id, payment=pay)
        if pay.unallocated_amount <= ZERO:
            matched_count += 1
            continue

        ref_raw = (pay.reference or "").strip()
        ref_upper = ref_raw.upper()
        pay_party_eff = _effective_party_id(party_map, pay.party_id)

        # 1. Exact voucher/invoice reference lookup
        exact_candidates: list[Invoice] = []
        if ref_upper:
            if ref_upper in inv_by_vkey:
                exact_candidates = [inv_by_vkey[ref_upper]]
            elif ref_upper in inv_by_number:
                exact_candidates = list(inv_by_number[ref_upper])

        if len(exact_candidates) == 1:
            target = exact_candidates[0]
            target_party_eff = _effective_party_id(party_map, target.party_id)

            if pay_party_eff is not None and target_party_eff != pay_party_eff:
                note = (
                    f"Reference '{ref_raw}' matched invoice {target.invoice_number} "
                    "on a different party; review required."
                )
                pay.status = PaymentStatus.AMBIGUOUS
                pay.confidence_level = ConfidenceLevel.LOW
                pay.reconciliation_notes = note
                _ensure_exception(
                    db,
                    company_id=company_id,
                    exception_type=ExceptionType.UNMATCHED_PAYMENT,
                    linked_entity_type="payment",
                    linked_entity_id=str(pay.id),
                    severity=ExceptionSeverity.HIGH,
                    details=note,
                )
                ambiguous_count += 1
                continue

            if target.is_disputed or target.status in {
                InvoiceStatus.DISPUTED,
                InvoiceStatus.CANCELLED,
            }:
                note = (
                    f"Matched {target.invoice_number}, but invoice is {target.status.value}; "
                    "not auto-allocated."
                )
                pay.status = PaymentStatus.AMBIGUOUS
                pay.confidence_level = ConfidenceLevel.HIGH
                pay.reconciliation_notes = note
                _ensure_exception(
                    db,
                    company_id=company_id,
                    exception_type=ExceptionType.DISPUTED_BALANCE,
                    linked_entity_type="payment",
                    linked_entity_id=str(pay.id),
                    severity=ExceptionSeverity.HIGH,
                    details=note,
                )
                ambiguous_count += 1
                continue

            # Ensure we never duplicate exact auto-allocation for same payment+invoice
            existing_alloc = db.execute(
                select(PaymentAllocation).where(
                    PaymentAllocation.company_id == company_id,
                    PaymentAllocation.payment_id == pay.id,
                    PaymentAllocation.invoice_id == target.id,
                    PaymentAllocation.status == AllocationStatus.ACTIVE,
                )
            ).scalar_one_or_none()

            if existing_alloc is None:
                avail_inv = max(ZERO, target.outstanding_amount)
                avail_pay = max(ZERO, pay.unallocated_amount)
                alloc_amt = min(avail_pay, avail_inv).quantize(TWO_DP, rounding=ROUND_HALF_UP)

                if alloc_amt > ZERO:
                    conf = (
                        ConfidenceLevel.EXACT
                        if pay_party_eff is not None
                        else ConfidenceLevel.HIGH
                    )
                    score = Decimal("100.00") if conf == ConfidenceLevel.EXACT else Decimal("95.00")
                    if pay.party_id is None:
                        pay.party_id = target.party_id
                    db.add(
                        PaymentAllocation(
                            company_id=company_id,
                            payment_id=pay.id,
                            invoice_id=target.id,
                            allocated_amount=alloc_amt,
                            matching_method=AllocationMethod.EXACT_REF,
                            confidence_level=conf,
                            confidence_score=score,
                            notes=f"Exact reference match '{ref_raw}'",
                            created_by_user_id=actor_user_id,
                            status=AllocationStatus.ACTIVE,
                        )
                    )
                    db.flush()
                    exact_created += 1
                    recalculate_invoice_balance(db, company_id=company_id, invoice=target)
                    _sync_payment_totals(db, company_id=company_id, payment=pay)
                    pay.confidence_level = conf

                    if pay.unallocated_amount == ZERO:
                        note = (
                            f"Fully allocated to {target.invoice_number} "
                            f"(confidence={conf.value})."
                        )
                        pay.reconciliation_notes = note
                        _resolve_linked_payment_exceptions(
                            db,
                            company_id=company_id,
                            payment_id=pay.id,
                            reason="exact_reference_reconciled",
                            notes=note,
                            actor_user_id=actor_user_id,
                        )
                        matched_count += 1
                    else:
                        note = (
                            f"Allocated {alloc_amt} to {target.invoice_number}; "
                            f"unapplied remainder {pay.unallocated_amount} requires review."
                        )
                        pay.status = PaymentStatus.PARTIAL
                        pay.reconciliation_notes = note
                        _ensure_exception(
                            db,
                            company_id=company_id,
                            exception_type=ExceptionType.UNMATCHED_PAYMENT,
                            linked_entity_type="payment",
                            linked_entity_id=str(pay.id),
                            severity=ExceptionSeverity.MEDIUM,
                            details=note,
                        )
                        partial_count += 1
                    continue

                # Invoice already has 0 outstanding; cannot allocate without exceeding balance
                note = (
                    f"Receipt {pay.busy_receipt_key} ({pay.unallocated_amount}) references "
                    f"{target.invoice_number}, which already has 0.00 outstanding."
                )
                pay.status = PaymentStatus.AMBIGUOUS
                pay.confidence_level = ConfidenceLevel.HIGH
                pay.reconciliation_notes = note
                _ensure_exception(
                    db,
                    company_id=company_id,
                    exception_type=ExceptionType.DISPUTED_BALANCE,
                    linked_entity_type="payment",
                    linked_entity_id=str(pay.id),
                    severity=ExceptionSeverity.HIGH,
                    details=note,
                )
                ambiguous_count += 1
                continue

            # Already has an active allocation to this invoice but still has unallocated remainder
            partial_count += 1
            continue

        if len(exact_candidates) > 1:
            inv_list = ", ".join(c.invoice_number for c in exact_candidates[:5])
            note = (
                f"Ambiguous reference '{ref_raw}' matched multiple invoices: {inv_list}."
            )
            pay.status = PaymentStatus.AMBIGUOUS
            pay.confidence_level = ConfidenceLevel.LOW
            pay.reconciliation_notes = note
            _ensure_exception(
                db,
                company_id=company_id,
                exception_type=ExceptionType.UNMATCHED_PAYMENT,
                linked_entity_type="payment",
                linked_entity_id=str(pay.id),
                severity=ExceptionSeverity.MEDIUM,
                details=note,
            )
            ambiguous_count += 1
            continue

        # 2. Advance / unapplied deposit check (kept separately, never guessed onto an invoice)
        if any(kw in ref_upper for kw in _ADVANCE_KEYWORDS):
            note = (
                f"Advance / unapplied deposit ({pay.unallocated_amount}); kept separately."
            )
            pay.is_advance = True
            pay.status = PaymentStatus.UNMATCHED
            pay.confidence_level = ConfidenceLevel.NONE
            pay.reconciliation_notes = note
            _ensure_exception(
                db,
                company_id=company_id,
                exception_type=ExceptionType.UNMATCHED_PAYMENT,
                linked_entity_type="payment",
                linked_entity_id=str(pay.id),
                severity=ExceptionSeverity.LOW,
                details=note,
            )
            advance_count += 1
            continue

        # 3. Heuristic match check (amount/date on same party) -> flag AMBIGUOUS, no auto-alloc
        if pay_party_eff is not None:
            party_open = [
                inv
                for inv in inv_by_party.get(pay_party_eff, [])
                if inv.outstanding_amount > ZERO
                and not inv.is_disputed
                and inv.status != InvoiceStatus.CANCELLED
            ]
            amt_candidates = [
                inv
                for inv in party_open
                if inv.outstanding_amount == pay.unallocated_amount
                and abs((pay.payment_date - inv.invoice_date).days) <= 45
            ]
            if amt_candidates:
                cand_refs = ", ".join(c.invoice_number for c in amt_candidates[:4])
                conf = (
                    ConfidenceLevel.MEDIUM
                    if len(amt_candidates) == 1
                    else ConfidenceLevel.LOW
                )
                note = (
                    f"Heuristic amount match ({conf.value} confidence) against [{cand_refs}]; "
                    "manual confirmation required (no silent auto-allocation)."
                )
                pay.status = PaymentStatus.AMBIGUOUS
                pay.confidence_level = conf
                pay.reconciliation_notes = note
                _ensure_exception(
                    db,
                    company_id=company_id,
                    exception_type=ExceptionType.UNMATCHED_PAYMENT,
                    linked_entity_type="payment",
                    linked_entity_id=str(pay.id),
                    severity=ExceptionSeverity.MEDIUM,
                    details=note,
                )
                ambiguous_count += 1
                continue

        # 4. Truly unmatched receipt
        pay.status = PaymentStatus.UNMATCHED
        pay.confidence_level = ConfidenceLevel.NONE
        pay.reconciliation_notes = (
            "Missing party on receipt"
            if pay_party_eff is None
            else f"No matching invoice for reference '{ref_raw or '(blank)'}'"
        )
        _ensure_exception(
            db,
            company_id=company_id,
            exception_type=ExceptionType.UNMATCHED_PAYMENT,
            linked_entity_type="payment",
            linked_entity_id=str(pay.id),
            severity=ExceptionSeverity.HIGH if pay_party_eff is None else ExceptionSeverity.MEDIUM,
            details=f"Receipt {pay.busy_receipt_key}: {pay.reconciliation_notes}",
        )
        unmatched_count += 1

    # 5. Flag any unlinked adjustments (PDF section 13: do not silently apply)
    unlinked_adjs = (
        db.execute(
            select(Adjustment).where(
                Adjustment.company_id == company_id,
                Adjustment.status == AdjustmentStatus.UNLINKED,
            )
        )
        .scalars()
        .all()
    )
    for adj in unlinked_adjs:
        _ensure_exception(
            db,
            company_id=company_id,
            exception_type=ExceptionType.DISPUTED_BALANCE,
            linked_entity_type="adjustment",
            linked_entity_id=str(adj.id),
            severity=ExceptionSeverity.MEDIUM,
            details=(
                f"Unlinked {adj.adjustment_type.value} {adj.source_reference} "
                f"({adj.amount}) requires invoice linkage before applying."
            ),
        )

    # Final pass: recompute all invoices so balances strictly satisfy formula
    for inv in invoices:
        recalculate_invoice_balance(db, company_id=company_id, invoice=inv)

    if actor_user_id is not None or actor_role != "system":
        AuditService.record_event(
            db,
            company_id=company_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="payments.reconcile_run",
            entity_type="company",
            entity_id=company_id,
            after={
                "processed_payments": len(payments),
                "exact_allocations_created": exact_created,
                "matched": matched_count,
                "partial": partial_count,
                "ambiguous": ambiguous_count,
                "unmatched": unmatched_count,
                "advance": advance_count,
                "unlinked_adjustments": len(unlinked_adjs),
            },
        )

    return ReconciliationSummary(
        processed_payments=len(payments),
        exact_allocations_created=exact_created,
        matched_count=matched_count,
        partial_count=partial_count,
        ambiguous_count=ambiguous_count,
        unmatched_count=unmatched_count,
        advance_count=advance_count,
        unlinked_adjustments_flagged=len(unlinked_adjs),
    )


def allocate_payment_manually(
    db: Session,
    *,
    company_id: int,
    payment_id: int,
    invoice_id: int,
    amount: Decimal | None,
    notes: str,
    actor_user_id: int,
    actor_role: str,
) -> PaymentAllocation:
    """Manually allocate available payment balance to an open invoice without exceeding limits."""
    payment = db.execute(
        select(Payment).where(Payment.company_id == company_id, Payment.id == payment_id)
    ).scalar_one_or_none()
    if payment is None:
        raise ValueError("Payment not found")

    invoice = db.execute(
        select(Invoice).where(Invoice.company_id == company_id, Invoice.id == invoice_id)
    ).scalar_one_or_none()
    if invoice is None:
        raise ValueError("Invoice not found")

    if invoice.status == InvoiceStatus.CANCELLED or invoice.is_disputed:
        raise ValueError("Cannot allocate payment to a disputed or cancelled invoice")

    _sync_payment_totals(db, company_id=company_id, payment=payment)
    recalculate_invoice_balance(db, company_id=company_id, invoice=invoice)

    if payment.unallocated_amount <= ZERO:
        raise ValueError("Payment has no remaining unallocated balance")
    if invoice.outstanding_amount <= ZERO:
        raise ValueError("Invoice has no remaining outstanding balance")

    max_alloc = min(payment.unallocated_amount, invoice.outstanding_amount).quantize(
        TWO_DP, rounding=ROUND_HALF_UP
    )
    target_amount = (
        max_alloc
        if amount is None
        else amount.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    )
    if target_amount <= ZERO:
        raise ValueError("Allocation amount must be positive")
    if target_amount > payment.unallocated_amount:
        raise ValueError(
            f"Allocation {target_amount} exceeds unallocated amount {payment.unallocated_amount}"
        )
    if target_amount > invoice.outstanding_amount:
        raise ValueError(
            f"Allocation {target_amount} exceeds invoice outstanding {invoice.outstanding_amount}"
        )

    if payment.party_id is None:
        payment.party_id = invoice.party_id

    alloc = PaymentAllocation(
        company_id=company_id,
        payment_id=payment.id,
        invoice_id=invoice.id,
        allocated_amount=target_amount,
        matching_method=AllocationMethod.MANUAL,
        confidence_level=ConfidenceLevel.EXACT,
        confidence_score=Decimal("100.00"),
        notes=notes.strip() or "Manual allocation",
        created_by_user_id=actor_user_id,
        status=AllocationStatus.ACTIVE,
    )
    db.add(alloc)
    db.flush()

    recalculate_invoice_balance(db, company_id=company_id, invoice=invoice)
    _sync_payment_totals(db, company_id=company_id, payment=payment)
    manual_note = f"Manually allocated {target_amount} to {invoice.invoice_number}"
    payment.confidence_level = ConfidenceLevel.EXACT
    payment.reconciliation_notes = manual_note
    if payment.unallocated_amount == ZERO:
        _resolve_linked_payment_exceptions(
            db,
            company_id=company_id,
            payment_id=payment.id,
            reason="manual_allocation",
            notes=manual_note,
            actor_user_id=actor_user_id,
        )

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="payment.allocated_manually",
        entity_type="payment_allocation",
        entity_id=alloc.id,
        after={
            "payment_id": payment.id,
            "invoice_id": invoice.id,
            "allocated_amount": str(target_amount),
            "payment_unallocated_after": str(payment.unallocated_amount),
            "invoice_outstanding_after": str(invoice.outstanding_amount),
        },
    )
    db.commit()
    db.refresh(alloc)
    return alloc


def reverse_payment_allocation(
    db: Session,
    *,
    company_id: int,
    allocation_id: int,
    reason: str,
    actor_user_id: int,
    actor_role: str,
) -> PaymentAllocation:
    """Reverse an active payment allocation and restore invoice/payment balances cleanly."""
    alloc = db.execute(
        select(PaymentAllocation).where(
            PaymentAllocation.company_id == company_id,
            PaymentAllocation.id == allocation_id,
        )
    ).scalar_one_or_none()
    if alloc is None:
        raise ValueError("Allocation not found")
    if alloc.status != AllocationStatus.ACTIVE:
        raise ValueError("Only active allocations can be reversed")

    alloc.status = AllocationStatus.REVERSED
    alloc.notes = f"{alloc.notes or ''} | Reversed: {reason.strip()}".strip(" |")

    invoice = db.execute(
        select(Invoice).where(Invoice.company_id == company_id, Invoice.id == alloc.invoice_id)
    ).scalar_one()
    payment = db.execute(
        select(Payment).where(Payment.company_id == company_id, Payment.id == alloc.payment_id)
    ).scalar_one()

    recalculate_invoice_balance(db, company_id=company_id, invoice=invoice)
    _sync_payment_totals(db, company_id=company_id, payment=payment)
    if payment.unallocated_amount == payment.amount:
        payment.status = PaymentStatus.UNMATCHED

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="payment.allocation_reversed",
        entity_type="payment_allocation",
        entity_id=alloc.id,
        after={"reason": reason.strip(), "amount": str(alloc.allocated_amount)},
    )
    db.commit()
    db.refresh(alloc)
    return alloc


def link_adjustment_to_invoice(
    db: Session,
    *,
    company_id: int,
    adjustment_id: int,
    invoice_id: int,
    actor_user_id: int,
    actor_role: str,
) -> Adjustment:
    """Link an unlinked credit/debit adjustment to an invoice and recompute balance."""
    adj = db.execute(
        select(Adjustment).where(
            Adjustment.company_id == company_id, Adjustment.id == adjustment_id
        )
    ).scalar_one_or_none()
    if adj is None:
        raise ValueError("Adjustment not found")

    invoice = db.execute(
        select(Invoice).where(Invoice.company_id == company_id, Invoice.id == invoice_id)
    ).scalar_one_or_none()
    if invoice is None:
        raise ValueError("Invoice not found")

    if adj.adjustment_type != AdjustmentType.DEBIT_NOTE and adj.amount > invoice.outstanding_amount:
        raise ValueError(
            f"Adjustment {adj.amount} exceeds invoice outstanding {invoice.outstanding_amount}"
        )

    adj.invoice_id = invoice.id
    adj.status = AdjustmentStatus.APPLIED
    recalculate_invoice_balance(db, company_id=company_id, invoice=invoice)

    now = datetime.now(UTC)
    open_excs = (
        db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.linked_entity_type == "adjustment",
                ExceptionRecord.linked_entity_id == str(adj.id),
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        )
        .scalars()
        .all()
    )
    for exc in open_excs:
        exc.status = ExceptionStatus.RESOLVED
        exc.resolution_reason = "adjustment_linked"
        exc.resolution_notes = f"Linked {adj.source_reference} to {invoice.invoice_number}"
        exc.resolved_by_user_id = actor_user_id
        exc.resolved_at = now

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="adjustment.linked",
        entity_type="adjustment",
        entity_id=adj.id,
        after={
            "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "invoice_outstanding_after": str(invoice.outstanding_amount),
        },
    )
    db.commit()
    db.refresh(adj)
    return adj
