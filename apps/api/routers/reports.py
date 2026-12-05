"""Reconciliation and receivables reporting API endpoints."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from apps.api.deps import require_permission
from services.reporting.reconciliation_report import build_reconciliation_report
from shared.db.models.core import User
from shared.db.session import get_db
from shared.schemas.receivables import (
    CompanyReconciliationTotalsOut,
    InvoiceReconciliationRowOut,
    PartyReconciliationRowOut,
    ReconciliationReportOut,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@router.get("/reconciliation", response_model=ReconciliationReportOut)
def get_reconciliation_report(
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    as_of_date: date | None = None,
) -> ReconciliationReportOut:
    report = build_reconciliation_report(
        db,
        company_id=current_user.company_id,
        as_of_date=as_of_date,
    )
    return ReconciliationReportOut(
        totals=CompanyReconciliationTotalsOut(
            as_of_date=report.totals.as_of_date,
            total_invoices_count=report.totals.total_invoices_count,
            gross_invoice_amount=report.totals.gross_invoice_amount,
            busy_exported_pending_amount=report.totals.busy_exported_pending_amount,
            total_allocations_applied=report.totals.total_allocations_applied,
            total_linked_credits=report.totals.total_linked_credits,
            total_linked_debits=report.totals.total_linked_debits,
            computed_net_outstanding=report.totals.computed_net_outstanding,
            variance_vs_busy_pending=report.totals.variance_vs_busy_pending,
            total_payments_received=report.totals.total_payments_received,
            total_payments_allocated=report.totals.total_payments_allocated,
            total_unapplied_receipts=report.totals.total_unapplied_receipts,
            total_advance_receipts=report.totals.total_advance_receipts,
            total_unlinked_adjustments=report.totals.total_unlinked_adjustments,
            reconciliation_balanced=report.totals.reconciliation_balanced,
        ),
        party_rows=[
            PartyReconciliationRowOut(
                party_id=r.party_id,
                busy_party_code=r.busy_party_code,
                display_name=r.display_name,
                invoice_count=r.invoice_count,
                gross_invoice_amount=r.gross_invoice_amount,
                busy_pending_amount=r.busy_pending_amount,
                allocated_amount=r.allocated_amount,
                linked_credit_amount=r.linked_credit_amount,
                linked_debit_amount=r.linked_debit_amount,
                computed_outstanding=r.computed_outstanding,
                unapplied_payment_amount=r.unapplied_payment_amount,
                advance_amount=r.advance_amount,
                variance_vs_busy=r.variance_vs_busy,
            )
            for r in report.party_rows
        ],
        invoice_rows=[
            InvoiceReconciliationRowOut(
                invoice_id=r.invoice_id,
                busy_voucher_key=r.busy_voucher_key,
                invoice_number=r.invoice_number,
                party_id=r.party_id,
                busy_party_code=r.busy_party_code,
                party_name=r.party_name,
                invoice_date=r.invoice_date,
                due_date=r.due_date,
                due_date_missing=r.due_date_missing,
                days_overdue=r.days_overdue,
                aging_bucket=r.aging_bucket,
                invoice_amount=r.invoice_amount,
                busy_pending_amount=r.busy_pending_amount,
                allocated_amount=r.allocated_amount,
                linked_adjustment_net=r.linked_adjustment_net,
                computed_outstanding=r.computed_outstanding,
                variance_vs_busy=r.variance_vs_busy,
                status=r.status,
                is_disputed=r.is_disputed,
            )
            for r in report.invoice_rows
        ],
    )
