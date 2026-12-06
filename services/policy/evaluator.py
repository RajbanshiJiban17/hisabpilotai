"""Deterministic Policy Evaluator implementing PDF §5.3 in strict sequential order."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.imports.freshness import evaluate_freshness
from services.policy.due_engine import evaluate_invoice_due_state, parse_ageing_buckets
from services.policy.manager import (
    get_active_policy,
    get_policy_by_version,
    is_date_holiday,
    list_holidays,
    parse_policy_config,
)
from shared.db.models.core import Company, Holiday, SystemJob, SystemSetting
from shared.db.models.enums import (
    AdjustmentStatus,
    ChannelType,
    ConsentStatus,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    LanguageCode,
    NotificationStatus,
    PartyStatus,
    PaymentStatus,
    PolicyDecisionType,
    ReminderStage,
    SystemJobStatus,
)
from shared.db.models.notifications import ExceptionRecord, Notification, PolicyDecision
from shared.db.models.receivables import (
    Adjustment,
    DoNotContact,
    Invoice,
    Party,
    PartyContact,
    Payment,
)
from shared.schemas.policy import PolicyRuleConfig
from shared.security.audit import AuditService

_WEEKDAY_CODES: tuple[str, ...] = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
_ZERO = Decimal("0.00")


@dataclass(frozen=True)
class StepTrace:
    step_no: int
    check_name: str
    passed: bool
    outcome: str
    detail: str


@dataclass(frozen=True)
class ContactCandidate:
    phone_e164: str | None
    is_mobile_valid: bool
    is_landline: bool
    email: str | None
    preferred_channel: ChannelType
    preferred_language: LanguageCode
    consent_status: ConsentStatus
    opted_out: bool


@dataclass(frozen=True)
class CandidateContext:
    company_id: int
    timezone: str
    eval_dt_local: datetime
    is_data_stale: bool
    party_id: int
    party_code: str
    party_name: str
    party_status: PartyStatus
    party_segment: str | None
    party_is_sensitive: bool
    party_dnc_active: bool
    has_unconfident_match: bool
    unconfident_match_detail: str | None
    invoice_id: int | None
    invoice_refs: tuple[str, ...]
    outstanding_amount: Decimal
    days_until_due: int | None
    days_overdue: int | None
    aging_bucket: str
    due_date_missing: bool
    is_disputed: bool
    stage: ReminderStage | None
    contacts: tuple[ContactCandidate, ...]
    holidays: tuple[Holiday, ...] = ()
    reminders_last_30_days: int = 0
    last_reminder_sent_at_utc: datetime | None = None
    existing_idempotency_keys: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class EvaluationResult:
    decision: PolicyDecisionType
    reasons: list[str]
    stage: ReminderStage | None
    selected_channel: ChannelType | None
    language: LanguageCode
    scheduled_for: datetime | None
    idempotency_key: str
    step_trace: list[StepTrace]


def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def _in_time_range(check: time, start: time, end: time) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= check < end
    return check >= start or check < end


def _compute_idempotency_key(
    *,
    company_id: int,
    party_id: int,
    invoice_refs: tuple[str, ...],
    stage: ReminderStage | None,
    local_date: date,
    policy_version: int,
) -> str:
    raw = (
        f"{company_id}:{party_id}:{','.join(sorted(invoice_refs))}:"
        f"{stage.value if stage else 'none'}:{local_date.isoformat()}:v{policy_version}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:64]


def _next_valid_window_utc(
    config: PolicyRuleConfig,
    start_local: datetime,
    holidays: tuple[Holiday, ...],
) -> datetime:
    """Compute the earliest permitted send datetime in UTC strictly >= start_local."""
    tz = start_local.tzinfo or ZoneInfo("Asia/Kathmandu")
    win_start = _parse_hhmm(config.send_window_start)
    win_end = _parse_hhmm(config.send_window_end)
    q_start = _parse_hhmm(config.quiet_hours_start)
    q_end = _parse_hhmm(config.quiet_hours_end)

    for day_offset in range(0, 31):
        cand_date = start_local.date() + timedelta(days=day_offset)
        wd = _WEEKDAY_CODES[cand_date.weekday()]
        if wd in config.weekly_off_days or wd not in config.allowed_days:
            continue
        if config.respect_holidays and is_date_holiday(cand_date, list(holidays)):
            continue

        cand_time = win_start if day_offset > 0 else max(start_local.time(), win_start)
        if not _in_time_range(cand_time, win_start, win_end):
            continue
        if _in_time_range(cand_time, q_start, q_end):
            # Try quiet_hours_end on same day if within send window
            if _in_time_range(q_end, win_start, win_end) and (
                day_offset > 0 or q_end >= start_local.time()
            ):
                cand_time = q_end
            else:
                continue

        local_dt = datetime.combine(cand_date, cand_time, tzinfo=tz)
        return local_dt.astimezone(UTC)

    return (start_local + timedelta(days=1)).astimezone(UTC)


def _select_permitted_channel(
    config: PolicyRuleConfig,
    contacts: tuple[ContactCandidate, ...],
) -> tuple[ChannelType | None, LanguageCode, str]:
    """Resolve permitted channel & language without violating consent or opt-out."""
    if not contacts:
        return None, config.default_language, "No contacts on record for party"

    active_contacts = [c for c in contacts if not c.opted_out]
    if not active_contacts:
        return None, config.default_language, "All contacts opted out"

    consented = [c for c in active_contacts if c.consent_status == ConsentStatus.GRANTED]
    if not consented:
        revoked = any(c.consent_status == ConsentStatus.REVOKED for c in active_contacts)
        return (
            None,
            active_contacts[0].preferred_language,
            "Contact consent revoked" if revoked else "Contact consent pending/not granted",
        )

    def _contact_supports(contact: ContactCandidate, channel: ChannelType) -> bool:
        if channel in {ChannelType.WHATSAPP, ChannelType.SMS}:
            return bool(contact.phone_e164 and contact.is_mobile_valid and not contact.is_landline)
        if channel == ChannelType.EMAIL:
            return bool(contact.email and "@" in contact.email)
        return False

    # Try preferred channels on consented contacts first
    for c in consented:
        if (
            c.preferred_channel in config.channel_priority
            and _contact_supports(c, c.preferred_channel)
        ):
            return c.preferred_channel, c.preferred_language, "Preferred channel verified"

    if config.allow_channel_fallback:
        for ch in config.channel_priority:
            for c in consented:
                if _contact_supports(c, ch):
                    return ch, c.preferred_language, f"Fallback channel {ch.value} verified"

    return None, consented[0].preferred_language, "No valid mobile or email for allowed channels"


def evaluate_policy_candidate(
    *,
    config: PolicyRuleConfig,
    policy_version: int,
    ctx: CandidateContext,
) -> EvaluationResult:
    """Evaluate a party/invoice candidate strictly following PDF §5.3 step sequence.

    Sequence:
    1. Fresh sync -> 2. Confident match -> 3. Positive valid amount & segment ->
    4. Valid permitted contact -> 5. Dispute / account block ->
    6. Allowed date/time & frequency -> 7. Approval rules -> 8. Idempotency.
    """
    trace: list[StepTrace] = []
    local_date = ctx.eval_dt_local.date()
    idem_key = _compute_idempotency_key(
        company_id=ctx.company_id,
        party_id=ctx.party_id,
        invoice_refs=ctx.invoice_refs,
        stage=ctx.stage,
        local_date=local_date,
        policy_version=policy_version,
    )
    default_lang = (
        ctx.contacts[0].preferred_language if ctx.contacts else config.default_language
    )

    def _blocked(
        step_no: int,
        check_name: str,
        reason: str,
        detail: str,
        *,
        channel: ChannelType | None = None,
        lang: LanguageCode = default_lang,
    ) -> EvaluationResult:
        trace.append(
            StepTrace(
                step_no=step_no,
                check_name=check_name,
                passed=False,
                outcome="blocked",
                detail=detail,
            )
        )
        return EvaluationResult(
            decision=PolicyDecisionType.BLOCKED,
            reasons=[reason],
            stage=ctx.stage,
            selected_channel=channel,
            language=lang,
            scheduled_for=None,
            idempotency_key=idem_key,
            step_trace=trace,
        )

    # Step 1: Fresh successful BUSY sync?
    if ctx.is_data_stale and config.pause_on_stale_data:
        return _blocked(
            1,
            "fresh_busy_sync",
            "STALE_DATA",
            "Latest scheduled BUSY sync is stale; paused by safe policy default",
        )
    trace.append(
        StepTrace(
            step_no=1,
            check_name="fresh_busy_sync",
            passed=True,
            outcome="continue",
            detail="Sync data is fresh or stale-pause disabled",
        )
    )

    # Step 2: Party and invoice confidently matched (and valid due date / stage)?
    if ctx.due_date_missing and config.block_missing_due_date:
        return _blocked(
            2,
            "confident_match",
            "DUE_DATE_MISSING",
            "Invoice has missing due date; blocked without guessing",
        )
    if ctx.has_unconfident_match:
        return _blocked(
            2,
            "confident_match",
            "UNCONFIDENT_MATCH",
            ctx.unconfident_match_detail or "Open reconciliation/party conflict requires review",
        )
    if ctx.stage is None or ctx.stage not in config.enabled_stages:
        return _blocked(
            2,
            "confident_match",
            "STAGE_NOT_ELIGIBLE",
            "Invoice is outside active reminder stage windows",
        )
    trace.append(
        StepTrace(
            step_no=2,
            check_name="confident_match",
            passed=True,
            outcome="continue",
            detail=f"Confident match verified for stage {ctx.stage.value}",
        )
    )

    # Step 3: Outstanding amount is positive and valid (+ segment rules)?
    if ctx.outstanding_amount <= _ZERO:
        return _blocked(
            3,
            "positive_valid_amount",
            "NON_POSITIVE_OUTSTANDING",
            "Outstanding balance is zero or non-positive",
        )
    if ctx.outstanding_amount < config.min_outstanding_npr:
        return _blocked(
            3,
            "positive_valid_amount",
            "BELOW_MIN_AMOUNT",
            f"Outstanding {ctx.outstanding_amount} < minimum {config.min_outstanding_npr}",
        )
    seg = (ctx.party_segment or "").strip().lower()
    if config.excluded_segments and seg in {s.strip().lower() for s in config.excluded_segments}:
        return _blocked(
            3,
            "positive_valid_amount",
            "SEGMENT_EXCLUDED",
            f"Party segment '{ctx.party_segment}' is excluded by policy",
        )
    if config.allowed_segments and seg not in {s.strip().lower() for s in config.allowed_segments}:
        return _blocked(
            3,
            "positive_valid_amount",
            "SEGMENT_NOT_INCLUDED",
            f"Party segment '{ctx.party_segment}' not in allowed segments",
        )
    trace.append(
        StepTrace(
            step_no=3,
            check_name="positive_valid_amount",
            passed=True,
            outcome="continue",
            detail=f"Valid outstanding NPR {ctx.outstanding_amount}",
        )
    )

    # Step 4: Contact valid and permitted?
    if ctx.party_dnc_active and config.block_dnc:
        return _blocked(
            4,
            "contact_valid_permitted",
            "DO_NOT_CONTACT_ACTIVE",
            "Active Do-Not-Contact suppression is enabled on this party",
        )
    if config.block_opted_out and ctx.contacts and all(c.opted_out for c in ctx.contacts):
        return _blocked(
            4,
            "contact_valid_permitted",
            "CONTACT_OPTED_OUT",
            "All contacts for party have opted out",
        )
    selected_channel, selected_lang, contact_detail = _select_permitted_channel(
        config, ctx.contacts
    )
    if selected_channel is None:
        reason_code = (
            "CONTACT_OPTED_OUT"
            if "opted out" in contact_detail.lower()
            else "CONSENT_NOT_GRANTED"
            if "consent" in contact_detail.lower()
            else "INVALID_OR_MISSING_CONTACT"
        )
        if config.block_invalid_contact or reason_code != "INVALID_OR_MISSING_CONTACT":
            return _blocked(
                4,
                "contact_valid_permitted",
                reason_code,
                contact_detail,
                lang=selected_lang,
            )
    trace.append(
        StepTrace(
            step_no=4,
            check_name="contact_valid_permitted",
            passed=True,
            outcome="continue",
            detail=f"{contact_detail} ({selected_channel.value if selected_channel else 'none'})",
        )
    )

    # Step 5: Invoice disputed or account blocked?
    if ctx.is_disputed and config.block_disputed:
        return _blocked(
            5,
            "dispute_or_account_block",
            "INVOICE_DISPUTED",
            "Invoice is marked disputed; reminders suppressed until resolved",
            channel=selected_channel,
            lang=selected_lang,
        )
    if ctx.party_status == PartyStatus.BLOCKED and config.block_blocked_party:
        return _blocked(
            5,
            "dispute_or_account_block",
            "PARTY_BLOCKED",
            "Party account is blocked",
            channel=selected_channel,
            lang=selected_lang,
        )
    if ctx.party_status == PartyStatus.INACTIVE and config.block_inactive_party:
        return _blocked(
            5,
            "dispute_or_account_block",
            "PARTY_INACTIVE",
            "Party account is inactive",
            channel=selected_channel,
            lang=selected_lang,
        )
    trace.append(
        StepTrace(
            step_no=5,
            check_name="dispute_or_account_block",
            passed=True,
            outcome="continue",
            detail="Account active and no disputed balance hold",
        )
    )

    # Step 6: Within allowed date/time and frequency?
    if ctx.reminders_last_30_days >= config.max_reminders_per_30_days:
        return _blocked(
            6,
            "allowed_time_and_frequency",
            "FREQUENCY_CAP_REACHED",
            (
                f"Sent {ctx.reminders_last_30_days} reminders in last 30 days "
                f"(cap {config.max_reminders_per_30_days})"
            ),
            channel=selected_channel,
            lang=selected_lang,
        )

    if config.cooldown_days > 0 and ctx.last_reminder_sent_at_utc is not None:
        cooldown_until_utc = ctx.last_reminder_sent_at_utc + timedelta(days=config.cooldown_days)
        eval_utc = ctx.eval_dt_local.astimezone(UTC)
        if eval_utc < cooldown_until_utc:
            next_slot = _next_valid_window_utc(
                config, cooldown_until_utc.astimezone(ctx.eval_dt_local.tzinfo), ctx.holidays
            )
            trace.append(
                StepTrace(
                    step_no=6,
                    check_name="allowed_time_and_frequency",
                    passed=False,
                    outcome="scheduled",
                    detail=f"Cooldown active until {cooldown_until_utc.isoformat()}",
                )
            )
            return EvaluationResult(
                decision=PolicyDecisionType.SCHEDULED,
                reasons=["COOLDOWN_ACTIVE"],
                stage=ctx.stage,
                selected_channel=selected_channel,
                language=selected_lang,
                scheduled_for=next_slot,
                idempotency_key=idem_key,
                step_trace=trace,
            )

    wd = _WEEKDAY_CODES[local_date.weekday()]
    timing_reasons: list[str] = []
    if wd in config.weekly_off_days:
        timing_reasons.append("WEEKLY_OFF_DAY")
    elif wd not in config.allowed_days:
        timing_reasons.append("DISALLOWED_WEEKDAY")
    if config.respect_holidays and is_date_holiday(local_date, list(ctx.holidays)):
        timing_reasons.append("PUBLIC_HOLIDAY")

    local_t = ctx.eval_dt_local.time().replace(second=0, microsecond=0)
    if _in_time_range(
        local_t, _parse_hhmm(config.quiet_hours_start), _parse_hhmm(config.quiet_hours_end)
    ):
        timing_reasons.append("QUIET_HOURS")
    elif not _in_time_range(
        local_t, _parse_hhmm(config.send_window_start), _parse_hhmm(config.send_window_end)
    ):
        timing_reasons.append("OUTSIDE_SEND_WINDOW")

    if timing_reasons:
        next_slot = _next_valid_window_utc(config, ctx.eval_dt_local, ctx.holidays)
        trace.append(
            StepTrace(
                step_no=6,
                check_name="allowed_time_and_frequency",
                passed=False,
                outcome="scheduled",
                detail=(
                    f"Deferred due to {', '.join(timing_reasons)}; "
                    f"next window {next_slot.isoformat()}"
                ),
            )
        )
        return EvaluationResult(
            decision=PolicyDecisionType.SCHEDULED,
            reasons=timing_reasons,
            stage=ctx.stage,
            selected_channel=selected_channel,
            language=selected_lang,
            scheduled_for=next_slot,
            idempotency_key=idem_key,
            step_trace=trace,
        )

    trace.append(
        StepTrace(
            step_no=6,
            check_name="allowed_time_and_frequency",
            passed=True,
            outcome="continue",
            detail="Within permitted calendar window and frequency limits",
        )
    )

    # Step 7: Policy requires approval?
    approval_reasons: list[str] = []
    if (
        config.auto_send_max_amount_npr > _ZERO
        and ctx.outstanding_amount >= config.auto_send_max_amount_npr
    ):
        approval_reasons.append("HIGH_VALUE_THRESHOLD")
    if ctx.days_overdue is not None and ctx.days_overdue >= config.require_approval_age_days:
        approval_reasons.append("OVERDUE_AGE_THRESHOLD")
    if ctx.party_is_sensitive and config.require_approval_for_sensitive:
        approval_reasons.append("SENSITIVE_ACCOUNT")
    if config.approval_segments and seg in {s.strip().lower() for s in config.approval_segments}:
        approval_reasons.append("SEGMENT_APPROVAL_RULE")
    if ctx.stage in config.require_approval_stages:
        approval_reasons.append("ESCALATION_STAGE_APPROVAL")

    if approval_reasons:
        trace.append(
            StepTrace(
                step_no=7,
                check_name="approval_rules",
                passed=False,
                outcome="approval_required",
                detail=f"Approval required: {', '.join(approval_reasons)}",
            )
        )
        return EvaluationResult(
            decision=PolicyDecisionType.APPROVAL_REQUIRED,
            reasons=approval_reasons,
            stage=ctx.stage,
            selected_channel=selected_channel,
            language=selected_lang,
            scheduled_for=ctx.eval_dt_local.astimezone(UTC),
            idempotency_key=idem_key,
            step_trace=trace,
        )

    trace.append(
        StepTrace(
            step_no=7,
            check_name="approval_rules",
            passed=True,
            outcome="continue",
            detail="No manual approval triggers matched",
        )
    )

    # Step 8: Duplicate / idempotency check passes?
    if idem_key in ctx.existing_idempotency_keys:
        return _blocked(
            8,
            "duplicate_idempotency_check",
            "DUPLICATE_IDEMPOTENCY",
            f"Notification already queued/sent for idempotency key {idem_key[:12]}...",
            channel=selected_channel,
            lang=selected_lang,
        )

    trace.append(
        StepTrace(
            step_no=8,
            check_name="duplicate_idempotency_check",
            passed=True,
            outcome="eligible",
            detail="Idempotency check clear; eligible to send automatically",
        )
    )
    return EvaluationResult(
        decision=PolicyDecisionType.ELIGIBLE,
        reasons=["POLICY_ELIGIBLE"],
        stage=ctx.stage,
        selected_channel=selected_channel,
        language=selected_lang,
        scheduled_for=ctx.eval_dt_local.astimezone(UTC),
        idempotency_key=idem_key,
        step_trace=trace,
    )


@dataclass(frozen=True)
class EvaluatedCandidateItem:
    ctx: CandidateContext
    result: EvaluationResult


def _highest_priority_stage(stages: list[ReminderStage]) -> ReminderStage | None:
    order = {
        ReminderStage.FINAL_NOTICE: 5,
        ReminderStage.OVERDUE_2: 4,
        ReminderStage.OVERDUE_1: 3,
        ReminderStage.DUE_TODAY: 2,
        ReminderStage.PRE_DUE: 1,
    }
    if not stages:
        return None
    return max(stages, key=lambda s: order.get(s, 0))


def _gather_company_candidates(
    db: Session,
    *,
    company_id: int,
    config: PolicyRuleConfig,
    as_of_utc: datetime,
    party_id_filter: int | None = None,
    limit: int | None = None,
) -> tuple[str, datetime, list[CandidateContext]]:
    company = db.execute(select(Company).where(Company.id == company_id)).scalar_one()
    tz = ZoneInfo(company.timezone or "Asia/Kathmandu")
    eval_dt_local = (
        as_of_utc.replace(tzinfo=UTC) if as_of_utc.tzinfo is None else as_of_utc
    ).astimezone(tz)
    local_date = eval_dt_local.date()

    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one_or_none()
    if setting is not None:
        freshness = evaluate_freshness(
            company_id=company_id,
            timezone_name=company.timezone,
            expected_sync_time=setting.expected_sync_time,
            stale_after_hours=config.stale_after_hours,
            last_successful_import_at=setting.last_successful_import_at,
            last_agent_heartbeat_at=setting.last_agent_heartbeat_at,
            now_utc=eval_dt_local.astimezone(UTC),
        )
        is_stale = freshness.is_stale
    else:
        is_stale = True

    holidays = tuple(list_holidays(db, company_id=company_id))
    buckets = parse_ageing_buckets(config.ageing_buckets)

    party_stmt = select(Party).where(
        Party.company_id == company_id, Party.merged_into_party_id.is_(None)
    )
    if party_id_filter is not None:
        party_stmt = party_stmt.where(Party.id == party_id_filter)
    party_stmt = party_stmt.order_by(Party.busy_party_code.asc())
    if limit is not None and party_id_filter is None:
        party_stmt = party_stmt.limit(limit)
    parties = list(db.execute(party_stmt).scalars().all())
    if not parties:
        return company.timezone, eval_dt_local, []

    party_ids = [p.id for p in parties]

    invoices_by_party: dict[int, list[Invoice]] = {pid: [] for pid in party_ids}
    for inv in (
        db.execute(
            select(Invoice).where(
                Invoice.company_id == company_id,
                Invoice.party_id.in_(party_ids),
                Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
            )
        )
        .scalars()
        .all()
    ):
        invoices_by_party[inv.party_id].append(inv)

    contacts_by_party: dict[int, list[ContactCandidate]] = {pid: [] for pid in party_ids}
    for c in (
        db.execute(
            select(PartyContact)
            .where(PartyContact.company_id == company_id, PartyContact.party_id.in_(party_ids))
            .order_by(PartyContact.is_primary.desc(), PartyContact.id.asc())
        )
        .scalars()
        .all()
    ):
        contacts_by_party[c.party_id].append(
            ContactCandidate(
                phone_e164=c.phone_e164,
                is_mobile_valid=c.is_mobile_valid,
                is_landline=c.is_landline,
                email=c.email,
                preferred_channel=c.preferred_channel,
                preferred_language=c.preferred_language,
                consent_status=c.consent_status,
                opted_out=c.opted_out,
            )
        )

    dnc_party_ids = set(
        db.execute(
            select(DoNotContact.party_id).where(
                DoNotContact.company_id == company_id,
                DoNotContact.party_id.in_(party_ids),
                DoNotContact.active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    # Open party/payment/adjustment conflicts
    open_exceptions = (
        db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
                ExceptionRecord.exception_type.in_(
                    [
                        ExceptionType.AMBIGUOUS_PARTY,
                        ExceptionType.DUPLICATE_PARTY,
                        ExceptionType.UNMATCHED_PAYMENT,
                        ExceptionType.IMPORT_ERROR,
                    ]
                ),
            )
        )
        .scalars()
        .all()
    )
    ambiguous_party_ids: set[int] = set()
    ambiguous_payment_ids: set[int] = set()
    for exc in open_exceptions:
        if exc.linked_entity_type == "party" and exc.linked_entity_id.isdigit():
            ambiguous_party_ids.add(int(exc.linked_entity_id))
        elif exc.linked_entity_type == "payment" and exc.linked_entity_id.isdigit():
            ambiguous_payment_ids.add(int(exc.linked_entity_id))

    for pay in (
        db.execute(
            select(Payment).where(
                Payment.company_id == company_id,
                Payment.party_id.in_(party_ids),
                Payment.status.in_([PaymentStatus.AMBIGUOUS, PaymentStatus.UNMATCHED]),
                Payment.is_advance.is_(False),
            )
        )
        .scalars()
        .all()
    ):
        if pay.party_id is not None:
            ambiguous_party_ids.add(pay.party_id)

    for adj in (
        db.execute(
            select(Adjustment).where(
                Adjustment.company_id == company_id,
                Adjustment.party_id.in_(party_ids),
                Adjustment.status == AdjustmentStatus.UNLINKED,
            )
        )
        .scalars()
        .all()
    ):
        ambiguous_party_ids.add(adj.party_id)

    # Notification history in past 30 days & idempotency keys
    cutoff_30d = eval_dt_local.astimezone(UTC) - timedelta(days=30)
    recent_notifs = (
        db.execute(
            select(Notification).where(
                Notification.company_id == company_id,
                Notification.party_id.in_(party_ids),
                Notification.scheduled_at >= cutoff_30d,
                Notification.status.in_(
                    [
                        NotificationStatus.QUEUED,
                        NotificationStatus.AWAITING_APPROVAL,
                        NotificationStatus.APPROVED,
                        NotificationStatus.SENDING,
                        NotificationStatus.SENT,
                        NotificationStatus.DELIVERED,
                    ]
                ),
            )
        )
        .scalars()
        .all()
    )
    notif_counts: dict[int, int] = {}
    last_sent_map: dict[int, datetime] = {}
    existing_keys_by_party: dict[int, set[str]] = {}
    for n in recent_notifs:
        notif_counts[n.party_id] = notif_counts.get(n.party_id, 0) + 1
        existing_keys_by_party.setdefault(n.party_id, set()).add(n.idempotency_key)
        ts = n.scheduled_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        if n.party_id not in last_sent_map or ts > last_sent_map[n.party_id]:
            last_sent_map[n.party_id] = ts

    contexts: list[CandidateContext] = []
    for p in parties:
        p_invs = invoices_by_party.get(p.id, [])
        if not p_invs:
            continue

        has_conflict = p.id in ambiguous_party_ids
        conflict_msg = (
            "Party has unresolved duplicate-party, unmatched receipt, or unlinked adjustment"
            if has_conflict
            else None
        )

        due_evals = [
            evaluate_invoice_due_state(
                invoice_id=inv.id,
                party_id=p.id,
                invoice_number=inv.invoice_number,
                due_date=inv.due_date,
                due_date_missing=inv.due_date_missing,
                outstanding_amount=inv.outstanding_amount,
                as_of_date=local_date,
                buckets=buckets,
                pre_due_days=config.pre_due_days,
                overdue_2_min_days=config.overdue_2_min_days,
                final_notice_min_days=config.final_notice_min_days,
            )
            for inv in p_invs
        ]

        if config.consolidate_per_party:
            active_evals = [e for e in due_evals if e.outstanding_amount > _ZERO]
            if not active_evals:
                continue
            inv_by_id = {inv.id: inv for inv in p_invs}
            non_blocked_evals = [
                e
                for e in active_evals
                if not (e.due_date_missing and config.block_missing_due_date)
                and not (inv_by_id[e.invoice_id].is_disputed and config.block_disputed)
            ]
            disputed_only = all(
                inv.is_disputed for inv in p_invs if inv.outstanding_amount > _ZERO
            )
            missing_due_only = all(e.due_date_missing for e in active_evals)
            evals_for_calc = non_blocked_evals or active_evals
            stages = [e.suggested_stage for e in evals_for_calc if e.suggested_stage is not None]
            chosen_stage = _highest_priority_stage(stages)
            max_overdue = max(
                (e.days_overdue for e in evals_for_calc if e.days_overdue is not None),
                default=None,
            )
            min_until = min(
                (e.days_until_due for e in evals_for_calc if e.days_until_due is not None),
                default=None,
            )
            worst_eval = max(
                evals_for_calc,
                key=lambda e: e.days_overdue if e.days_overdue is not None else -1,
            )
            total_out = sum((e.outstanding_amount for e in evals_for_calc), start=_ZERO)

            contexts.append(
                CandidateContext(
                    company_id=company_id,
                    timezone=company.timezone,
                    eval_dt_local=eval_dt_local,
                    is_data_stale=is_stale,
                    party_id=p.id,
                    party_code=p.busy_party_code,
                    party_name=p.display_name,
                    party_status=p.status,
                    party_segment=p.segment,
                    party_is_sensitive=p.is_sensitive,
                    party_dnc_active=p.id in dnc_party_ids,
                    has_unconfident_match=has_conflict,
                    unconfident_match_detail=conflict_msg,
                    invoice_id=worst_eval.invoice_id,
                    invoice_refs=tuple(e.invoice_number for e in evals_for_calc),
                    outstanding_amount=total_out,
                    days_until_due=min_until,
                    days_overdue=max_overdue,
                    aging_bucket=worst_eval.aging_bucket,
                    due_date_missing=missing_due_only,
                    is_disputed=disputed_only,
                    stage=chosen_stage,
                    contacts=tuple(contacts_by_party.get(p.id, [])),
                    holidays=holidays,
                    reminders_last_30_days=notif_counts.get(p.id, 0),
                    last_reminder_sent_at_utc=last_sent_map.get(p.id),
                    existing_idempotency_keys=frozenset(
                        existing_keys_by_party.get(p.id, set())
                    ),
                )
            )
        else:
            for inv, ev in zip(p_invs, due_evals, strict=True):
                contexts.append(
                    CandidateContext(
                        company_id=company_id,
                        timezone=company.timezone,
                        eval_dt_local=eval_dt_local,
                        is_data_stale=is_stale,
                        party_id=p.id,
                        party_code=p.busy_party_code,
                        party_name=p.display_name,
                        party_status=p.status,
                        party_segment=p.segment,
                        party_is_sensitive=p.is_sensitive,
                        party_dnc_active=p.id in dnc_party_ids,
                        has_unconfident_match=has_conflict,
                        unconfident_match_detail=conflict_msg,
                        invoice_id=inv.id,
                        invoice_refs=(inv.invoice_number,),
                        outstanding_amount=inv.outstanding_amount,
                        days_until_due=ev.days_until_due,
                        days_overdue=ev.days_overdue,
                        aging_bucket=ev.aging_bucket,
                        due_date_missing=ev.due_date_missing,
                        is_disputed=inv.is_disputed,
                        stage=ev.suggested_stage,
                        contacts=tuple(contacts_by_party.get(p.id, [])),
                        holidays=holidays,
                        reminders_last_30_days=notif_counts.get(p.id, 0),
                        last_reminder_sent_at_utc=last_sent_map.get(p.id),
                        existing_idempotency_keys=frozenset(
                            existing_keys_by_party.get(p.id, set())
                        ),
                    )
                )

    return company.timezone, eval_dt_local, contexts


def simulate_company_policies(
    db: Session,
    *,
    company_id: int,
    as_of_datetime: datetime | None = None,
    party_id: int | None = None,
    policy_version: int | None = None,
    draft_rule_config: PolicyRuleConfig | None = None,
    limit: int = 50,
) -> tuple[str, datetime, int, list[EvaluatedCandidateItem]]:
    """Simulate policy decisions in dry-run mode (writes zero Notification or Decision rows)."""
    policy_obj = (
        get_policy_by_version(db, company_id=company_id, version=policy_version)
        if policy_version is not None
        else get_active_policy(db, company_id=company_id)
    )
    config = draft_rule_config or parse_policy_config(policy_obj)
    as_of_utc = as_of_datetime or datetime.now(UTC)
    if as_of_utc.tzinfo is None:
        as_of_utc = as_of_utc.replace(tzinfo=UTC)

    tz_name, eval_dt_local, contexts = _gather_company_candidates(
        db,
        company_id=company_id,
        config=config,
        as_of_utc=as_of_utc,
        party_id_filter=party_id,
        limit=limit,
    )
    evaluated = [
        EvaluatedCandidateItem(
            ctx=ctx,
            result=evaluate_policy_candidate(
                config=config, policy_version=policy_obj.version, ctx=ctx
            ),
        )
        for ctx in contexts
    ]
    return tz_name, eval_dt_local, policy_obj.version, evaluated


def evaluate_and_record_company_policies(
    db: Session,
    *,
    company_id: int,
    as_of_utc: datetime | None = None,
    actor_user_id: int | None = None,
    actor_role: str = "system",
) -> dict[str, int]:
    """Evaluate active company policy across due accounts and persist PolicyDecision snapshots."""
    policy_obj = get_active_policy(db, company_id=company_id)
    config = parse_policy_config(policy_obj)
    now_utc = as_of_utc or datetime.now(UTC)

    _, eval_dt_local, contexts = _gather_company_candidates(
        db,
        company_id=company_id,
        config=config,
        as_of_utc=now_utc,
        party_id_filter=None,
        limit=None,
    )

    counts = {
        "policy_version": policy_obj.version,
        "evaluated_count": 0,
        "eligible_count": 0,
        "approval_required_count": 0,
        "scheduled_count": 0,
        "blocked_count": 0,
    }

    for ctx in contexts:
        res = evaluate_policy_candidate(
            config=config, policy_version=policy_obj.version, ctx=ctx
        )
        if res.stage is None:
            # No reminder stage applies (e.g. far-future or missing due date)
            if not ctx.due_date_missing:
                continue
            record_stage = ReminderStage.OVERDUE_1
        else:
            record_stage = res.stage

        snapshot: dict[str, Any] = {
            "party_code": ctx.party_code,
            "party_name": ctx.party_name,
            "invoice_refs": list(ctx.invoice_refs),
            "outstanding_amount": f"{ctx.outstanding_amount:.2f}",
            "days_until_due": ctx.days_until_due,
            "days_overdue": ctx.days_overdue,
            "aging_bucket": ctx.aging_bucket,
            "is_data_stale": ctx.is_data_stale,
            "selected_channel": res.selected_channel.value if res.selected_channel else None,
            "language": res.language.value,
            "idempotency_key": res.idempotency_key,
            "eval_dt_local": eval_dt_local.isoformat(),
        }
        db.add(
            PolicyDecision(
                company_id=company_id,
                policy_id=policy_obj.id,
                policy_version=policy_obj.version,
                party_id=ctx.party_id,
                invoice_id=ctx.invoice_id,
                stage=record_stage,
                decision=res.decision,
                reasons_json=res.reasons,
                input_snapshot_json=snapshot,
                evaluated_at=now_utc,
            )
        )
        counts["evaluated_count"] += 1
        if res.decision == PolicyDecisionType.ELIGIBLE:
            counts["eligible_count"] += 1
        elif res.decision == PolicyDecisionType.APPROVAL_REQUIRED:
            counts["approval_required_count"] += 1
        elif res.decision == PolicyDecisionType.SCHEDULED:
            counts["scheduled_count"] += 1
        else:
            counts["blocked_count"] += 1

    # Record SystemJob execution status
    sys_job = db.execute(
        select(SystemJob).where(
            SystemJob.company_id == company_id,
            SystemJob.job_type == "daily_policy_evaluation",
        )
    ).scalar_one_or_none()
    if sys_job is None:
        sys_job = SystemJob(
            company_id=company_id,
            job_type="daily_policy_evaluation",
            schedule="30 2 * * *",
            run_status=SystemJobStatus.SUCCEEDED,
            last_run_at=now_utc,
        )
        db.add(sys_job)
    else:
        sys_job.run_status = SystemJobStatus.SUCCEEDED
        sys_job.last_run_at = now_utc
        sys_job.last_error = None

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="policy.evaluated_batch",
        entity_type="policy",
        entity_id=policy_obj.id,
        after=counts,
    )
    db.commit()
    return counts
