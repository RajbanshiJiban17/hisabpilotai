"""Payments, reconciliation run, manual allocation, and adjustment linking API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from apps.api.deps import require_csrf, require_permission
from services.receivables.reconciliation import (
    allocate_payment_manually,
    link_adjustment_to_invoice,
    reconcile_company_payments,
    reverse_payment_allocation,
)
from shared.db.models.core import User
from shared.db.models.enums import AdjustmentStatus, PaymentStatus
from shared.db.models.receivables import Adjustment, Party, Payment, PaymentAllocation
from shared.db.session import get_db
from shared.schemas.receivables import (
    AdjustmentOut,
    LinkAdjustmentRequest,
    ManualAllocationRequest,
    PaymentAllocationOut,
    PaymentOut,
    ReconcileRunOut,
    ReverseAllocationRequest,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])


def _to_payment_out(pay: Payment) -> PaymentOut:
    return PaymentOut(
        id=pay.id,
        company_id=pay.company_id,
        party_id=pay.party_id,
        party_code=pay.party.busy_party_code if pay.party else None,
        party_name=pay.party.display_name if pay.party else None,
        busy_receipt_key=pay.busy_receipt_key,
        payment_date=pay.payment_date,
        amount=pay.amount,
        unallocated_amount=pay.unallocated_amount,
        allocated_amount=pay.amount - pay.unallocated_amount,
        currency=pay.currency,
        reference=pay.reference,
        is_advance=pay.is_advance,
        confidence_level=pay.confidence_level,
        reconciliation_notes=pay.reconciliation_notes,
        status=pay.status,
        allocations=[
            PaymentAllocationOut(
                id=a.id,
                payment_id=a.payment_id,
                invoice_id=a.invoice_id,
                invoice_number=a.invoice.invoice_number,
                allocated_amount=a.allocated_amount,
                matching_method=a.matching_method,
                confidence_level=a.confidence_level,
                confidence_score=a.confidence_score,
                notes=a.notes,
                status=a.status,
                created_at=a.created_at,
            )
            for a in pay.allocations
        ],
    )


@router.get("", response_model=list[PaymentOut])
def list_payments(
    current_user: Annotated[User, Depends(require_permission(Permission.PAYMENTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[PaymentStatus | None, Query(alias="status")] = None,
    is_advance: bool | None = None,
    party_id: int | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 150,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> list[PaymentOut]:
    stmt = (
        select(Payment)
        .outerjoin(Party, Payment.party_id == Party.id)
        .options(
            selectinload(Payment.party),
            selectinload(Payment.allocations).selectinload(PaymentAllocation.invoice),
        )
        .where(Payment.company_id == current_user.company_id)
    )
    if status_filter is not None:
        stmt = stmt.where(Payment.status == status_filter)
    if is_advance is not None:
        stmt = stmt.where(Payment.is_advance.is_(is_advance))
    if party_id is not None:
        stmt = stmt.where(Payment.party_id == party_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Payment.busy_receipt_key.ilike(like),
                Payment.reference.ilike(like),
                Party.display_name.ilike(like),
                Party.busy_party_code.ilike(like),
            )
        )
    stmt = stmt.order_by(Payment.payment_date.desc(), Payment.id.desc()).offset(offset).limit(limit)
    rows = list(db.execute(stmt).scalars().all())
    return [_to_payment_out(pay) for pay in rows]


@router.get("/adjustments", response_model=list[AdjustmentOut])
def list_adjustments(
    current_user: Annotated[User, Depends(require_permission(Permission.PAYMENTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[AdjustmentStatus | None, Query(alias="status")] = None,
    party_id: int | None = None,
) -> list[AdjustmentOut]:
    stmt = (
        select(Adjustment)
        .join(Party, Adjustment.party_id == Party.id)
        .options(selectinload(Adjustment.invoice))
        .where(Adjustment.company_id == current_user.company_id)
    )
    if status_filter is not None:
        stmt = stmt.where(Adjustment.status == status_filter)
    if party_id is not None:
        stmt = stmt.where(Adjustment.party_id == party_id)
    stmt = stmt.order_by(Adjustment.adjustment_date.desc(), Adjustment.id.desc())
    rows = list(db.execute(stmt).scalars().all())

    party_ids = {adj.party_id for adj in rows}
    party_map = {
        p.id: p
        for p in (
            db.execute(
                select(Party).where(
                    Party.company_id == current_user.company_id, Party.id.in_(party_ids)
                )
            )
            .scalars()
            .all()
            if party_ids
            else []
        )
    }
    return [
        AdjustmentOut(
            id=adj.id,
            company_id=adj.company_id,
            party_id=adj.party_id,
            party_code=party_map[adj.party_id].busy_party_code if adj.party_id in party_map else "",
            party_name=party_map[adj.party_id].display_name if adj.party_id in party_map else "",
            invoice_id=adj.invoice_id,
            invoice_number=adj.invoice.invoice_number if adj.invoice else None,
            adjustment_type=adj.adjustment_type,
            amount=adj.amount,
            currency=adj.currency,
            adjustment_date=adj.adjustment_date,
            source_reference=adj.source_reference,
            status=adj.status,
        )
        for adj in rows
    ]


@router.post(
    "/reconcile",
    response_model=ReconcileRunOut,
    dependencies=[Depends(require_csrf)],
)
def trigger_reconciliation(
    current_user: Annotated[User, Depends(require_permission(Permission.PAYMENTS_RECONCILE))],
    db: Annotated[Session, Depends(get_db)],
) -> ReconcileRunOut:
    summary = reconcile_company_payments(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )
    db.commit()
    return ReconcileRunOut(
        processed_payments=summary.processed_payments,
        exact_allocations_created=summary.exact_allocations_created,
        matched_count=summary.matched_count,
        partial_count=summary.partial_count,
        ambiguous_count=summary.ambiguous_count,
        unmatched_count=summary.unmatched_count,
        advance_count=summary.advance_count,
        unlinked_adjustments_flagged=summary.unlinked_adjustments_flagged,
    )


@router.post(
    "/{payment_id}/allocate",
    response_model=PaymentOut,
    dependencies=[Depends(require_csrf)],
)
def manual_allocate_payment(
    payment_id: int,
    payload: ManualAllocationRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.PAYMENTS_RECONCILE))],
    db: Annotated[Session, Depends(get_db)],
) -> PaymentOut:
    try:
        allocate_payment_manually(
            db,
            company_id=current_user.company_id,
            payment_id=payment_id,
            invoice_id=payload.invoice_id,
            amount=payload.amount,
            notes=payload.notes,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    pay = db.execute(
        select(Payment)
        .options(
            selectinload(Payment.party),
            selectinload(Payment.allocations).selectinload(PaymentAllocation.invoice),
        )
        .where(Payment.company_id == current_user.company_id, Payment.id == payment_id)
    ).scalar_one()
    return _to_payment_out(pay)


@router.post(
    "/allocations/{allocation_id}/reverse",
    response_model=PaymentOut,
    dependencies=[Depends(require_csrf)],
)
def reverse_allocation_endpoint(
    allocation_id: int,
    payload: ReverseAllocationRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.PAYMENTS_RECONCILE))],
    db: Annotated[Session, Depends(get_db)],
) -> PaymentOut:
    try:
        alloc = reverse_payment_allocation(
            db,
            company_id=current_user.company_id,
            allocation_id=allocation_id,
            reason=payload.reason,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    pay = db.execute(
        select(Payment)
        .options(
            selectinload(Payment.party),
            selectinload(Payment.allocations).selectinload(PaymentAllocation.invoice),
        )
        .where(Payment.company_id == current_user.company_id, Payment.id == alloc.payment_id)
    ).scalar_one()
    return _to_payment_out(pay)


@router.post(
    "/adjustments/{adjustment_id}/link",
    response_model=AdjustmentOut,
    dependencies=[Depends(require_csrf)],
)
def link_adjustment_endpoint(
    adjustment_id: int,
    payload: LinkAdjustmentRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.PAYMENTS_RECONCILE))],
    db: Annotated[Session, Depends(get_db)],
) -> AdjustmentOut:
    try:
        adj = link_adjustment_to_invoice(
            db,
            company_id=current_user.company_id,
            adjustment_id=adjustment_id,
            invoice_id=payload.invoice_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    party = db.execute(select(Party).where(Party.id == adj.party_id)).scalar_one()
    return AdjustmentOut(
        id=adj.id,
        company_id=adj.company_id,
        party_id=adj.party_id,
        party_code=party.busy_party_code,
        party_name=party.display_name,
        invoice_id=adj.invoice_id,
        invoice_number=adj.invoice.invoice_number if adj.invoice else None,
        adjustment_type=adj.adjustment_type,
        amount=adj.amount,
        currency=adj.currency,
        adjustment_date=adj.adjustment_date,
        source_reference=adj.source_reference,
        status=adj.status,
    )
