"""8 PDF §11.4 operational reports and Devanagari-safe, formula-safe CSV/XLSX/PDF exporters."""

from __future__ import annotations

import csv
import io
import os
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from services.imports.freshness import refresh_company_freshness
from services.receivables.invoices import TWO_DP, ZERO, company_today, compute_due_aging
from services.reporting.reconciliation_report import build_reconciliation_report
from shared.db.models.core import AuditEvent, Company
from shared.db.models.enums import (
    ApprovalDecision,
    DeliveryEventStatus,
    InvoiceStatus,
    NotificationStatus,
)
from shared.db.models.notifications import ApprovalTask, ExceptionRecord, Notification
from shared.db.models.receivables import DoNotContact, ImportJob, Invoice, Party
from shared.schemas.day8 import ReportColumnOut, ReportDataOut, ReportTypeLiteral

_PLAIN_NEG_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")
_FORMULA_CHARS = ("=", "+", "@", "\t", "\r")

_FONT_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "C:/Windows/Fonts/kokila.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansDevanagari-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def escape_spreadsheet_formula(val: Any) -> str:
    """Escape CSV/XLSX/PDF formula payloads while preserving negative numeric amounts."""
    text = "" if val is None else str(val)
    stripped = text.lstrip(" ")
    if not stripped:
        return text
    if stripped[0] in _FORMULA_CHARS:
        return "'" + text
    if stripped[0] == "-" and not _PLAIN_NEG_NUMBER_RE.match(stripped):
        return "'" + text
    return text


def _dec_str(val: Decimal | None) -> str:
    if val is None:
        return "0.00"
    return str(val.quantize(TWO_DP))


