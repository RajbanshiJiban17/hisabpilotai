"""Invoices, aging buckets, server-side pagination/export, and dispute control endpoints."""

from __future__ import annotations

import csv
import io
import math
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, or_, select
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
from shared.schemas.day7 import (
    InvoiceSortField,
    PagedInvoicesResponse,
    PagedInvoicesSummaryOut,
    SortDirection,
)
from shared.schemas.receivables import InvoiceDisputeRequest, InvoiceSummaryOut
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/invoices", tags=["invoices"])


def _safe_csv_cell(val: object) -> str:
    """Neutralize CSV formula injection prefixes cleanly before quoting."""
    text = "" if val is None else str(val)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def _build_invoice_conditions(
    *,
    company_id: int,
    eff_date: date,
    party_id: int | None,
    status_filter: InvoiceStatus | None,
    due_date_missing: bool | None,
    is_disputed: bool | None,
    aging_bucket: str | None,
    q: str | None,
) -> list[Any]:
    conds: list[Any] = [Invoice.company_id == company_id]
    if party_id is not None:
        conds.append(Invoice.party_id == party_id)
    if status_filter is not None:
        conds.append(Invoice.status == status_filter)
    if due_date_missing is not None:
        conds.append(Invoice.due_date_missing.is_(due_date_missing))
    if is_disputed is not None:
        conds.append(Invoice.is_disputed.is_(is_disputed))
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(
            or_(
                Invoice.invoice_number.ilike(like),
                Invoice.busy_voucher_key.ilike(like),
                Party.display_name.ilike(like),
                Party.busy_party_code.ilike(like),
            )
        )
    if aging_bucket:
        has_due = Invoice.due_date_missing.is_(False) & Invoice.due_date.is_not(None)
        d_7 = eff_date - timedelta(days=7)
        d_15 = eff_date - timedelta(days=15)
        d_30 = eff_date - timedelta(days=30)
        d_60 = eff_date - timedelta(days=60)
        if aging_bucket == "due_date_missing":
            conds.append(Invoice.due_date_missing.is_(True) | Invoice.due_date.is_(None))
        elif aging_bucket == "upcoming":
            conds.append(has_due & (Invoice.due_date > eff_date))
        elif aging_bucket == "due_today":
            conds.append(has_due & (Invoice.due_date == eff_date))
        elif aging_bucket == "1-7":
            conds.append(has_due & (Invoice.due_date < eff_date) & (Invoice.due_date >= d_7))
        elif aging_bucket == "8-15":
            conds.append(has_due & (Invoice.due_date < d_7) & (Invoice.due_date >= d_15))
        elif aging_bucket == "16-30":
            conds.append(has_due & (Invoice.due_date < d_15) & (Invoice.due_date >= d_30))
        elif aging_bucket == "31-60":
            conds.append(has_due & (Invoice.due_date < d_30) & (Invoice.due_date >= d_60))
        elif aging_bucket == "60+":
            conds.append(has_due & (Invoice.due_date < d_60))
    return conds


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


