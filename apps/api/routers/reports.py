"""Reconciliation and receivables reporting API endpoints."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.pipeline.daily_pipeline import run_end_to_end_daily_pipeline
from services.reporting.daily_summary import generate_and_deliver_daily_summary
from services.reporting.owner_dashboard import build_owner_dashboard
from services.reporting.reconciliation_report import build_reconciliation_report
from services.reporting.reports_hub import (
    build_report_data,
    render_report_csv,
    render_report_pdf,
    render_report_xlsx,
)
from shared.db.models.core import SystemJob, User
from shared.db.models.notifications import DailySummary
from shared.db.session import get_db
from shared.schemas.day6 import (
    DailyPipelineRunResponse,
    DailySummaryGenerateRequest,
    DailySummaryOut,
    SystemJobOut,
)
from shared.schemas.day7 import OwnerDashboardResponse
from shared.schemas.day8 import ReportDataOut, ReportExportFormat, ReportTypeLiteral
from shared.schemas.receivables import (
    CompanyReconciliationTotalsOut,
    InvoiceReconciliationRowOut,
    PartyReconciliationRowOut,
    ReconciliationReportOut,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@router.get("/owner-dashboard", response_model=OwnerDashboardResponse)
def get_owner_dashboard(
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    upcoming_days: Annotated[int, Query(ge=1, le=90)] = 7,
    as_of_date: date | None = None,
) -> OwnerDashboardResponse:
    return build_owner_dashboard(
        db,
        company_id=current_user.company_id,
        upcoming_days=upcoming_days,
        as_of_date=as_of_date,
    )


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


@router.get("/daily-summaries", response_model=list[DailySummaryOut])
def list_daily_summaries(
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=90)] = 30,
) -> list[DailySummaryOut]:
    rows = list(
        db.execute(
            select(DailySummary)
            .where(DailySummary.company_id == current_user.company_id)
            .order_by(DailySummary.summary_date.desc(), DailySummary.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [DailySummaryOut.model_validate(r) for r in rows]


@router.post(
    "/daily-summaries/generate",
    response_model=DailySummaryOut,
    dependencies=[Depends(require_csrf)],
)
def generate_daily_summary_endpoint(
    payload: DailySummaryGenerateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_EXPORT))],
    db: Annotated[Session, Depends(get_db)],
) -> DailySummaryOut:
    summary = generate_and_deliver_daily_summary(
        db,
        company_id=current_user.company_id,
        summary_date=payload.summary_date,
        send_email=payload.send_email,
        use_ai=payload.use_ai,
    )
    return DailySummaryOut.model_validate(summary)


@router.post(
    "/daily-summaries/{summary_id}/read",
    response_model=DailySummaryOut,
    dependencies=[Depends(require_csrf)],
)
def mark_summary_read(
    summary_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> DailySummaryOut:
    row = db.execute(
        select(DailySummary).where(
            DailySummary.id == summary_id,
            DailySummary.company_id == current_user.company_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summary not found")
    row.is_read = True
    db.commit()
    db.refresh(row)
    return DailySummaryOut.model_validate(row)


@router.post(
    "/pipeline/run",
    response_model=DailyPipelineRunResponse,
    dependencies=[Depends(require_csrf)],
)
def run_daily_pipeline_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> DailyPipelineRunResponse:
    return run_end_to_end_daily_pipeline(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )


@router.get("/system-jobs", response_model=list[SystemJobOut])
def list_system_jobs(
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> list[SystemJobOut]:
    rows = list(
        db.execute(
            select(SystemJob)
            .where(SystemJob.company_id == current_user.company_id)
            .order_by(SystemJob.last_run_at.desc(), SystemJob.id.desc())
        )
        .scalars()
        .all()
    )
    return [SystemJobOut.model_validate(r) for r in rows]


@router.get("/{report_type}", response_model=ReportDataOut)
def get_structured_report(
    report_type: ReportTypeLiteral,
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    as_of_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> ReportDataOut:
    """Return structured JSON rows & summary totals for all 8 PDF §11.4 operational reports."""
    return build_report_data(
        db,
        company_id=current_user.company_id,
        report_type=report_type,
        as_of_date=as_of_date,
        limit=limit,
    )


@router.get("/{report_type}/export")
def export_report_file(
    report_type: ReportTypeLiteral,
    current_user: Annotated[User, Depends(require_permission(Permission.REPORTS_EXPORT))],
    db: Annotated[Session, Depends(get_db)],
    export_format: Annotated[ReportExportFormat, Query(alias="format")] = "csv",
    as_of_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 2000,
) -> Response:
    """Export any PDF §11.4 report to formula-safe CSV, XLSX, or Devanagari-safe PDF."""
    report = build_report_data(
        db,
        company_id=current_user.company_id,
        report_type=report_type,
        as_of_date=as_of_date,
        limit=limit,
    )
    stamp = report.as_of_date.isoformat()
    if export_format == "xlsx":
        payload = render_report_xlsx(report)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    elif export_format == "pdf":
        payload = render_report_pdf(db, company_id=current_user.company_id, report=report)
        media = "application/pdf"
        ext = "pdf"
    else:
        payload = render_report_csv(report)
        media = "text/csv; charset=utf-8"
        ext = "csv"

    return Response(
        content=payload,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="hisabpilot_{report_type}_{stamp}.{ext}"'
        },
    )
