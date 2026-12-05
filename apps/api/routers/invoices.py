"""Invoices, aging buckets, and dispute control API endpoints."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from apps.api.deps import require_csrf, require_permission
from services.receivables.invoices import (
    ZERO,
    company_today,
    compute_due_aging,
    set_invoice_dispute,
)
from shared.db.models.core import User
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationStatus,
    InvoiceStatus,
)
from shared.db.models.receivables import Invoice, Party
from shared.db.session import get_db
from shared.schemas.receivables import InvoiceDisputeRequest, InvoiceSummaryOut
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/invoices", tags=["invoices"])


def _to_invoice_out(inv: Invoice, *, as_of_date: date) -> InvoiceSummaryOut:
    alloc_sum = sum(
        (a.allocated_amount for a in inv.allocations if a.status == AllocationStatus.ACTIVE),
        start=ZERO,
    )
    adj_net = Decimal("0.00")
    for adj in inv.adjustments:
        if adj.status == AdjustmentStatus.APPLIED:
            adj_net += (
                adj.amount
                if adj.adjustment_type == AdjustmentType.DEBIT_NOTE
                else -adj.amount
            )
    days_overdue, bucket = compute_due_aging(
        due_date=inv.due_date, due_date_missing=inv.due_date_missing, as_of_date=as_of_date
    )
    return InvoiceSummaryOut(
        id=inv.id,
        company_id=inv.company_id,
        party_id=inv.party_id,
        party_code=inv.party.busy_party_code,
        party_name=inv.party.display_name,
        busy_voucher_key=inv.busy_voucher_key,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        due_date=inv.due_date,
        due_date_missing=inv.due_date_missing,
        days_overdue=days_overdue,
        aging_bucket=bucket,
        invoice_amount=inv.invoice_amount,
        busy_pending_amount=(
            inv.busy_pending_amount
            if inv.busy_pending_amount is not None
            else inv.outstanding_amount
        ),
        allocated_amount=alloc_sum,
        linked_adjustment_net=adj_net,
        outstanding_amount=inv.outstanding_amount,
        currency=inv.currency,
        reference_number=inv.reference_number,
        is_disputed=inv.is_disputed,
        dispute_reason=inv.dispute_reason,
        status=inv.status,
    )


@router.get("", response_model=list[InvoiceSummaryOut])
def list_invoices(
    current_user: Annotated[User, Depends(require_permission(Permission.INVOICES_READ))],
    db: Annotated[Session, Depends(get_db)],
    party_id: int | None = None,
    status_filter: Annotated[InvoiceStatus | None, Query(alias="status")] = None,
    due_date_missing: bool | None = None,
    is_disputed: bool | None = None,
    aging_bucket: str | None = None,
    as_of_date: date | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 150,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[InvoiceSummaryOut]:
    stmt = (
        select(Invoice)
        .join(Party, Invoice.party_id == Party.id)
        .options(
            selectinload(Invoice.party),
            selectinload(Invoice.allocations),
            selectinload(Invoice.adjustments),
        )
        .where(Invoice.company_id == current_user.company_id)
    )
    if party_id is not None:
        stmt = stmt.where(Invoice.party_id == party_id)
    if status_filter is not None:
        stmt = stmt.where(Invoice.status == status_filter)
    if due_date_missing is not None:
        stmt = stmt.where(Invoice.due_date_missing.is_(due_date_missing))
    if is_disputed is not None:
        stmt = stmt.where(Invoice.is_disputed.is_(is_disputed))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Invoice.invoice_number.ilike(like),
                Invoice.busy_voucher_key.ilike(like),
                Party.display_name.ilike(like),
                Party.busy_party_code.ilike(like),
            )
        )
    stmt = stmt.order_by(Invoice.due_date.asc(), Invoice.id.desc())
    if aging_bucket is None:
        stmt = stmt.offset(offset).limit(limit)

    rows = list(db.execute(stmt).scalars().all())
    eff_date = as_of_date or company_today(db, current_user.company_id)
    mapped = [_to_invoice_out(inv, as_of_date=eff_date) for inv in rows]
    if aging_bucket:
        mapped = [row for row in mapped if row.aging_bucket == aging_bucket]
        return mapped[offset : offset + limit]
    return mapped


@router.get("/{invoice_id}", response_model=InvoiceSummaryOut)
def get_invoice_detail(
    invoice_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.INVOICES_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> InvoiceSummaryOut:
    inv = db.execute(
        select(Invoice)
        .options(
            selectinload(Invoice.party),
            selectinload(Invoice.allocations),
            selectinload(Invoice.adjustments),
        )
        .where(Invoice.company_id == current_user.company_id, Invoice.id == invoice_id)
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    return _to_invoice_out(inv, as_of_date=company_today(db, current_user.company_id))


@router.post(
    "/{invoice_id}/dispute",
    response_model=InvoiceSummaryOut,
    dependencies=[Depends(require_csrf)],
)
def update_invoice_dispute(
    invoice_id: int,
    payload: InvoiceDisputeRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.INVOICES_DISPUTE))],
    db: Annotated[Session, Depends(get_db)],
) -> InvoiceSummaryOut:
    try:
        set_invoice_dispute(
            db,
            company_id=current_user.company_id,
            invoice_id=invoice_id,
            is_disputed=payload.is_disputed,
            reason=payload.reason,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return get_invoice_detail(invoice_id=invoice_id, current_user=current_user, db=db)
