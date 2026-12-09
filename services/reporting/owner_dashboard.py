"""SQL-aggregated Owner Dashboard service (PDF §11.1) tuned for 10,000+ invoices."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from services.imports.freshness import evaluate_freshness
from services.receivables.invoices import TWO_DP, ZERO
from shared.db.models.core import AuditEvent, Company, SystemJob, SystemSetting
from shared.db.models.enums import (
    ApprovalDecision,
    DeliveryEventStatus,
    ExceptionStatus,
    ImportStatus,
    InvoiceStatus,
    NotificationStatus,
)
from shared.db.models.notifications import ApprovalTask, DailySummary, ExceptionRecord, Notification
from shared.db.models.receivables import DoNotContact, ImportJob, Invoice, Party, Payment
from shared.schemas.day7 import (
    ActivityTimelineItemOut,
    AgingBucketStatOut,
    OwnerDashboardKpisOut,
    OwnerDashboardResponse,
    ReminderFunnelOut,
    SyncHealthOverviewOut,
    TopDebtorPartyOut,
    TrendPointOut,
)

_BUCKET_META: tuple[tuple[str, str], ...] = (
    ("upcoming", "Upcoming"),
    ("due_today", "Due Today"),
    ("1-7", "1-7 Days Overdue"),
    ("8-15", "8-15 Days Overdue"),
    ("16-30", "16-30 Days Overdue"),
    ("31-60", "31-60 Days Overdue"),
    ("60+", "60+ Days Overdue"),
    ("due_date_missing", "Due Date Missing"),
)


def _dec(val: Any) -> Decimal:
    if val is None:
        return ZERO
    return Decimal(str(val)).quantize(TWO_DP)


def _int(val: Any) -> int:
    return int(val or 0)


def build_owner_dashboard(
    db: Session,
    *,
    company_id: int,
    upcoming_days: int = 7,
    as_of_date: date | None = None,
) -> OwnerDashboardResponse:
    """Compute all PDF §11.1 KPIs, ageing, funnel, top debtors, trends, and activity in SQL."""
    company, setting = db.execute(
        select(Company, SystemSetting)
        .join(SystemSetting, SystemSetting.company_id == Company.id)
        .where(Company.id == company_id)
    ).one()
    eff_date = as_of_date or datetime.now(ZoneInfo(company.timezone)).date()
    d_upcoming_end = eff_date + timedelta(days=upcoming_days)
    d_7 = eff_date - timedelta(days=7)
    d_15 = eff_date - timedelta(days=15)
    d_30 = eff_date - timedelta(days=30)
    d_60 = eff_date - timedelta(days=60)

    is_open = (
        (Invoice.company_id == company_id)
        & Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED])
        & (Invoice.outstanding_amount > ZERO)
    )
    has_due = Invoice.due_date_missing.is_(False) & Invoice.due_date.is_not(None)
    missing_cond = Invoice.due_date_missing.is_(True) | Invoice.due_date.is_(None)

    cond_upcoming_win = (
        has_due & (Invoice.due_date > eff_date) & (Invoice.due_date <= d_upcoming_end)
    )
    cond_upcoming_all = has_due & (Invoice.due_date > eff_date)
    cond_due_today = has_due & (Invoice.due_date == eff_date)
    cond_overdue_all = has_due & (Invoice.due_date < eff_date)
    cond_b_1_7 = has_due & (Invoice.due_date < eff_date) & (Invoice.due_date >= d_7)
    cond_b_8_15 = has_due & (Invoice.due_date < d_7) & (Invoice.due_date >= d_15)
    cond_b_16_30 = has_due & (Invoice.due_date < d_15) & (Invoice.due_date >= d_30)
    cond_b_31_60 = has_due & (Invoice.due_date < d_30) & (Invoice.due_date >= d_60)
    cond_b_60p = has_due & (Invoice.due_date < d_60)

    def _sum_when(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, Invoice.outstanding_amount), else_=ZERO)), ZERO)

    def _cnt_when(cond: Any) -> Any:
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    inv_agg = db.execute(
        select(
            func.coalesce(func.sum(Invoice.outstanding_amount), ZERO).label("total_out"),
            func.count(Invoice.id).label("open_cnt"),
            _sum_when(cond_due_today).label("due_today_amt"),
            _cnt_when(cond_due_today).label("due_today_cnt"),
            _sum_when(cond_upcoming_win).label("upcoming_win_amt"),
            _cnt_when(cond_upcoming_win).label("upcoming_win_cnt"),
            _sum_when(cond_upcoming_all).label("upcoming_all_amt"),
            _cnt_when(cond_upcoming_all).label("upcoming_all_cnt"),
            _sum_when(cond_overdue_all).label("overdue_amt"),
            _cnt_when(cond_overdue_all).label("overdue_cnt"),
            _sum_when(missing_cond).label("missing_amt"),
            _cnt_when(missing_cond).label("missing_cnt"),
            _sum_when(cond_b_1_7).label("b_1_7_amt"),
            _cnt_when(cond_b_1_7).label("b_1_7_cnt"),
            _sum_when(cond_b_8_15).label("b_8_15_amt"),
            _cnt_when(cond_b_8_15).label("b_8_15_cnt"),
            _sum_when(cond_b_16_30).label("b_16_30_amt"),
            _cnt_when(cond_b_16_30).label("b_16_30_cnt"),
            _sum_when(cond_b_31_60).label("b_31_60_amt"),
            _cnt_when(cond_b_31_60).label("b_31_60_cnt"),
            _sum_when(cond_b_60p).label("b_60p_amt"),
            _cnt_when(cond_b_60p).label("b_60p_cnt"),
        ).where(is_open)
    ).one()

    pay_agg = db.execute(
        select(
            func.coalesce(
                func.sum(Payment.amount - Payment.unallocated_amount),
                ZERO,
            ).label("allocated_amt"),
            func.coalesce(func.sum(Payment.unallocated_amount), ZERO).label("unapplied_amt"),
            func.coalesce(
                func.sum(
                    case(
                        (Payment.is_advance.is_(True), Payment.unallocated_amount),
                        else_=ZERO,
                    )
                ),
                ZERO,
            ).label("advance_amt"),
        ).where(Payment.company_id == company_id)
    ).one()

    counts_row = db.execute(
        select(
            select(func.count(ExceptionRecord.id))
            .where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
            .scalar_subquery()
            .label("open_exc_cnt"),
            select(func.count(ApprovalTask.id))
            .where(
                ApprovalTask.company_id == company_id,
                ApprovalTask.decision == ApprovalDecision.PENDING,
            )
            .scalar_subquery()
            .label("pending_app_cnt"),
            select(func.count(ImportJob.id))
            .where(
                ImportJob.company_id == company_id,
                ImportJob.status == ImportStatus.FAILED,
            )
            .scalar_subquery()
            .label("failed_imp_cnt"),
            select(SystemJob.next_run_at)
            .where(
                SystemJob.company_id == company_id,
                SystemJob.job_type == "daily_pipeline",
            )
            .scalar_subquery()
            .label("pipeline_next_run_at"),
        )
    ).one()
    open_exc_count = _int(counts_row.open_exc_cnt)
    pending_app_count = _int(counts_row.pending_app_cnt)
    failed_imports_count = _int(counts_row.failed_imp_cnt)
    pipeline_next_run_at = counts_row.pipeline_next_run_at

    kpis = OwnerDashboardKpisOut(
        as_of_date=eff_date,
        upcoming_days=upcoming_days,
        total_outstanding_npr=_dec(inv_agg.total_out),
        open_invoices_count=_int(inv_agg.open_cnt),
        due_today_npr=_dec(inv_agg.due_today_amt),
        due_today_count=_int(inv_agg.due_today_cnt),
        upcoming_due_npr=_dec(inv_agg.upcoming_win_amt),
        upcoming_due_count=_int(inv_agg.upcoming_win_cnt),
        overdue_npr=_dec(inv_agg.overdue_amt),
        overdue_count=_int(inv_agg.overdue_cnt),
        due_date_missing_npr=_dec(inv_agg.missing_amt),
        due_date_missing_count=_int(inv_agg.missing_cnt),
        total_payments_allocated_npr=_dec(pay_agg.allocated_amt),
        total_unapplied_receipts_npr=_dec(pay_agg.unapplied_amt),
        total_advance_receipts_npr=_dec(pay_agg.advance_amt),
        open_exceptions_count=open_exc_count,
        pending_approvals_count=pending_app_count,
        failed_imports_count=failed_imports_count,
    )

    bucket_values: dict[str, tuple[int, Decimal]] = {
        "upcoming": (_int(inv_agg.upcoming_all_cnt), _dec(inv_agg.upcoming_all_amt)),
        "due_today": (_int(inv_agg.due_today_cnt), _dec(inv_agg.due_today_amt)),
        "1-7": (_int(inv_agg.b_1_7_cnt), _dec(inv_agg.b_1_7_amt)),
        "8-15": (_int(inv_agg.b_8_15_cnt), _dec(inv_agg.b_8_15_amt)),
        "16-30": (_int(inv_agg.b_16_30_cnt), _dec(inv_agg.b_16_30_amt)),
        "31-60": (_int(inv_agg.b_31_60_cnt), _dec(inv_agg.b_31_60_amt)),
        "60+": (_int(inv_agg.b_60p_cnt), _dec(inv_agg.b_60p_amt)),
        "due_date_missing": (_int(inv_agg.missing_cnt), _dec(inv_agg.missing_amt)),
    }
    aging_buckets = [
        AgingBucketStatOut(
            bucket=key,
            label=label,
            count=bucket_values[key][0],
            amount_npr=bucket_values[key][1],
        )
        for key, label in _BUCKET_META
    ]

    # Top 8 debtor parties (pure single-table SQL group by party_id, then PK lookup on <=16 rows)
    debtor_rows = db.execute(
        select(
            Invoice.party_id.label("party_id"),
            func.count(Invoice.id).label("open_cnt"),
            func.coalesce(func.sum(Invoice.outstanding_amount), ZERO).label("out_amt"),
            _sum_when(cond_overdue_all).label("overdue_amt"),
        )
        .where(is_open)
        .group_by(Invoice.party_id)
        .order_by(func.sum(Invoice.outstanding_amount).desc(), Invoice.party_id.asc())
        .limit(16)
    ).all()

    candidate_ids = [r.party_id for r in debtor_rows]
    party_meta: dict[int, tuple[str, str]] = {}
    dnc_ids: set[int] = set()
    if candidate_ids:
        party_meta = {
            pid: (code, name)
            for pid, code, name in db.execute(
                select(Party.id, Party.busy_party_code, Party.display_name).where(
                    Party.company_id == company_id,
                    Party.id.in_(candidate_ids),
                    Party.merged_into_party_id.is_(None),
                )
            ).all()
        }
        active_ids = [r.party_id for r in debtor_rows if r.party_id in party_meta][:8]
        if active_ids:
            dnc_ids = set(
                db.execute(
                    select(DoNotContact.party_id).where(
                        DoNotContact.company_id == company_id,
                        DoNotContact.party_id.in_(active_ids),
                        DoNotContact.active.is_(True),
                    )
                )
                .scalars()
                .all()
            )

    top_debtors = [
        TopDebtorPartyOut(
            party_id=r.party_id,
            busy_party_code=party_meta[r.party_id][0],
            display_name=party_meta[r.party_id][1],
            open_invoice_count=_int(r.open_cnt),
            outstanding_npr=_dec(r.out_amt),
            overdue_npr=_dec(r.overdue_amt),
            dnc_active=r.party_id in dnc_ids,
        )
        for r in debtor_rows
        if r.party_id in party_meta
    ][:8]

    # Reminder funnel status counts
    notif_counts_rows = db.execute(
        select(Notification.status, func.count(Notification.id))
        .where(Notification.company_id == company_id)
        .group_by(Notification.status)
    ).all()
    funnel_map = {st: _int(cnt) for st, cnt in notif_counts_rows}
    reminder_funnel = ReminderFunnelOut(
        queued=funnel_map.get(NotificationStatus.QUEUED, 0),
        approved=funnel_map.get(NotificationStatus.APPROVED, 0),
        awaiting_approval=funnel_map.get(NotificationStatus.AWAITING_APPROVAL, 0),
        sending=funnel_map.get(NotificationStatus.SENDING, 0),
        sent=funnel_map.get(NotificationStatus.SENT, 0),
        delivered=funnel_map.get(NotificationStatus.DELIVERED, 0),
        failed=funnel_map.get(NotificationStatus.FAILED, 0),
        dead_letter=funnel_map.get(NotificationStatus.DEAD_LETTER, 0),
        blocked=funnel_map.get(NotificationStatus.BLOCKED, 0),
        cancelled=funnel_map.get(NotificationStatus.CANCELLED, 0),
    )

    # 14-day trend series
    trend_start = eff_date - timedelta(days=13)
    pay_trend_rows = db.execute(
        select(
            Payment.payment_date.label("p_date"),
            func.coalesce(func.sum(Payment.amount), ZERO).label("col_amt"),
        )
        .where(
            Payment.company_id == company_id,
            Payment.payment_date >= trend_start,
            Payment.payment_date <= eff_date,
        )
        .group_by(Payment.payment_date)
    ).all()
    collections_by_day = {r.p_date: _dec(r.col_amt) for r in pay_trend_rows}

    notif_day_expr = func.date(Notification.created_at)
    notif_trend_rows = db.execute(
        select(
            notif_day_expr.label("n_date"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Notification.status.in_(
                                [NotificationStatus.SENT, NotificationStatus.DELIVERED]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("sent_cnt"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Notification.status == NotificationStatus.DELIVERED)
                            | (Notification.delivery_status == DeliveryEventStatus.DELIVERED),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("deliv_cnt"),
        )
        .where(
            Notification.company_id == company_id,
            Notification.created_at >= datetime.combine(trend_start, datetime.min.time()),
        )
        .group_by(notif_day_expr)
    ).all()
    reminders_by_day: dict[date, tuple[int, int]] = {}
    for r in notif_trend_rows:
        if r.n_date:
            d_key = (
                r.n_date
                if isinstance(r.n_date, date)
                else date.fromisoformat(str(r.n_date)[:10])
            )
            reminders_by_day[d_key] = (_int(r.sent_cnt), _int(r.deliv_cnt))

    summary_rows = list(
        db.execute(
            select(DailySummary)
            .where(
                DailySummary.company_id == company_id,
                DailySummary.summary_date >= trend_start,
                DailySummary.summary_date <= eff_date,
            )
            .order_by(DailySummary.summary_date.asc())
        )
        .scalars()
        .all()
    )
    outstanding_by_day: dict[date, Decimal] = {}
    for sr in summary_rows:
        raw_out = sr.metrics_json.get("total_outstanding_npr")
        if raw_out is not None:
            outstanding_by_day[sr.summary_date] = _dec(raw_out)

    daily_trends: list[TrendPointOut] = []
    for offset in range(14):
        cur_day = trend_start + timedelta(days=offset)
        sent_cnt, deliv_cnt = reminders_by_day.get(cur_day, (0, 0))
        daily_trends.append(
            TrendPointOut(
                trend_date=cur_day,
                collections_npr=collections_by_day.get(cur_day, ZERO),
                reminders_sent=sent_cnt,
                reminders_delivered=deliv_cnt,
                outstanding_npr=outstanding_by_day.get(cur_day),
            )
        )

    # Recent activity timeline (15 most recent audit events)
    audit_rows = list(
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.company_id == company_id)
            .order_by(AuditEvent.seq.desc())
            .limit(15)
        )
        .scalars()
        .all()
    )
    activity_timeline = [
        ActivityTimelineItemOut(
            id=ev.id,
            timestamp=ev.created_at,
            actor_role=ev.actor_role,
            action=ev.action,
            entity_type=ev.entity_type,
            entity_id=ev.entity_id,
        )
        for ev in audit_rows
    ]

    # Read-only sync health evaluation (avoids DB write/flush inside GET endpoint)
    freshness = evaluate_freshness(
        company_id=company_id,
        timezone_name=company.timezone,
        expected_sync_time=setting.expected_sync_time,
        stale_after_hours=setting.stale_after_hours,
        last_successful_import_at=setting.last_successful_import_at,
        last_agent_heartbeat_at=setting.last_agent_heartbeat_at,
        now_utc=datetime.now(UTC),
    )
    next_sync = (
        pipeline_next_run_at
        if pipeline_next_run_at is not None
        else (
            freshness.last_successful_import_at + timedelta(hours=24)
            if freshness.last_successful_import_at is not None
            else None
        )
    )
    sync_health = SyncHealthOverviewOut(
        is_data_stale=freshness.is_stale,
        freshness_reason=freshness.reason,
        last_successful_import_at=freshness.last_successful_import_at,
        next_scheduled_sync_at=next_sync,
        last_agent_heartbeat_at=freshness.last_agent_heartbeat_at,
    )

    return OwnerDashboardResponse(
        kpis=kpis,
        sync_health=sync_health,
        aging_buckets=aging_buckets,
        top_debtors=top_debtors,
        reminder_funnel=reminder_funnel,
        daily_trends=daily_trends,
        activity_timeline=activity_timeline,
    )
