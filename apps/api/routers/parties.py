"""Party registry, separated contacts, do-not-contact, and duplicate merge review API."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from apps.api.deps import require_csrf, require_permission
from services.receivables.invoices import ZERO, company_today, compute_due_aging
from services.receivables.parties import (
    review_party_merge,
    scan_similar_parties,
    set_do_not_contact,
    update_contact_suppression,
    upsert_party_contact,
)
from shared.db.models.core import User
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationStatus,
    InvoiceStatus,
    MergeReviewStatus,
    PartyStatus,
)
from shared.db.models.notifications import Notification
from shared.db.models.receivables import (
    Adjustment,
    DoNotContact,
    Invoice,
    Party,
    PartyContact,
    PartyMergeReview,
    Payment,
    PaymentAllocation,
)
from shared.db.session import get_db
from shared.schemas.day6 import ContactSuppressionRequest
from shared.schemas.day7 import PagedPartiesResponse, PartySortField, SortDirection
from shared.schemas.day8 import (
    GlobalContactOptOutItemOut,
    GlobalDncItemOut,
    GlobalDncOverviewResponse,
)
from shared.schemas.receivables import (
    AdjustmentOut,
    DoNotContactOut,
    DoNotContactRequest,
    InvoiceSummaryOut,
    PartyContactCreateRequest,
    PartyContactOut,
    PartyDetailOut,
    PartyLedgerTotalsOut,
    PartyMergeDecisionRequest,
    PartyMergeReviewOut,
    PartyNotificationHistoryOut,
    PartySummaryOut,
    PartyUpdateRequest,
    PaymentAllocationOut,
    PaymentOut,
)
from shared.security.audit import AuditService
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/parties", tags=["parties"])


def _build_party_summary(
    db: Session,
    party: Party,
    contacts: list[PartyContact],
    invoices: list[Invoice],
    payments: list[Payment],
    active_dnc: bool,
) -> PartySummaryOut:
    primary = next((c for c in contacts if c.is_primary), contacts[0] if contacts else None)
    open_invoices = [
        inv
        for inv in invoices
        if inv.status not in {InvoiceStatus.PAID, InvoiceStatus.CANCELLED}
        and inv.outstanding_amount > ZERO
    ]
    total_outstanding = sum((inv.outstanding_amount for inv in invoices), start=ZERO)
    unapplied_credit = sum((pay.unallocated_amount for pay in payments), start=ZERO)
    return PartySummaryOut(
        id=party.id,
        company_id=party.company_id,
        busy_party_code=party.busy_party_code,
        display_name=party.display_name,
        normalized_name=party.normalized_name,
        segment=party.segment,
        credit_limit=party.credit_limit,
        currency=party.currency,
        is_sensitive=party.is_sensitive,
        account_notes=party.account_notes,
        merged_into_party_id=party.merged_into_party_id,
        status=party.status,
        primary_phone=primary.phone_e164 if primary else None,
        primary_email=primary.email if primary else None,
        preferred_channel=primary.preferred_channel if primary else None,
        preferred_language=primary.preferred_language if primary else None,
        opted_out=any(c.opted_out for c in contacts),
        dnc_active=active_dnc,
        open_invoice_count=len(open_invoices),
        total_outstanding=total_outstanding,
        unapplied_credit=unapplied_credit,
        created_at=party.created_at,
    )


@router.get("", response_model=list[PartySummaryOut])
def list_parties(
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_READ))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    status_filter: Annotated[PartyStatus | None, Query(alias="status")] = None,
    include_merged: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> list[PartySummaryOut]:
    stmt = select(Party).where(Party.company_id == current_user.company_id)
    if not include_merged:
        stmt = stmt.where(Party.merged_into_party_id.is_(None))
    if status_filter is not None:
        stmt = stmt.where(Party.status == status_filter)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Party.display_name.ilike(like),
                Party.busy_party_code.ilike(like),
                Party.normalized_name.ilike(like),
            )
        )
    stmt = stmt.order_by(Party.busy_party_code.asc()).offset(offset).limit(limit)
    parties = list(db.execute(stmt).scalars().all())
    if not parties:
        return []

    party_ids = [p.id for p in parties]
    contacts_map: dict[int, list[PartyContact]] = {pid: [] for pid in party_ids}
    for c in (
        db.execute(
            select(PartyContact).where(
                PartyContact.company_id == current_user.company_id,
                PartyContact.party_id.in_(party_ids),
            )
        )
        .scalars()
        .all()
    ):
        contacts_map[c.party_id].append(c)

    inv_map: dict[int, list[Invoice]] = {pid: [] for pid in party_ids}
    for inv in (
        db.execute(
            select(Invoice).where(
                Invoice.company_id == current_user.company_id,
                Invoice.party_id.in_(party_ids),
            )
        )
        .scalars()
        .all()
    ):
        inv_map[inv.party_id].append(inv)

    pay_map: dict[int, list[Payment]] = {pid: [] for pid in party_ids}
    for pay in (
        db.execute(
            select(Payment).where(
                Payment.company_id == current_user.company_id,
                Payment.party_id.in_(party_ids),
            )
        )
        .scalars()
        .all()
    ):
        if pay.party_id is not None:
            pay_map[pay.party_id].append(pay)

    dnc_parties = set(
        db.execute(
            select(DoNotContact.party_id).where(
                DoNotContact.company_id == current_user.company_id,
                DoNotContact.party_id.in_(party_ids),
                DoNotContact.active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    return [
        _build_party_summary(
            db,
            p,
            contacts_map[p.id],
            inv_map[p.id],
            pay_map[p.id],
            p.id in dnc_parties,
        )
        for p in parties
    ]


@router.get("/paged", response_model=PagedPartiesResponse)
def list_parties_paged(
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_READ))],
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    status_filter: Annotated[PartyStatus | None, Query(alias="status")] = None,
    include_merged: bool = False,
    sort_by: PartySortField = "outstanding",
    sort_dir: SortDirection = "desc",
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PagedPartiesResponse:
    cid = current_user.company_id
    inv_sub = (
        select(
            Invoice.party_id.label("p_id"),
            func.coalesce(func.sum(Invoice.outstanding_amount), ZERO).label("total_out"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED])
                            & (Invoice.outstanding_amount > ZERO),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("open_cnt"),
        )
        .where(Invoice.company_id == cid)
        .group_by(Invoice.party_id)
        .subquery()
    )

    conds: list[Any] = [Party.company_id == cid]
    if not include_merged:
        conds.append(Party.merged_into_party_id.is_(None))
    if status_filter is not None:
        conds.append(Party.status == status_filter)
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(
            or_(
                Party.display_name.ilike(like),
                Party.busy_party_code.ilike(like),
                Party.normalized_name.ilike(like),
            )
        )

    total = db.execute(select(func.count(Party.id)).where(*conds)).scalar_one() or 0
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    offset = (page - 1) * page_size

    out_expr = func.coalesce(inv_sub.c.total_out, ZERO)
    open_expr = func.coalesce(inv_sub.c.open_cnt, 0)
    sort_col_map: dict[PartySortField, Any] = {
        "outstanding": out_expr,
        "name": Party.display_name,
        "code": Party.busy_party_code,
        "open_invoices": open_expr,
    }
    sort_col = sort_col_map[sort_by]
    order_primary = sort_col.asc() if sort_dir == "asc" else sort_col.desc()

    rows = db.execute(
        select(Party, out_expr.label("total_out"), open_expr.label("open_cnt"))
        .outerjoin(inv_sub, inv_sub.c.p_id == Party.id)
        .where(*conds)
        .order_by(order_primary, Party.id.asc())
        .offset(offset)
        .limit(page_size)
    ).all()

    if not rows:
        return PagedPartiesResponse(
            items=[], total=total, page=page, page_size=page_size, total_pages=total_pages
        )

    party_ids = [r[0].id for r in rows]
    contacts_map: dict[int, list[PartyContact]] = {pid: [] for pid in party_ids}
    for c in (
        db.execute(
            select(PartyContact).where(
                PartyContact.company_id == cid, PartyContact.party_id.in_(party_ids)
            )
        )
        .scalars()
        .all()
    ):
        contacts_map[c.party_id].append(c)

    unapplied_map: dict[int, Decimal] = {pid: ZERO for pid in party_ids}
    for pid, u_amt in db.execute(
        select(
            Payment.party_id,
            func.coalesce(func.sum(Payment.unallocated_amount), ZERO),
        )
        .where(Payment.company_id == cid, Payment.party_id.in_(party_ids))
        .group_by(Payment.party_id)
    ).all():
        if pid is not None:
            unapplied_map[pid] = Decimal(str(u_amt or 0)).quantize(Decimal("0.01"))

    dnc_parties = set(
        db.execute(
            select(DoNotContact.party_id).where(
                DoNotContact.company_id == cid,
                DoNotContact.party_id.in_(party_ids),
                DoNotContact.active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    items: list[PartySummaryOut] = []
    for party, out_amt, open_cnt in rows:
        p_contacts = contacts_map[party.id]
        fallback_contact = p_contacts[0] if p_contacts else None
        primary = next((c for c in p_contacts if c.is_primary), fallback_contact)
        items.append(
            PartySummaryOut(
                id=party.id,
                company_id=party.company_id,
                busy_party_code=party.busy_party_code,
                display_name=party.display_name,
                normalized_name=party.normalized_name,
                segment=party.segment,
                credit_limit=party.credit_limit,
                currency=party.currency,
                is_sensitive=party.is_sensitive,
                account_notes=party.account_notes,
                merged_into_party_id=party.merged_into_party_id,
                status=party.status,
                primary_phone=primary.phone_e164 if primary else None,
                primary_email=primary.email if primary else None,
                preferred_channel=primary.preferred_channel if primary else None,
                preferred_language=primary.preferred_language if primary else None,
                opted_out=any(c.opted_out for c in p_contacts),
                dnc_active=party.id in dnc_parties,
                open_invoice_count=int(open_cnt or 0),
                total_outstanding=Decimal(str(out_amt or 0)).quantize(Decimal("0.01")),
                unapplied_credit=unapplied_map[party.id],
                created_at=party.created_at,
            )
        )

    return PagedPartiesResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/merge-reviews", response_model=list[PartyMergeReviewOut])
def list_merge_reviews(
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_READ))],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[MergeReviewStatus | None, Query(alias="status")] = None,
) -> list[PartyMergeReviewOut]:
    stmt = select(PartyMergeReview).where(PartyMergeReview.company_id == current_user.company_id)
    if status_filter is not None:
        stmt = stmt.where(PartyMergeReview.status == status_filter)
    stmt = stmt.order_by(PartyMergeReview.id.desc())
    reviews = list(db.execute(stmt).scalars().all())
    if not reviews:
        return []

    party_ids = {r.primary_party_id for r in reviews} | {r.candidate_party_id for r in reviews}
    parties = {
        p.id: p
        for p in db.execute(
            select(Party).where(
                Party.company_id == current_user.company_id, Party.id.in_(party_ids)
            )
        )
        .scalars()
        .all()
    }
    return [
        PartyMergeReviewOut(
            id=r.id,
            company_id=r.company_id,
            primary_party_id=r.primary_party_id,
            primary_party_code=parties[r.primary_party_id].busy_party_code,
            primary_party_name=parties[r.primary_party_id].display_name,
            candidate_party_id=r.candidate_party_id,
            candidate_party_code=parties[r.candidate_party_id].busy_party_code,
            candidate_party_name=parties[r.candidate_party_id].display_name,
            similarity_score=r.similarity_score,
            status=r.status,
            reviewed_by_user_id=r.reviewed_by_user_id,
            resolution_reason=r.resolution_reason,
            reviewed_at=r.reviewed_at,
            created_at=r.created_at,
        )
        for r in reviews
        if r.primary_party_id in parties and r.candidate_party_id in parties
    ]


@router.post(
    "/merge-reviews/scan",
    response_model=list[PartyMergeReviewOut],
    dependencies=[Depends(require_csrf)],
)
def trigger_similar_party_scan(
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_WRITE_NOTES))],
    db: Annotated[Session, Depends(get_db)],
) -> list[PartyMergeReviewOut]:
    scan_similar_parties(db, company_id=current_user.company_id)
    db.commit()
    return list_merge_reviews(current_user=current_user, db=db, status_filter=None)


@router.post(
    "/merge-reviews/{review_id}/decide",
    response_model=PartyMergeReviewOut,
    dependencies=[Depends(require_csrf)],
)
def decide_party_merge(
    review_id: int,
    payload: PartyMergeDecisionRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.CONTACTS_WRITE))],
    db: Annotated[Session, Depends(get_db)],
) -> PartyMergeReviewOut:
    try:
        review = review_party_merge(
            db,
            company_id=current_user.company_id,
            review_id=review_id,
            action=payload.action,
            resolution_reason=payload.resolution_reason,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    primary = db.execute(select(Party).where(Party.id == review.primary_party_id)).scalar_one()
    candidate = db.execute(select(Party).where(Party.id == review.candidate_party_id)).scalar_one()
    return PartyMergeReviewOut(
        id=review.id,
        company_id=review.company_id,
        primary_party_id=review.primary_party_id,
        primary_party_code=primary.busy_party_code,
        primary_party_name=primary.display_name,
        candidate_party_id=review.candidate_party_id,
        candidate_party_code=candidate.busy_party_code,
        candidate_party_name=candidate.display_name,
        similarity_score=review.similarity_score,
        status=review.status,
        reviewed_by_user_id=review.reviewed_by_user_id,
        resolution_reason=review.resolution_reason,
        reviewed_at=review.reviewed_at,
        created_at=review.created_at,
    )


@router.get("/dnc", response_model=GlobalDncOverviewResponse)
def list_global_dnc_and_optouts(
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_READ))],
    db: Annotated[Session, Depends(get_db)],
    active_only: bool = True,
) -> GlobalDncOverviewResponse:
    """List company-wide Do-Not-Contact holds and opted-out contacts for DNC management UI."""
    dnc_stmt = (
        select(DoNotContact, Party.busy_party_code, Party.display_name)
        .join(Party, Party.id == DoNotContact.party_id)
        .where(DoNotContact.company_id == current_user.company_id)
    )
    if active_only:
        dnc_stmt = dnc_stmt.where(DoNotContact.active.is_(True))
    dnc_rows = db.execute(dnc_stmt.order_by(DoNotContact.id.desc()).limit(250)).all()

    opt_rows = db.execute(
        select(PartyContact, Party.busy_party_code, Party.display_name)
        .join(Party, Party.id == PartyContact.party_id)
        .where(
            PartyContact.company_id == current_user.company_id,
            PartyContact.opted_out.is_(True),
        )
        .order_by(PartyContact.id.desc())
        .limit(250)
    ).all()

    return GlobalDncOverviewResponse(
        dnc_holds=[
            GlobalDncItemOut(
                id=d.id,
                party_id=d.party_id,
                busy_party_code=p_code,
                party_name=p_name,
                contact_id=d.contact_id,
                channel=d.channel.value if hasattr(d.channel, "value") else str(d.channel),
                reason=d.reason,
                review_date=d.review_date,
                active=d.active,
                created_at=d.created_at,
                re_enabled_at=d.re_enabled_at,
            )
            for d, p_code, p_name in dnc_rows
        ],
        opted_out_contacts=[
            GlobalContactOptOutItemOut(
                contact_id=c.id,
                party_id=c.party_id,
                busy_party_code=p_code,
                party_name=p_name,
                contact_name=c.contact_name,
                phone_e164=c.phone_e164,
                email=c.email,
                consent_status=c.consent_status.value,
                opted_out=c.opted_out,
            )
            for c, p_code, p_name in opt_rows
        ],
    )


@router.get("/{party_id}", response_model=PartyDetailOut)
def get_party_detail(
    party_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> PartyDetailOut:
    party = db.execute(
        select(Party).where(Party.company_id == current_user.company_id, Party.id == party_id)
    ).scalar_one_or_none()
    if party is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Party not found")

    contacts = list(
        db.execute(
            select(PartyContact)
            .where(
                PartyContact.company_id == current_user.company_id,
                PartyContact.party_id == party.id,
            )
            .order_by(PartyContact.is_primary.desc(), PartyContact.id.asc())
        )
        .scalars()
        .all()
    )
    dncs = list(
        db.execute(
            select(DoNotContact)
            .where(
                DoNotContact.company_id == current_user.company_id,
                DoNotContact.party_id == party.id,
            )
            .order_by(DoNotContact.id.desc())
        )
        .scalars()
        .all()
    )
    invoices = list(
        db.execute(
            select(Invoice)
            .options(selectinload(Invoice.allocations), selectinload(Invoice.adjustments))
            .where(Invoice.company_id == current_user.company_id, Invoice.party_id == party.id)
            .order_by(Invoice.invoice_date.desc(), Invoice.id.desc())
        )
        .scalars()
        .all()
    )
    payments = list(
        db.execute(
            select(Payment)
            .options(selectinload(Payment.allocations).selectinload(PaymentAllocation.invoice))
            .where(Payment.company_id == current_user.company_id, Payment.party_id == party.id)
            .order_by(Payment.payment_date.desc(), Payment.id.desc())
        )
        .scalars()
        .all()
    )
    adjustments = list(
        db.execute(
            select(Adjustment)
            .options(selectinload(Adjustment.invoice))
            .where(
                Adjustment.company_id == current_user.company_id,
                Adjustment.party_id == party.id,
            )
            .order_by(Adjustment.adjustment_date.desc(), Adjustment.id.desc())
        )
        .scalars()
        .all()
    )

    as_of = company_today(db, current_user.company_id)
    summary = _build_party_summary(
        db,
        party,
        contacts,
        invoices,
        payments,
        any(d.active for d in dncs),
    )

    inv_out: list[InvoiceSummaryOut] = []
    for inv in invoices:
        alloc_sum = sum(
            (a.allocated_amount for a in inv.allocations if a.status == AllocationStatus.ACTIVE),
            start=ZERO,
        )
        adj_net = Decimal("0.00")
        for adj in inv.adjustments:
            if adj.status == AdjustmentStatus.APPLIED:
                adj_net += (
                    adj.amount if adj.adjustment_type == AdjustmentType.DEBIT_NOTE else -adj.amount
                )
        days_overdue, bucket = compute_due_aging(
            due_date=inv.due_date, due_date_missing=inv.due_date_missing, as_of_date=as_of
        )
        inv_out.append(
            InvoiceSummaryOut(
                id=inv.id,
                company_id=inv.company_id,
                party_id=inv.party_id,
                party_code=party.busy_party_code,
                party_name=party.display_name,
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
        )

    pay_out = [
        PaymentOut(
            id=pay.id,
            company_id=pay.company_id,
            party_id=pay.party_id,
            party_code=party.busy_party_code,
            party_name=party.display_name,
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
        for pay in payments
    ]

    adj_out = [
        AdjustmentOut(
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
        for adj in adjustments
    ]

    notif_rows = list(
        db.execute(
            select(Notification)
            .where(
                Notification.company_id == current_user.company_id,
                Notification.party_id == party.id,
            )
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(30)
        )
        .scalars()
        .all()
    )

    gross_billed = sum((inv.invoice_amount for inv in invoices), start=ZERO)
    total_allocated = sum((inv.allocated_amount for inv in inv_out), start=ZERO)
    linked_credits = sum(
        (
            adj.amount
            for adj in adjustments
            if adj.status == AdjustmentStatus.APPLIED
            and adj.adjustment_type == AdjustmentType.CREDIT_NOTE
        ),
        start=ZERO,
    )
    linked_debits = sum(
        (
            adj.amount
            for adj in adjustments
            if adj.status == AdjustmentStatus.APPLIED
            and adj.adjustment_type == AdjustmentType.DEBIT_NOTE
        ),
        start=ZERO,
    )

    return PartyDetailOut(
        party=summary,
        contacts=[PartyContactOut.model_validate(c) for c in contacts],
        do_not_contacts=[DoNotContactOut.model_validate(d) for d in dncs],
        invoices=inv_out,
        payments=pay_out,
        adjustments=adj_out,
        notifications=[PartyNotificationHistoryOut.model_validate(n) for n in notif_rows],
        ledger_totals=PartyLedgerTotalsOut(
            gross_billed=gross_billed,
            total_allocated=total_allocated,
            linked_credits=linked_credits,
            linked_debits=linked_debits,
            total_outstanding=summary.total_outstanding,
            unapplied_credit=summary.unapplied_credit,
        ),
    )


@router.patch(
    "/{party_id}",
    response_model=PartySummaryOut,
    dependencies=[Depends(require_csrf)],
)
def update_party_notes(
    party_id: int,
    payload: PartyUpdateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.PARTIES_WRITE_NOTES))],
    db: Annotated[Session, Depends(get_db)],
) -> PartySummaryOut:
    party = db.execute(
        select(Party).where(Party.company_id == current_user.company_id, Party.id == party_id)
    ).scalar_one_or_none()
    if party is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Party not found")

    before = {
        "account_notes": party.account_notes,
        "segment": party.segment,
        "is_sensitive": party.is_sensitive,
        "status": party.status.value,
    }
    if payload.account_notes is not None:
        party.account_notes = payload.account_notes
    if payload.segment is not None:
        party.segment = payload.segment
    if payload.is_sensitive is not None:
        party.is_sensitive = payload.is_sensitive
    if payload.status is not None:
        party.status = payload.status

    AuditService.record_event(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="party.updated",
        entity_type="party",
        entity_id=party.id,
        before=before,
        after={
            "account_notes": party.account_notes,
            "segment": party.segment,
            "is_sensitive": party.is_sensitive,
            "status": party.status.value,
        },
    )
    db.commit()
    return get_party_detail(party_id=party_id, current_user=current_user, db=db).party


@router.post(
    "/{party_id}/contacts",
    response_model=PartyContactOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def add_party_contact(
    party_id: int,
    payload: PartyContactCreateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.CONTACTS_WRITE))],
    db: Annotated[Session, Depends(get_db)],
) -> PartyContactOut:
    try:
        contact = upsert_party_contact(
            db,
            company_id=current_user.company_id,
            party_id=party_id,
            contact_name=payload.contact_name,
            phone=payload.phone,
            email=payload.email,
            preferred_channel=payload.preferred_channel,
            preferred_language=payload.preferred_language,
            consent_status=payload.consent_status,
            opted_out=payload.opted_out,
            is_primary=payload.is_primary,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return PartyContactOut.model_validate(contact)


@router.post(
    "/{party_id}/dnc",
    response_model=DoNotContactOut,
    dependencies=[Depends(require_csrf)],
)
def toggle_party_dnc(
    party_id: int,
    payload: DoNotContactRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.CONTACTS_WRITE))],
    db: Annotated[Session, Depends(get_db)],
) -> DoNotContactOut:
    try:
        dnc = set_do_not_contact(
            db,
            company_id=current_user.company_id,
            party_id=party_id,
            active=payload.active,
            channel=payload.channel,
            reason=payload.reason,
            review_date=payload.review_date,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return DoNotContactOut.model_validate(dnc)


@router.patch(
    "/{party_id}/contacts/{contact_id}/suppression",
    response_model=PartyContactOut,
    dependencies=[Depends(require_csrf)],
)
def set_contact_suppression(
    party_id: int,
    contact_id: int,
    payload: ContactSuppressionRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.CONTACTS_WRITE))],
    db: Annotated[Session, Depends(get_db)],
) -> PartyContactOut:
    try:
        contact = update_contact_suppression(
            db,
            company_id=current_user.company_id,
            party_id=party_id,
            contact_id=contact_id,
            opted_out=payload.opted_out,
            consent_status=payload.consent_status,
            reason=payload.reason,
            review_date=payload.review_date,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return PartyContactOut.model_validate(contact)
