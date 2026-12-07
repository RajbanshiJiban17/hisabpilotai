"""Daily owner summary generator with strictly grounded AI narrative & email delivery."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.ai_assistant.drafts import LLMAdapter, build_configured_llm_adapter, format_npr_plain
from services.imports.freshness import refresh_company_freshness
from services.messaging.adapters import EmailSMTPAdapter, ProviderSendRequest
from services.messaging.orchestrator import get_effective_send_mode
from services.policy.due_engine import build_company_due_snapshot
from shared.config import get_settings
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    ExceptionStatus,
    InvoiceStatus,
    LanguageCode,
    NotificationStatus,
    UserRole,
)
from shared.db.models.notifications import ApprovalTask, DailySummary, ExceptionRecord, Notification
from shared.db.models.receivables import Invoice, Payment
from shared.security.audit import AuditService

_ZERO = Decimal("0.00")
_NUM_EXTRACT_RE = re.compile(r"\b\d+(?:,\d+)*(?:\.\d+)?\b")


def compute_daily_metrics(
    db: Session,
    *,
    company_id: int,
    summary_date: date | None = None,
    as_of_utc: datetime | None = None,
) -> tuple[date, dict[str, Any]]:
    """Compute verified financial, reminder, approval, & exception metrics strictly from DB."""
    now = as_of_utc or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)

    company = db.execute(select(Company).where(Company.id == company_id)).scalar_one()
    tz = ZoneInfo(company.timezone)
    local_date = summary_date or now.astimezone(tz).date()
    freshness = refresh_company_freshness(db, company_id=company_id, now_utc=now)
    due_snapshot = build_company_due_snapshot(db, company_id=company_id, as_of_utc=now)

    invoices = list(
        db.execute(select(Invoice).where(Invoice.company_id == company_id)).scalars().all()
    )
    open_invoices = [
        inv
        for inv in invoices
        if inv.status not in {InvoiceStatus.PAID, InvoiceStatus.CANCELLED}
        and inv.outstanding_amount > _ZERO
    ]
    total_outstanding = sum((inv.outstanding_amount for inv in open_invoices), start=_ZERO)
    disputed_total = sum(
        (inv.outstanding_amount for inv in open_invoices if inv.is_disputed),
        start=_ZERO,
    )

    due_today_amount = Decimal(str(due_snapshot.bucket_totals.get("due_today", "0.00")))
    overdue_amount = sum(
        (
            Decimal(str(amt))
            for k, amt in due_snapshot.bucket_totals.items()
            if k not in {"upcoming", "due_today", "due_date_missing"}
        ),
        start=_ZERO,
    )

    payments = list(
        db.execute(
            select(Payment).where(
                Payment.company_id == company_id,
                Payment.payment_date == local_date,
            )
        )
        .scalars()
        .all()
    )
    payments_today_amount = sum((p.amount for p in payments), start=_ZERO)

    all_notifs = list(
        db.execute(select(Notification).where(Notification.company_id == company_id))
        .scalars()
        .all()
    )
    sent_count = sum(1 for n in all_notifs if n.status == NotificationStatus.SENT)
    delivered_count = sum(1 for n in all_notifs if n.status == NotificationStatus.DELIVERED)
    queued_count = sum(
        1
        for n in all_notifs
        if n.status in {NotificationStatus.QUEUED, NotificationStatus.APPROVED}
    )
    failed_count = sum(
        1
        for n in all_notifs
        if n.status in {NotificationStatus.FAILED, NotificationStatus.DEAD_LETTER}
    )
    blocked_count = sum(1 for n in all_notifs if n.status == NotificationStatus.BLOCKED)

    pending_approvals = len(
        db.execute(
            select(ApprovalTask.id).where(
                ApprovalTask.company_id == company_id,
                ApprovalTask.decision == ApprovalDecision.PENDING,
            )
        )
        .scalars()
        .all()
    )
    open_exceptions = len(
        db.execute(
            select(ExceptionRecord.id).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        )
        .scalars()
        .all()
    )

    metrics: dict[str, Any] = {
        "company_name": company.name,
        "summary_date": local_date.isoformat(),
        "currency": company.currency,
        "is_data_stale": freshness.is_stale,
        "open_invoices_count": len(open_invoices),
        "total_outstanding_npr": f"{total_outstanding:.2f}",
        "due_today_npr": f"{due_today_amount:.2f}",
        "overdue_npr": f"{overdue_amount:.2f}",
        "disputed_npr": f"{disputed_total:.2f}",
        "payments_today_count": len(payments),
        "payments_today_npr": f"{payments_today_amount:.2f}",
        "reminders_queued": queued_count,
        "reminders_sent": sent_count,
        "reminders_delivered": delivered_count,
        "reminders_failed": failed_count,
        "reminders_blocked": blocked_count,
        "pending_approvals": pending_approvals,
        "open_exceptions": open_exceptions,
    }
    return local_date, metrics


def validate_summary_numbers(text: str, metrics: dict[str, Any]) -> tuple[bool, list[str]]:
    """Reject any AI summary narrative containing numbers not present in computed metrics."""
    cleaned = text.strip()
    if not cleaned:
        return False, ["Summary text is empty"]

    allowed_decimals: set[Decimal] = set()
    for key, val in metrics.items():
        if key in {"company_name", "currency", "summary_date", "is_data_stale"}:
            continue
        if isinstance(val, int):
            allowed_decimals.add(Decimal(val).quantize(_ZERO))
        elif isinstance(val, str):
            try:
                allowed_decimals.add(Decimal(val).quantize(_ZERO))
            except InvalidOperation:
                continue

    # Allow summary_date year/month/day tokens cleanly
    raw_s_date = str(metrics.get("summary_date", ""))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_s_date):
        for part_str in raw_s_date.split("-"):
            allowed_decimals.add(Decimal(int(part_str)).quantize(_ZERO))

    unknown_nums: list[str] = []
    for raw_tok in _NUM_EXTRACT_RE.findall(cleaned):
        try:
            parsed = Decimal(raw_tok.replace(",", "")).quantize(_ZERO)
        except InvalidOperation:
            unknown_nums.append(raw_tok)
            continue
        if parsed not in allowed_decimals:
            unknown_nums.append(raw_tok)

    if unknown_nums:
        return False, [f"Unverified numbers in AI summary: {', '.join(sorted(set(unknown_nums)))}"]
    return True, []


def render_deterministic_summary(metrics: dict[str, Any]) -> str:
    """Render deterministic plain-language owner daily brief using computed metrics only."""
    cur = str(metrics["currency"])
    total_out = format_npr_plain(Decimal(str(metrics["total_outstanding_npr"])))
    overdue = format_npr_plain(Decimal(str(metrics["overdue_npr"])))
    due_today = format_npr_plain(Decimal(str(metrics["due_today_npr"])))
    collected = format_npr_plain(Decimal(str(metrics["payments_today_npr"])))
    stale_note = (
        "SYNC ALERT: Scheduled BUSY data sync is currently stale; financial reminders paused."
        if metrics["is_data_stale"]
        else "BUSY sync status is fresh."
    )
    return (
        f"Daily Receivables Brief — {metrics['company_name']} ({metrics['summary_date']})\n"
        f"- {stale_note}\n"
        f"- Open Receivables: {cur} {total_out} across {metrics['open_invoices_count']} "
        f"open invoice(s) (Due Today: {cur} {due_today}, Overdue: {cur} {overdue}).\n"
        f"- Payments Recorded on {metrics['summary_date']}: {cur} {collected} "
        f"({metrics['payments_today_count']} receipt(s)).\n"
        f"- Reminders: {metrics['reminders_sent']} sent, "
        f"{metrics['reminders_delivered']} delivered, "
        f"{metrics['reminders_queued']} queued, {metrics['reminders_blocked']} blocked, "
        f"{metrics['reminders_failed']} failed.\n"
        f"- Action Items: {metrics['pending_approvals']} pending approval(s), "
        f"{metrics['open_exceptions']} open exception(s)."
    )


def generate_and_deliver_daily_summary(
    db: Session,
    *,
    company_id: int,
    summary_date: date | None = None,
    as_of_utc: datetime | None = None,
    send_email: bool = True,
    use_ai: bool = True,
    ai_adapter: LLMAdapter | None = None,
) -> DailySummary:
    """Compute metrics, generate strictly grounded summary, store in-app, & email owners."""
    now = as_of_utc or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)

    local_date, metrics = compute_daily_metrics(
        db, company_id=company_id, summary_date=summary_date, as_of_utc=now
    )
    baseline_text = render_deterministic_summary(metrics)

    settings = get_settings()
    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one_or_none()
    ai_allowed = (
        settings.ai_enabled and bool(sys_setting and sys_setting.ai_drafts_enabled) and use_ai
    )

    narrative_text = baseline_text
    ai_used = False
    if ai_allowed:
        adapter = ai_adapter or build_configured_llm_adapter()
        if adapter.provider_name != "disabled":
            try:
                candidate = adapter.generate(
                    system_prompt=(
                        "Summarize today's accounts receivable snapshot concisely. "
                        "Use ONLY the exact numbers provided; do not invent or round differently."
                    ),
                    user_prompt=baseline_text,
                    timeout_seconds=settings.ai_timeout_seconds,
                ).strip()
                ok, _ = validate_summary_numbers(candidate, metrics)
                if ok:
                    narrative_text = candidate
                    ai_used = True
            except Exception:
                narrative_text = baseline_text
                ai_used = False

    existing = db.execute(
        select(DailySummary).where(
            DailySummary.company_id == company_id,
            DailySummary.summary_date == local_date,
        )
    ).scalar_one_or_none()
    if existing is None:
        summary_row = DailySummary(
            company_id=company_id,
            summary_date=local_date,
            generated_at=now,
            metrics_json=metrics,
            narrative_text=narrative_text,
            ai_used=ai_used,
            email_sent=False,
            email_recipient_count=0,
            is_read=False,
        )
        db.add(summary_row)
    else:
        summary_row = existing
        summary_row.generated_at = now
        summary_row.metrics_json = metrics
        summary_row.narrative_text = narrative_text
        summary_row.ai_used = ai_used
    db.flush()

    if send_email:
        owners = list(
            db.execute(
                select(User).where(
                    User.company_id == company_id,
                    User.role == UserRole.OWNER_ADMIN,
                    User.is_active.is_(True),
                )
            )
            .scalars()
            .all()
        )
        effective_mode = get_effective_send_mode(sys_setting)
        email_adapter = EmailSMTPAdapter()
        sent_cnt = 0
        last_ref: str | None = None
        for owner in owners:
            req = ProviderSendRequest(
                notification_id=summary_row.id,
                company_id=company_id,
                channel=ChannelType.EMAIL,
                recipient=owner.email,
                subject=(
                    f"Daily Receivables Summary — {metrics['company_name']} "
                    f"({local_date.isoformat()})"
                ),
                body=narrative_text,
                idempotency_key=f"summary-{company_id}-{local_date.isoformat()}-{owner.id}",
                language=LanguageCode.EN,
            )
            res = email_adapter.send(req, effective_send_mode=effective_mode)
            if res.provider_reference:
                sent_cnt += 1
                last_ref = res.provider_reference
        summary_row.email_sent = sent_cnt > 0
        summary_row.email_recipient_count = sent_cnt
        summary_row.provider_reference = last_ref

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=None,
        actor_role="system",
        action="daily_summary.generated",
        entity_type="daily_summary",
        entity_id=summary_row.id,
        after={
            "summary_date": local_date.isoformat(),
            "ai_used": ai_used,
            "email_sent": summary_row.email_sent,
            "email_recipient_count": summary_row.email_recipient_count,
        },
    )
    db.commit()
    db.refresh(summary_row)
    return summary_row