def build_report_data(
    db: Session,
    *,
    company_id: int,
    report_type: ReportTypeLiteral,
    as_of_date: date | None = None,
    limit: int = 500,
) -> ReportDataOut:
    """Build structured rows, columns, and summary totals for all 8 PDF §11.4 reports."""
    eff_date = as_of_date or company_today(db, company_id)
    now = datetime.now(UTC)

    if report_type == "outstanding":
        return _report_outstanding(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    if report_type == "due_overdue":
        return _report_due_overdue(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    if report_type == "reminder_activity":
        return _report_reminder_activity(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    if report_type == "delivery_failure":
        return _report_delivery_failure(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    if report_type == "reconciliation":
        return _report_reconciliation(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    if report_type == "import_sync_health":
        return _report_import_sync_health(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    if report_type == "approval_exception":
        return _report_approval_exception(
            db, company_id=company_id, eff_date=eff_date, now=now, limit=limit
        )
    return _report_audit(db, company_id=company_id, eff_date=eff_date, now=now, limit=limit)


def _report_outstanding(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    is_open = (
        (Invoice.company_id == company_id)
        & Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED])
        & (Invoice.outstanding_amount > ZERO)
    )
    overdue_expr = case(
        (
            Invoice.due_date_missing.is_(False)
            & Invoice.due_date.is_not(None)
            & (Invoice.due_date < eff_date),
            Invoice.outstanding_amount,
        ),
        else_=ZERO,
    )
    agg_rows = db.execute(
        select(
            Party.id,
            Party.busy_party_code,
            Party.display_name,
            Party.credit_limit,
            Party.status,
            func.count(Invoice.id).label("open_bills"),
            func.coalesce(func.sum(Invoice.outstanding_amount), ZERO).label("outstanding_npr"),
            func.coalesce(func.sum(overdue_expr), ZERO).label("overdue_npr"),
        )
        .join(Invoice, Invoice.party_id == Party.id)
        .where(
            Party.company_id == company_id,
            Party.merged_into_party_id.is_(None),
            is_open,
        )
        .group_by(
            Party.id,
            Party.busy_party_code,
            Party.display_name,
            Party.credit_limit,
            Party.status,
        )
        .order_by(func.sum(Invoice.outstanding_amount).desc())
        .limit(limit)
    ).all()

    dnc_ids = set(
        db.execute(
            select(DoNotContact.party_id).where(
                DoNotContact.company_id == company_id,
                DoNotContact.active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    total_out = ZERO
    total_ovd = ZERO
    rows: list[dict[str, Any]] = []
    for r in agg_rows:
        out_amt = Decimal(str(r.outstanding_npr or 0)).quantize(TWO_DP)
        ovd_amt = Decimal(str(r.overdue_npr or 0)).quantize(TWO_DP)
        total_out += out_amt
        total_ovd += ovd_amt
        rows.append(
            {
                "party_code": r.busy_party_code,
                "party_name": r.display_name,
                "open_bills": int(r.open_bills or 0),
                "overdue_npr": str(ovd_amt),
                "outstanding_npr": str(out_amt),
                "credit_limit_npr": _dec_str(r.credit_limit),
                "dnc_status": "DNC Active" if r.id in dnc_ids else str(r.status.value),
            }
        )

    return ReportDataOut(
        report_type="outstanding",
        title="Customer Outstanding Summary",
        subtitle="Open receivable exposure ranked highest first per customer.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="party_code", label="Party Code"),
            ReportColumnOut(key="party_name", label="Customer Name"),
            ReportColumnOut(key="open_bills", label="Open Bills", align="right"),
            ReportColumnOut(key="overdue_npr", label="Overdue (NPR)", align="right"),
            ReportColumnOut(key="outstanding_npr", label="Outstanding (NPR)", align="right"),
            ReportColumnOut(key="credit_limit_npr", label="Credit Limit", align="right"),
            ReportColumnOut(key="dnc_status", label="Account / DNC"),
        ],
        rows=rows,
        totals={
            "parties_count": len(rows),
            "total_outstanding_npr": str(total_out),
            "total_overdue_npr": str(total_ovd),
        },
    )


def _report_due_overdue(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    inv_rows = db.execute(
        select(Invoice, Party.busy_party_code, Party.display_name)
        .join(Party, Party.id == Invoice.party_id)
        .where(
            Invoice.company_id == company_id,
            Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
            Invoice.outstanding_amount > ZERO,
        )
        .order_by(Invoice.due_date.asc(), Invoice.outstanding_amount.desc())
        .limit(limit)
    ).all()

    total_out = ZERO
    rows: list[dict[str, Any]] = []
    for inv, p_code, p_name in inv_rows:
        days_overdue, aging_bucket = compute_due_aging(
            due_date=inv.due_date,
            due_date_missing=inv.due_date_missing,
            as_of_date=eff_date,
        )
        total_out += inv.outstanding_amount
        rows.append(
            {
                "invoice_number": inv.invoice_number,
                "party_code": p_code,
                "party_name": p_name,
                "due_date": inv.due_date.isoformat() if inv.due_date else "Missing",
                "days_overdue": days_overdue,
                "aging_bucket": aging_bucket,
                "disputed": "Yes" if inv.is_disputed else "No",
                "outstanding_npr": _dec_str(inv.outstanding_amount),
            }
        )

    return ReportDataOut(
        report_type="due_overdue",
        title="Due & Overdue Invoices Schedule",
        subtitle="Open bills sorted by due date with days overdue and dispute holds.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="invoice_number", label="Invoice No."),
            ReportColumnOut(key="party_code", label="Party Code"),
            ReportColumnOut(key="party_name", label="Customer"),
            ReportColumnOut(key="due_date", label="Due Date"),
            ReportColumnOut(key="days_overdue", label="Days Overdue", align="right"),
            ReportColumnOut(key="aging_bucket", label="Aging Bucket"),
            ReportColumnOut(key="disputed", label="Disputed"),
            ReportColumnOut(key="outstanding_npr", label="Outstanding (NPR)", align="right"),
        ],
        rows=rows,
        totals={"invoices_count": len(rows), "total_outstanding_npr": str(total_out)},
    )


def _report_reminder_activity(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    items = db.execute(
        select(Notification, Party.display_name)
        .join(Party, Party.id == Notification.party_id)
        .where(Notification.company_id == company_id)
        .order_by(Notification.id.desc())
        .limit(limit)
    ).all()

    rows: list[dict[str, Any]] = []
    for n, p_name in items:
        rows.append(
            {
                "id": n.id,
                "party_name": p_name,
                "channel": n.channel.value,
                "stage": n.stage.value,
                "language": n.language.value,
                "status": n.status.value,
                "delivery_status": n.delivery_status.value if n.delivery_status else "unknown",
                "amount_npr": _dec_str(n.amount_npr_snapshot),
                "sent_or_scheduled": (n.sent_at or n.scheduled_at).isoformat(),
                "message_preview": (n.content_snapshot or "")[:120],
            }
        )

    return ReportDataOut(
        report_type="reminder_activity",
        title="Reminder Activity Register",
        subtitle="Queued, approved, sent, delivered, and suppressed reminder activity.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="id", label="ID", align="right"),
            ReportColumnOut(key="party_name", label="Customer"),
            ReportColumnOut(key="channel", label="Channel"),
            ReportColumnOut(key="stage", label="Stage"),
            ReportColumnOut(key="language", label="Lang"),
            ReportColumnOut(key="status", label="Queue Status"),
            ReportColumnOut(key="delivery_status", label="Delivery"),
            ReportColumnOut(key="amount_npr", label="Amount (NPR)", align="right"),
            ReportColumnOut(key="sent_or_scheduled", label="Timestamp"),
            ReportColumnOut(key="message_preview", label="Snapshot"),
        ],
        rows=rows,
        totals={"messages_count": len(rows)},
    )


def _report_delivery_failure(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    items = db.execute(
        select(Notification, Party.display_name)
        .join(Party, Party.id == Notification.party_id)
        .where(
            Notification.company_id == company_id,
            Notification.status.in_(
                [
                    NotificationStatus.FAILED,
                    NotificationStatus.DEAD_LETTER,
                    NotificationStatus.BLOCKED,
                ]
            )
            | (Notification.delivery_status == DeliveryEventStatus.FAILED),
        )
        .order_by(Notification.id.desc())
        .limit(limit)
    ).all()

    rows: list[dict[str, Any]] = [
        {
            "id": n.id,
            "party_name": p_name,
            "channel": n.channel.value,
            "stage": n.stage.value,
            "status": n.status.value,
            "delivery_status": n.delivery_status.value if n.delivery_status else "unknown",
            "retry_count": n.retry_count,
            "failure_reason": n.failure_reason or "—",
            "updated_at": n.updated_at.isoformat(),
        }
        for n, p_name in items
    ]

    return ReportDataOut(
        report_type="delivery_failure",
        title="Delivery Failure & Suppression Report",
        subtitle="Failed, dead-lettered, and policy/DNC-blocked reminders for remediation.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="id", label="ID", align="right"),
            ReportColumnOut(key="party_name", label="Customer"),
            ReportColumnOut(key="channel", label="Channel"),
            ReportColumnOut(key="stage", label="Stage"),
            ReportColumnOut(key="status", label="Status"),
            ReportColumnOut(key="delivery_status", label="Delivery"),
            ReportColumnOut(key="retry_count", label="Retries", align="right"),
            ReportColumnOut(key="failure_reason", label="Failure / Block Reason"),
            ReportColumnOut(key="updated_at", label="Last Updated"),
        ],
        rows=rows,
        totals={"failures_count": len(rows)},
    )


def _report_reconciliation(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    rec = build_reconciliation_report(db, company_id=company_id, as_of_date=eff_date)
    rows: list[dict[str, Any]] = [
        {
            "party_code": r.busy_party_code,
            "party_name": r.display_name,
            "invoice_count": r.invoice_count,
            "gross_billed_npr": _dec_str(r.gross_invoice_amount),
            "allocated_npr": _dec_str(r.allocated_amount),
            "computed_outstanding_npr": _dec_str(r.computed_outstanding),
            "busy_pending_npr": _dec_str(r.busy_pending_amount),
            "variance_npr": _dec_str(r.variance_vs_busy),
        }
        for r in rec.party_rows[:limit]
    ]
    return ReportDataOut(
        report_type="reconciliation",
        title="BUSY vs Ledger Reconciliation",
        subtitle="Party-level net receivables compared against BUSY pending totals.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="party_code", label="Party Code"),
            ReportColumnOut(key="party_name", label="Customer"),
            ReportColumnOut(key="invoice_count", label="Invoices", align="right"),
            ReportColumnOut(key="gross_billed_npr", label="Gross Billed", align="right"),
            ReportColumnOut(key="allocated_npr", label="Allocated Paid", align="right"),
            ReportColumnOut(key="computed_outstanding_npr", label="Ledger Net", align="right"),
            ReportColumnOut(key="busy_pending_npr", label="BUSY Pending", align="right"),
            ReportColumnOut(key="variance_npr", label="Variance", align="right"),
        ],
        rows=rows,
        totals={
            "total_invoices_count": rec.totals.total_invoices_count,
            "computed_net_outstanding_npr": _dec_str(rec.totals.computed_net_outstanding),
            "variance_vs_busy_pending_npr": _dec_str(rec.totals.variance_vs_busy_pending),
            "reconciliation_balanced": rec.totals.reconciliation_balanced,
        },
    )


def _report_import_sync_health(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    freshness = refresh_company_freshness(db, company_id=company_id)
    jobs = (
        db.execute(
            select(ImportJob)
            .where(ImportJob.company_id == company_id)
            .order_by(ImportJob.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    rows: list[dict[str, Any]] = [
        {
            "id": j.id,
            "source_file": j.source_file,
            "dataset_type": j.dataset_type.value,
            "status": j.status.value,
            "total_rows": j.total_rows,
            "accepted_rows": j.accepted_rows,
            "quarantined_rows": j.quarantined_rows,
            "rejected_rows": j.rejected_rows,
            "checksum": j.file_checksum[:12],
            "created_at": j.created_at.isoformat(),
        }
        for j in jobs
    ]
    return ReportDataOut(
        report_type="import_sync_health",
        title="Import & BUSY Sync Health Report",
        subtitle=f"Freshness: {'STALE' if freshness.is_stale else 'FRESH'} ({freshness.reason})",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="id", label="Job #", align="right"),
            ReportColumnOut(key="source_file", label="Source File"),
            ReportColumnOut(key="dataset_type", label="Dataset"),
            ReportColumnOut(key="status", label="Status"),
            ReportColumnOut(key="total_rows", label="Total", align="right"),
            ReportColumnOut(key="accepted_rows", label="Accepted", align="right"),
            ReportColumnOut(key="quarantined_rows", label="Quarantined", align="right"),
            ReportColumnOut(key="rejected_rows", label="Rejected", align="right"),
            ReportColumnOut(key="checksum", label="Checksum"),
            ReportColumnOut(key="created_at", label="Imported At"),
        ],
        rows=rows,
        totals={
            "jobs_count": len(rows),
            "is_stale": freshness.is_stale,
            "hours_since_last_sync": freshness.hours_since_last_sync,
        },
    )


def _report_approval_exception(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    app_rows = db.execute(
        select(ApprovalTask, Notification.stage, Party.display_name)
        .join(Notification, Notification.id == ApprovalTask.notification_id)
        .join(Party, Party.id == Notification.party_id)
        .where(ApprovalTask.company_id == company_id)
        .order_by(ApprovalTask.id.desc())
        .limit(limit // 2)
    ).all()
    exc_rows = (
        db.execute(
            select(ExceptionRecord)
            .where(ExceptionRecord.company_id == company_id)
            .order_by(ExceptionRecord.id.desc())
            .limit(limit // 2)
        )
        .scalars()
        .all()
    )

    rows: list[dict[str, Any]] = []
    pending_cnt = 0
    for task, stage, party_name in app_rows:
        if task.decision == ApprovalDecision.PENDING:
            pending_cnt += 1
        rows.append(
            {
                "kind": "Approval",
                "record_id": f"APP-{task.id}",
                "subject": party_name,
                "category": stage.value,
                "status": task.decision.value,
                "severity_or_trigger": task.trigger_reason,
                "created_at": task.created_at.isoformat(),
            }
        )
    for exc in exc_rows:
        rows.append(
            {
                "kind": "Exception",
                "record_id": f"EXC-{exc.id}",
                "subject": f"{exc.linked_entity_type} #{exc.linked_entity_id}",
                "category": exc.exception_type.value,
                "status": exc.status.value,
                "severity_or_trigger": exc.severity.value,
                "created_at": exc.created_at.isoformat(),
            }
        )

    return ReportDataOut(
        report_type="approval_exception",
        title="Approvals & Exceptions Register",
        subtitle="Supervisor sign-off queue paired with reconciliation and contact exceptions.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="kind", label="Register"),
            ReportColumnOut(key="record_id", label="Ref"),
            ReportColumnOut(key="subject", label="Party / Entity"),
            ReportColumnOut(key="category", label="Type / Stage"),
            ReportColumnOut(key="status", label="Status"),
            ReportColumnOut(key="severity_or_trigger", label="Severity / Trigger"),
            ReportColumnOut(key="created_at", label="Created At"),
        ],
        rows=rows,
        totals={"records_count": len(rows), "pending_approvals": pending_cnt},
    )


def _report_audit(
    db: Session, *, company_id: int, eff_date: date, now: datetime, limit: int
) -> ReportDataOut:
    events = (
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.company_id == company_id)
            .order_by(AuditEvent.seq.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    rows: list[dict[str, Any]] = [
        {
            "seq": ev.seq,
            "timestamp": ev.created_at.isoformat(),
            "actor_role": ev.actor_role,
            "action": ev.action,
            "entity": f"{ev.entity_type} #{ev.entity_id}",
            "row_hash_prefix": ev.row_hash[:16],
        }
        for ev in events
    ]
    return ReportDataOut(
        report_type="audit",
        title="Tamper-Evident Audit Log Report",
        subtitle="Hash-chained immutable action history for compliance & governance.",
        as_of_date=eff_date,
        generated_at=now,
        columns=[
            ReportColumnOut(key="seq", label="Seq", align="right"),
            ReportColumnOut(key="timestamp", label="Timestamp"),
            ReportColumnOut(key="actor_role", label="Actor Role"),
            ReportColumnOut(key="action", label="Action"),
            ReportColumnOut(key="entity", label="Target Entity"),
            ReportColumnOut(key="row_hash_prefix", label="Row Hash"),
        ],
        rows=rows,
        totals={"events_count": len(rows)},
    )


def render_report_csv(report: ReportDataOut) -> bytes:
    """Render report as UTF-8 BOM CSV with formula-injection neutralization."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([escape_spreadsheet_formula(col.label) for col in report.columns])
    for row in report.rows:
        writer.writerow(
            [escape_spreadsheet_formula(row.get(col.key, "")) for col in report.columns]
        )
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_report_xlsx(report: ReportDataOut) -> bytes:
    """Render report as styled XLSX workbook with formula-injection protection."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = report.report_type[:31]

    ws.cell(row=1, column=1, value=escape_spreadsheet_formula(f"HisabPilot AI — {report.title}"))
    ws.cell(row=1, column=1).font = Font(bold=True, size=13, color="0F5C4D")
    ws.cell(
        row=2,
        column=1,
        value=escape_spreadsheet_formula(
            f"As-of: {report.as_of_date.isoformat()} | {report.subtitle}"
        ),
    )
    ws.cell(row=2, column=1).font = Font(size=10, color="555555")

    header_fill = PatternFill(start_color="0F5C4D", end_color="0F5C4D", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=10)

    header_row = 4
    for col_idx, col in enumerate(report.columns, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=escape_spreadsheet_formula(col.label))
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal=col.align)

    col_widths = [max(len(col.label) + 4, 12) for col in report.columns]
    for r_offset, row_data in enumerate(report.rows, start=1):
        excel_row = header_row + r_offset
        for col_idx, col in enumerate(report.columns, start=1):
            raw_val = row_data.get(col.key, "")
            safe_str = escape_spreadsheet_formula(raw_val)
            cell = ws.cell(row=excel_row, column=col_idx, value=safe_str)
            if isinstance(cell, Cell):
                cell.data_type = "s"
            cell.alignment = Alignment(horizontal=col.align)
            col_widths[col_idx - 1] = min(max(col_widths[col_idx - 1], len(safe_str) + 3), 42)

    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _resolve_devanagari_font_path() -> str | None:
    custom = os.environ.get("HISAB_PDF_FONT_PATH")
    if custom and Path(custom).is_file():
        return custom
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def render_report_pdf(
    db: Session,
    *,
    company_id: int,
    report: ReportDataOut,
) -> bytes:
    """Render report as Devanagari-capable, formula-safe A4 landscape PDF."""
    company_name = (
        db.execute(select(Company.name).where(Company.id == company_id)).scalar_one_or_none()
        or "HisabPilot AI"
    )
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    font_path = _resolve_devanagari_font_path()
    font_family = "Helvetica"
    if font_path:
        pdf.add_font("Deva", "", font_path)
        pdf.set_text_shaping(True)
        font_family = "Deva"

    def _safe_pdf_text(val: Any, max_len: int = 80) -> str:
        s = escape_spreadsheet_formula(val).replace("\n", " ").strip()
        if font_family == "Helvetica":
            s = s.encode("latin-1", "replace").decode("latin-1")
        return s[:max_len]

    pdf.set_font(font_family, size=14)
    pdf.cell(
        0,
        8,
        _safe_pdf_text(f"{company_name} — {report.title}", 120),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_font(font_family, size=9)
    pdf.set_text_color(80, 90, 86)
    subtitle_line = (
        f"As-of Date: {report.as_of_date.isoformat()} | "
        f"{report.subtitle} | Rows: {len(report.rows)}"
    )
    pdf.cell(
        0,
        6,
        _safe_pdf_text(subtitle_line, 150),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(2)

    usable_w = pdf.epw
    col_count = max(1, len(report.columns))
    col_w = usable_w / col_count

    pdf.set_fill_color(15, 92, 77)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(font_family, size=8)
    for col in report.columns:
        pdf.cell(col_w, 7, _safe_pdf_text(col.label, 24), border=1, align="L", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 28, 24)
    for idx, row_data in enumerate(report.rows[:250]):
        if idx % 2 == 1:
            pdf.set_fill_color(244, 241, 234)
            fill = True
        else:
            fill = False
        for col in report.columns:
            txt = _safe_pdf_text(row_data.get(col.key, ""), 28)
            align = "R" if col.align == "right" else "L"
            pdf.cell(col_w, 6, txt, border=1, align=align, fill=fill)
        pdf.ln()

    return bytes(pdf.output())