def _sort_clause(sort_by: InvoiceSortField, sort_dir: SortDirection) -> list[Any]:
    col_map: dict[InvoiceSortField, Any] = {
        "due_date": Invoice.due_date,
        "invoice_date": Invoice.invoice_date,
        "invoice_amount": Invoice.invoice_amount,
        "outstanding_amount": Invoice.outstanding_amount,
        "invoice_number": Invoice.invoice_number,
        "status": Invoice.status,
    }
    col = col_map[sort_by]
    primary = col.asc() if sort_dir == "asc" else col.desc()
    return [primary, Invoice.id.desc()]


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
    eff_date = as_of_date or company_today(db, current_user.company_id)
    conds = _build_invoice_conditions(
        company_id=current_user.company_id,
        eff_date=eff_date,
        party_id=party_id,
        status_filter=status_filter,
        due_date_missing=due_date_missing,
        is_disputed=is_disputed,
        aging_bucket=aging_bucket,
        q=q,
    )
    stmt = (
        select(Invoice)
        .join(Party, Invoice.party_id == Party.id)
        .options(
            selectinload(Invoice.party),
            selectinload(Invoice.allocations),
            selectinload(Invoice.adjustments),
        )
        .where(*conds)
        .order_by(Invoice.due_date.asc(), Invoice.id.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = list(db.execute(stmt).scalars().all())
    return [_to_invoice_out(inv, as_of_date=eff_date) for inv in rows]


@router.get("/paged", response_model=PagedInvoicesResponse)
def list_invoices_paged(
    current_user: Annotated[User, Depends(require_permission(Permission.INVOICES_READ))],
    db: Annotated[Session, Depends(get_db)],
    party_id: int | None = None,
    status_filter: Annotated[InvoiceStatus | None, Query(alias="status")] = None,
    due_date_missing: bool | None = None,
    is_disputed: bool | None = None,
    aging_bucket: str | None = None,
    as_of_date: date | None = None,
    q: str | None = None,
    sort_by: InvoiceSortField = "due_date",
    sort_dir: SortDirection = "asc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PagedInvoicesResponse:
    eff_date = as_of_date or company_today(db, current_user.company_id)
    conds = _build_invoice_conditions(
        company_id=current_user.company_id,
        eff_date=eff_date,
        party_id=party_id,
        status_filter=status_filter,
        due_date_missing=due_date_missing,
        is_disputed=is_disputed,
        aging_bucket=aging_bucket,
        q=q,
    )

    agg = db.execute(
        select(
            func.count(Invoice.id).label("total"),
            func.coalesce(func.sum(Invoice.outstanding_amount), ZERO).label("total_out"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Invoice.status.in_([InvoiceStatus.OPEN, InvoiceStatus.PARTIAL]),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("open_cnt"),
            func.coalesce(
                func.sum(case((Invoice.is_disputed.is_(True), 1), else_=0)),
                0,
            ).label("disputed_cnt"),
        )
        .select_from(Invoice)
        .join(Party, Invoice.party_id == Party.id)
        .where(*conds)
    ).one()

    total = int(agg.total or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = list(
        db.execute(
            select(Invoice)
            .join(Party, Invoice.party_id == Party.id)
            .options(
                selectinload(Invoice.party),
                selectinload(Invoice.allocations),
                selectinload(Invoice.adjustments),
            )
            .where(*conds)
            .order_by(*_sort_clause(sort_by, sort_dir))
            .offset(offset)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return PagedInvoicesResponse(
        items=[_to_invoice_out(inv, as_of_date=eff_date) for inv in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        summary=PagedInvoicesSummaryOut(
            total_outstanding_npr=Decimal(str(agg.total_out or 0)).quantize(Decimal("0.01")),
            open_count=int(agg.open_cnt or 0),
            disputed_count=int(agg.disputed_cnt or 0),
        ),
    )


@router.get("/export")
def export_invoices_csv(
    current_user: Annotated[User, Depends(require_permission(Permission.INVOICES_READ))],
    db: Annotated[Session, Depends(get_db)],
    party_id: int | None = None,
    status_filter: Annotated[InvoiceStatus | None, Query(alias="status")] = None,
    due_date_missing: bool | None = None,
    is_disputed: bool | None = None,
    aging_bucket: str | None = None,
    as_of_date: date | None = None,
    q: str | None = None,
) -> StreamingResponse:
    eff_date = as_of_date or company_today(db, current_user.company_id)
    conds = _build_invoice_conditions(
        company_id=current_user.company_id,
        eff_date=eff_date,
        party_id=party_id,
        status_filter=status_filter,
        due_date_missing=due_date_missing,
        is_disputed=is_disputed,
        aging_bucket=aging_bucket,
        q=q,
    )
    rows = db.execute(
        select(
            Invoice.invoice_number,
            Invoice.busy_voucher_key,
            Party.busy_party_code,
            Party.display_name,
            Invoice.invoice_date,
            Invoice.due_date,
            Invoice.due_date_missing,
            Invoice.invoice_amount,
            Invoice.outstanding_amount,
            Invoice.currency,
            Invoice.status,
            Invoice.is_disputed,
        )
        .join(Party, Invoice.party_id == Party.id)
        .where(*conds)
        .order_by(Invoice.due_date.asc(), Invoice.id.desc())
        .limit(20000)
    ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Invoice Number",
            "Voucher Key",
            "Party Code",
            "Party Name",
            "Invoice Date",
            "Due Date",
            "Days Overdue",
            "Aging Bucket",
            "Invoice Amount",
            "Outstanding Amount",
            "Currency",
            "Status",
            "Disputed",
        ]
    )
    for r in rows:
        days_od, bucket = compute_due_aging(
            due_date=r.due_date, due_date_missing=r.due_date_missing, as_of_date=eff_date
        )
        writer.writerow(
            [
                _safe_csv_cell(r.invoice_number),
                _safe_csv_cell(r.busy_voucher_key),
                _safe_csv_cell(r.busy_party_code),
                _safe_csv_cell(r.display_name),
                _safe_csv_cell(r.invoice_date.isoformat()),
                _safe_csv_cell(r.due_date.isoformat() if r.due_date else ""),
                str(days_od),
                _safe_csv_cell(bucket),
                f"{r.invoice_amount:.2f}",
                f"{r.outstanding_amount:.2f}",
                _safe_csv_cell(r.currency),
                _safe_csv_cell(r.status.value),
                "yes" if r.is_disputed else "no",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="invoices_export.csv"'},
    )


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
