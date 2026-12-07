"""Notification orchestrator: consolidation, queue, retries, SKIP LOCKED, & webhooks."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.ai_assistant.drafts import LLMAdapter, generate_grounded_draft
from services.imports.freshness import refresh_company_freshness
from services.messaging.adapters import (
    ChannelAdapter,
    ProviderSendRequest,
    get_company_webhook_secret,
    normalize_provider_status,
    resolve_channel_adapter,
    verify_webhook_signature,
)
from services.messaging.templates import render_template_text, select_approved_template
from services.policy.evaluator import (
    CandidateContext,
    _gather_company_candidates,
    evaluate_policy_candidate,
)
from services.policy.manager import get_active_policy, parse_policy_config
from shared.config import get_settings
from shared.db.models.core import Company, SystemSetting
from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    ConsentStatus,
    DeliveryEventStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    NotificationStatus,
    PartyStatus,
    PolicyDecisionType,
    ReminderStage,
    SendMode,
)
from shared.db.models.notifications import (
    ApprovalTask,
    DeliveryEvent,
    ExceptionRecord,
    Notification,
    PolicyDecision,
)
from shared.db.models.receivables import DoNotContact, Invoice, Party, PartyContact
from shared.schemas.messaging import (
    EnqueueNotificationsResponse,
    GroundedFacts,
    ProcessQueueResponse,
    WebhookEventPayload,
    WebhookProcessResponse,
)
from shared.schemas.policy import PolicyRuleConfig
from shared.security.audit import AuditService

_PRIORITY_BY_STAGE: dict[ReminderStage, int] = {
    ReminderStage.FINAL_NOTICE: 10,
    ReminderStage.OVERDUE_2: 30,
    ReminderStage.OVERDUE_1: 40,
    ReminderStage.DUE_TODAY: 50,
    ReminderStage.PRE_DUE: 70,
}


class ChannelRateLimiter:
    """Thread-safe 60-second sliding-window rate limiter per (company_id, channel)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple[int, str], deque[float]] = defaultdict(deque)

    def allow(self, *, company_id: int, channel: ChannelType, limit_per_minute: int) -> bool:
        if limit_per_minute <= 0:
            return False
        now = time.monotonic()
        cutoff = now - 60.0
        key = (company_id, channel.value)
        with self._lock:
            dq = self._events[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit_per_minute:
                return False
            dq.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


_DEFAULT_RATE_LIMITER = ChannelRateLimiter()


def get_effective_send_mode(sys_setting: SystemSetting | None) -> SendMode:
    """Compute fail-closed effective send mode from global env and company setting."""
    settings = get_settings()
    global_mode = SendMode(settings.send_mode)
    company_mode = sys_setting.send_mode if sys_setting is not None else SendMode.DRY_RUN
    if global_mode == SendMode.DRY_RUN or company_mode == SendMode.DRY_RUN:
        return SendMode.DRY_RUN
    if (
        global_mode == SendMode.SANDBOX
        or company_mode == SendMode.SANDBOX
        or sys_setting is None
        or not sys_setting.go_live_approved
    ):
        return SendMode.SANDBOX
    return SendMode.LIVE


def _channel_rate_limit(channel: ChannelType) -> int:
    settings = get_settings()
    if channel == ChannelType.WHATSAPP:
        return settings.whatsapp_rate_per_minute
    if channel == ChannelType.SMS:
        return settings.sms_rate_per_minute
    if channel == ChannelType.EMAIL:
        return settings.email_rate_per_minute
    return 60


def _pick_contact_for_channel(
    db: Session,
    *,
    party_id: int,
    channel: ChannelType,
) -> tuple[PartyContact, str] | None:
    contacts = list(
        db.execute(
            select(PartyContact)
            .where(
                PartyContact.party_id == party_id,
                PartyContact.opted_out.is_(False),
                PartyContact.consent_status == ConsentStatus.GRANTED,
            )
            .order_by(PartyContact.is_primary.desc(), PartyContact.id.asc())
        )
        .scalars()
        .all()
    )
    if channel in {ChannelType.WHATSAPP, ChannelType.SMS}:
        # Prefer contact whose preferred_channel matches, else any valid non-landline mobile
        preferred = [
            c
            for c in contacts
            if c.phone_e164
            and c.is_mobile_valid
            and not c.is_landline
            and c.preferred_channel == channel
        ]
        fallback = [c for c in contacts if c.phone_e164 and c.is_mobile_valid and not c.is_landline]
        matches = preferred or fallback
        chosen = matches[0] if matches else None
        if chosen is not None and chosen.phone_e164:
            return chosen, chosen.phone_e164
        return None
    if channel == ChannelType.EMAIL:
        preferred = [
            c
            for c in contacts
            if c.email
            and "@" in c.email
            and "." in c.email.split("@")[-1]
            and c.preferred_channel == ChannelType.EMAIL
        ]
        fallback = [
            c
            for c in contacts
            if c.email and "@" in c.email and "." in c.email.split("@")[-1]
        ]
        matches = preferred or fallback
        chosen = matches[0] if matches else None
        if chosen is not None and chosen.email:
            return chosen, chosen.email
        return None
    return None


def _resolve_due_date_for_context(
    db: Session,
    *,
    company_id: int,
    ctx: CandidateContext,
    eval_local_date: date,
) -> date:
    if ctx.invoice_refs:
        invs = list(
            db.execute(
                select(Invoice).where(
                    Invoice.company_id == company_id,
                    Invoice.party_id == ctx.party_id,
                    Invoice.invoice_number.in_(list(ctx.invoice_refs)),
                )
            )
            .scalars()
            .all()
        )
        due_dates = [inv.due_date for inv in invs if inv.due_date is not None]
        if due_dates:
            return min(due_dates)
    if ctx.days_overdue is not None:
        return eval_local_date - timedelta(days=ctx.days_overdue)
    if ctx.days_until_due is not None:
        return eval_local_date + timedelta(days=ctx.days_until_due)
    return eval_local_date


def enqueue_notifications_from_policy(
    db: Session,
    *,
    company_id: int,
    as_of_utc: datetime | None = None,
    use_ai_drafts: bool = True,
    ai_adapter: LLMAdapter | None = None,
    actor_user_id: int | None = None,
    actor_role: str = "system",
) -> EnqueueNotificationsResponse:
    """Evaluate active policy and idempotently enqueue consolidated/per-invoice notifications."""
    now_utc = as_of_utc or datetime.now(UTC)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)

    company = db.execute(select(Company).where(Company.id == company_id)).scalar_one()
    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one_or_none()
    policy_obj = get_active_policy(db, company_id=company_id)
    config = parse_policy_config(policy_obj)

    _, eval_dt_local, contexts = _gather_company_candidates(
        db,
        company_id=company_id,
        config=config,
        as_of_utc=now_utc,
        party_id_filter=None,
        limit=None,
    )

    evaluated_count = 0
    queued_count = 0
    approval_count = 0
    skipped_dup_count = 0
    consolidated_parties: set[int] = set()
    company_ai_enabled = bool(sys_setting and sys_setting.ai_drafts_enabled)

    for ctx in contexts:
        res = evaluate_policy_candidate(config=config, policy_version=policy_obj.version, ctx=ctx)
        if res.stage is None:
            continue

        evaluated_count += 1
        snapshot = {
            "party_code": ctx.party_code,
            "party_name": ctx.party_name,
            "invoice_refs": list(ctx.invoice_refs),
            "outstanding_amount": f"{ctx.outstanding_amount:.2f}",
            "selected_channel": res.selected_channel.value if res.selected_channel else None,
            "language": res.language.value,
            "idempotency_key": res.idempotency_key,
            "eval_dt_local": eval_dt_local.isoformat(),
        }
        decision_row = PolicyDecision(
            company_id=company_id,
            policy_id=policy_obj.id,
            policy_version=policy_obj.version,
            party_id=ctx.party_id,
            invoice_id=ctx.invoice_id,
            stage=res.stage,
            decision=res.decision,
            reasons_json=res.reasons,
            input_snapshot_json=snapshot,
            evaluated_at=now_utc,
        )
        db.add(decision_row)
        db.flush()

        if res.decision not in {
            PolicyDecisionType.ELIGIBLE,
            PolicyDecisionType.APPROVAL_REQUIRED,
        }:
            continue
        if res.selected_channel is None or res.selected_channel == ChannelType.NONE:
            continue

        # Duplicate / idempotency guard
        existing_notif = db.execute(
            select(Notification).where(
                Notification.company_id == company_id,
                Notification.idempotency_key == res.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing_notif is not None:
            skipped_dup_count += 1
            continue

        contact_pick = _pick_contact_for_channel(
            db, party_id=ctx.party_id, channel=res.selected_channel
        )
        if contact_pick is None:
            continue
        contact_obj, _ = contact_pick

        due_date_val = _resolve_due_date_for_context(
            db, company_id=company_id, ctx=ctx, eval_local_date=eval_dt_local.date()
        )
        tone = config.tone_by_stage.get(res.stage.value, "polite_clear")
        facts = GroundedFacts(
            company_name=company.name,
            customer_name=ctx.party_name,
            amount_npr=ctx.outstanding_amount,
            currency=company.currency,
            invoice_refs=list(ctx.invoice_refs),
            due_date=due_date_val,
            stage=res.stage,
            language=res.language,
            tone=tone,
        )
        template = select_approved_template(
            db,
            company_id=company_id,
            channel=res.selected_channel,
            language=res.language,
            stage=res.stage,
        )
        rendered_subject, rendered_fallback = render_template_text(template, facts)
        draft_outcome = generate_grounded_draft(
            facts=facts,
            fallback_text=rendered_fallback,
            company_ai_enabled=company_ai_enabled,
            request_ai=use_ai_drafts,
            adapter=ai_adapter,
        )

        is_consolidated = config.consolidate_per_party and len(ctx.invoice_refs) > 1
        if is_consolidated:
            consolidated_parties.add(ctx.party_id)

        notif_status = (
            NotificationStatus.AWAITING_APPROVAL
            if res.decision == PolicyDecisionType.APPROVAL_REQUIRED
            else NotificationStatus.QUEUED
        )
        notif = Notification(
            company_id=company_id,
            party_id=ctx.party_id,
            contact_id=contact_obj.id,
            policy_decision_id=decision_row.id,
            invoice_refs_json=list(ctx.invoice_refs),
            channel=res.selected_channel,
            stage=res.stage,
            language=res.language,
            subject_snapshot=rendered_subject,
            content_snapshot=draft_outcome.rendered_text,
            amount_npr_snapshot=ctx.outstanding_amount,
            due_date_snapshot=due_date_val,
            template_id=template.id,
            ai_used=draft_outcome.ai_used,
            idempotency_key=res.idempotency_key,
            priority=_PRIORITY_BY_STAGE.get(res.stage, 50),
            scheduled_at=res.scheduled_for or now_utc,
            status=notif_status,
            is_consolidated=is_consolidated,
        )
        db.add(notif)
        db.flush()

        if notif_status == NotificationStatus.AWAITING_APPROVAL:
            db.add(
                ApprovalTask(
                    company_id=company_id,
                    notification_id=notif.id,
                    trigger_reason=", ".join(res.reasons),
                    decision=ApprovalDecision.PENDING,
                    expires_at=now_utc + timedelta(hours=48),
                )
            )
            approval_count += 1
        else:
            queued_count += 1

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="notifications.enqueued_batch",
        entity_type="company",
        entity_id=company_id,
        after={
            "policy_version": policy_obj.version,
            "queued": queued_count,
            "awaiting_approval": approval_count,
            "skipped_duplicate": skipped_dup_count,
            "consolidated_parties": len(consolidated_parties),
        },
    )
    db.commit()
    return EnqueueNotificationsResponse(
        company_id=company_id,
        policy_version=policy_obj.version,
        evaluated_count=evaluated_count,
        enqueued_queued_count=queued_count,
        enqueued_approval_count=approval_count,
        skipped_duplicate_count=skipped_dup_count,
        consolidated_parties_count=len(consolidated_parties),
    )


def _create_channel_failure_exception(
    db: Session,
    *,
    company_id: int,
    notification_id: int,
    details: str,
) -> None:
    existing = db.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company_id,
            ExceptionRecord.exception_type == ExceptionType.CHANNEL_FAILURE,
            ExceptionRecord.linked_entity_type == "notification",
            ExceptionRecord.linked_entity_id == str(notification_id),
            ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            ExceptionRecord(
                company_id=company_id,
                exception_type=ExceptionType.CHANNEL_FAILURE,
                linked_entity_type="notification",
                linked_entity_id=str(notification_id),
                severity=ExceptionSeverity.HIGH,
                status=ExceptionStatus.OPEN,
                details=details[:1000],
            )
        )


def recover_stale_sending_locks(
    db: Session,
    *,
    company_id: int,
    now_utc: datetime | None = None,
    stale_after_seconds: int | None = None,
) -> int:
    """Safely recover notifications stuck in SENDING after worker crash without double-sending."""
    settings = get_settings()
    now = now_utc or datetime.now(UTC)
    threshold_secs = (
        stale_after_seconds
        if stale_after_seconds is not None
        else settings.lock_stale_after_seconds
    )
    cutoff = now - timedelta(seconds=threshold_secs)
    stuck = list(
        db.execute(
            select(Notification).where(
                Notification.company_id == company_id,
                Notification.status == NotificationStatus.SENDING,
                Notification.locked_at.is_not(None),
                Notification.locked_at <= cutoff,
            )
        )
        .scalars()
        .all()
    )
    recovered = 0
    for notif in stuck:
        prior_success = db.execute(
            select(DeliveryEvent)
            .where(
                DeliveryEvent.company_id == company_id,
                DeliveryEvent.notification_id == notif.id,
                DeliveryEvent.event_status.in_(
                    [
                        DeliveryEventStatus.ACCEPTED,
                        DeliveryEventStatus.SENT,
                        DeliveryEventStatus.DELIVERED,
                    ]
                ),
            )
            .order_by(DeliveryEvent.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if prior_success is not None:
            notif.status = (
                NotificationStatus.DELIVERED
                if prior_success.event_status == DeliveryEventStatus.DELIVERED
                else NotificationStatus.SENT
            )
            notif.delivery_status = prior_success.event_status
            notif.provider_name = prior_success.provider_name
            notif.provider_reference = prior_success.provider_reference
            notif.sent_at = notif.sent_at or prior_success.occurred_at
            notif.locked_by = None
            notif.locked_at = None
            recovered += 1
            continue

        notif.retry_count += 1
        notif.locked_by = None
        notif.locked_at = None
        if notif.retry_count >= settings.max_send_retries:
            reason_msg = "Worker lock expired before provider confirmation; dead-lettered"
            notif.status = NotificationStatus.DEAD_LETTER
            notif.failure_reason = reason_msg
            _create_channel_failure_exception(
                db,
                company_id=company_id,
                notification_id=notif.id,
                details=reason_msg,
            )
        else:
            notif.status = NotificationStatus.QUEUED
            notif.next_retry_at = now
            notif.failure_reason = "Recovered stale worker lock for safe retry"
        recovered += 1
    db.flush()
    return recovered


def _double_check_send_time(
    db: Session,
    *,
    company_id: int,
    notif: Notification,
    config: PolicyRuleConfig,
    now_utc: datetime,
) -> tuple[bool, str | None, PartyContact | None]:
    """PDF §13 send-time guard: verify freshness, DNC, opt-out, party & invoice state."""
    freshness = refresh_company_freshness(db, company_id=company_id, now_utc=now_utc)
    if freshness.is_stale and config.pause_on_stale_data:
        return False, "STALE_DATA_AT_SEND", None

    party = db.execute(
        select(Party).where(Party.id == notif.party_id, Party.company_id == company_id)
    ).scalar_one_or_none()
    if party is None:
        return False, "PARTY_NOT_FOUND", None
    if config.block_blocked_party and party.status == PartyStatus.BLOCKED:
        return False, "PARTY_BLOCKED_AT_SEND", None
    if config.block_inactive_party and party.status == PartyStatus.INACTIVE:
        return False, "PARTY_INACTIVE_AT_SEND", None

    dnc = db.execute(
        select(DoNotContact).where(
            DoNotContact.company_id == company_id,
            DoNotContact.party_id == notif.party_id,
            DoNotContact.active.is_(True),
        )
    ).scalar_one_or_none()
    if dnc is not None and config.block_dnc:
        return False, "PARTY_DO_NOT_CONTACT_AT_SEND", None

    contact = db.execute(
        select(PartyContact).where(
            PartyContact.id == notif.contact_id,
            PartyContact.party_id == notif.party_id,
        )
    ).scalar_one_or_none()
    if contact is None:
        return False, "CONTACT_MISSING_AT_SEND", None
    if config.block_opted_out and (
        contact.opted_out or contact.consent_status == ConsentStatus.REVOKED
    ):
        return False, "CONTACT_OPTED_OUT_AT_SEND", None
    if contact.consent_status != ConsentStatus.GRANTED:
        return False, "CONTACT_NO_CONSENT_AT_SEND", None

    if notif.invoice_refs_json:
        invs = list(
            db.execute(
                select(Invoice).where(
                    Invoice.company_id == company_id,
                    Invoice.party_id == notif.party_id,
                    Invoice.invoice_number.in_(list(notif.invoice_refs_json)),
                )
            )
            .scalars()
            .all()
        )
        eligible_invs = [
            inv
            for inv in invs
            if inv.outstanding_amount > 0
            and inv.status != InvoiceStatus.CANCELLED
            and not (inv.is_disputed and config.block_disputed)
        ]
        if not eligible_invs:
            return False, "INVOICE_SETTLED_OR_DISPUTED_AT_SEND", None

    return True, None, contact


def _recipient_for_contact(contact: PartyContact, channel: ChannelType) -> str | None:
    if channel in {ChannelType.WHATSAPP, ChannelType.SMS}:
        return contact.phone_e164
    if channel == ChannelType.EMAIL:
        return contact.email
    return None


def claim_due_notifications_for_company(
    db: Session,
    *,
    company_id: int,
    worker_id: str,
    batch_size: int = 25,
    now_utc: datetime | None = None,
) -> list[Notification]:
    """Claim due QUEUED/APPROVED notifications using SELECT ... FOR UPDATE SKIP LOCKED."""
    now = now_utc or datetime.now(UTC)
    stmt = (
        select(Notification)
        .where(
            Notification.company_id == company_id,
            Notification.status.in_([NotificationStatus.QUEUED, NotificationStatus.APPROVED]),
            Notification.scheduled_at <= now,
            (Notification.next_retry_at.is_(None) | (Notification.next_retry_at <= now)),
        )
        .order_by(
            Notification.priority.asc(), Notification.scheduled_at.asc(), Notification.id.asc()
        )
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    claimed = list(db.execute(stmt).scalars().all())
    for item in claimed:
        item.status = NotificationStatus.SENDING
        item.locked_by = worker_id
        item.locked_at = now
    db.flush()
    return claimed


def process_company_queue(
    db: Session,
    *,
    company_id: int,
    worker_id: str = "worker-default",
    batch_size: int = 25,
    now_utc: datetime | None = None,
    adapter_overrides: Mapping[ChannelType, ChannelAdapter] | None = None,
    rate_limiter: ChannelRateLimiter | None = None,
) -> ProcessQueueResponse:
    """Run one orchestrator cycle: stale-lock recovery, SKIP LOCKED claim, & send."""
    settings = get_settings()
    now = now_utc or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)

    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one_or_none()
    if sys_setting is not None and sys_setting.queue_paused:
        return ProcessQueueResponse(
            company_id=company_id,
            queue_paused=True,
            recovered_stale_locks=0,
            claimed_count=0,
            sent_count=0,
            blocked_count=0,
            retried_count=0,
            dead_letter_count=0,
            rate_limited_count=0,
            skipped_duplicate_send_count=0,
        )

    recovered = recover_stale_sending_locks(db, company_id=company_id, now_utc=now)
    policy_obj = get_active_policy(db, company_id=company_id)
    config = parse_policy_config(policy_obj)
    effective_mode = get_effective_send_mode(sys_setting)
    limiter = rate_limiter or _DEFAULT_RATE_LIMITER

    claimed = claim_due_notifications_for_company(
        db,
        company_id=company_id,
        worker_id=worker_id,
        batch_size=batch_size,
        now_utc=now,
    )

    sent_count = 0
    blocked_count = 0
    retried_count = 0
    dead_letter_count = 0
    rate_limited_count = 0
    skipped_dup_send = 0

    for notif in claimed:
        # 1. Duplicate-send check against existing DeliveryEvent
        prior_sent = db.execute(
            select(DeliveryEvent)
            .where(
                DeliveryEvent.company_id == company_id,
                DeliveryEvent.notification_id == notif.id,
                DeliveryEvent.event_status.in_(
                    [
                        DeliveryEventStatus.ACCEPTED,
                        DeliveryEventStatus.SENT,
                        DeliveryEventStatus.DELIVERED,
                    ]
                ),
            )
            .limit(1)
        ).scalar_one_or_none()
        if prior_sent is not None:
            notif.status = (
                NotificationStatus.DELIVERED
                if prior_sent.event_status == DeliveryEventStatus.DELIVERED
                else NotificationStatus.SENT
            )
            notif.delivery_status = prior_sent.event_status
            notif.provider_name = prior_sent.provider_name
            notif.provider_reference = prior_sent.provider_reference
            notif.locked_by = None
            notif.locked_at = None
            skipped_dup_send += 1
            continue

        # 2. Send-time double-check (opt-out, DNC, dispute, balance, stale sync)
        ok, block_reason, contact_obj = _double_check_send_time(
            db, company_id=company_id, notif=notif, config=config, now_utc=now
        )
        recipient = _recipient_for_contact(contact_obj, notif.channel) if contact_obj else None
        if not ok or recipient is None:
            notif.status = NotificationStatus.BLOCKED
            notif.failure_reason = block_reason or "MISSING_RECIPIENT_AT_SEND"
            notif.locked_by = None
            notif.locked_at = None
            blocked_count += 1
            AuditService.record_event(
                db,
                company_id=company_id,
                actor_user_id=None,
                actor_role="system",
                action="notification.blocked_at_send",
                entity_type="notification",
                entity_id=notif.id,
                after={"reason": notif.failure_reason},
            )
            continue

        # 3. Per-channel rate limit check
        limit_per_min = _channel_rate_limit(notif.channel)
        if not limiter.allow(
            company_id=company_id, channel=notif.channel, limit_per_minute=limit_per_min
        ):
            notif.status = NotificationStatus.QUEUED
            notif.next_retry_at = now + timedelta(seconds=15)
            notif.locked_by = None
            notif.locked_at = None
            rate_limited_count += 1
            continue

        # 4. Resolve adapter (strictly sandbox/dry-run isolated unless effective_mode == LIVE)
        adapter: ChannelAdapter
        if (
            adapter_overrides
            and notif.channel in adapter_overrides
            and effective_mode == SendMode.SANDBOX
        ) or (
            adapter_overrides
            and notif.channel in adapter_overrides
            and effective_mode == SendMode.LIVE
        ):
            adapter = adapter_overrides[notif.channel]
        else:
            adapter = resolve_channel_adapter(
                db,
                company_id=company_id,
                channel=notif.channel,
                effective_send_mode=effective_mode,
            )

        req = ProviderSendRequest(
            notification_id=notif.id,
            company_id=company_id,
            channel=notif.channel,
            recipient=recipient,
            subject=notif.subject_snapshot,
            body=notif.content_snapshot,
            idempotency_key=notif.idempotency_key,
            language=notif.language,
        )
        try:
            send_res = adapter.send(req, effective_send_mode=effective_mode)
        except Exception as exc:
            from services.messaging.adapters import ProviderSendResult

            send_res = ProviderSendResult(
                provider_name=adapter.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.UNKNOWN,
                error_code="ADAPTER_EXCEPTION",
                error_message=str(exc)[:450],
                retryable=True,
            )

        db.add(
            DeliveryEvent(
                company_id=company_id,
                notification_id=notif.id,
                provider_name=send_res.provider_name,
                provider_reference=send_res.provider_reference,
                webhook_event_id=None,
                event_status=send_res.delivery_status,
                occurred_at=now,
                payload_summary_json={
                    **send_res.raw_summary,
                    "error_code": send_res.error_code,
                    "error_message": send_res.error_message,
                },
            )
        )
        notif.provider_name = send_res.provider_name
        notif.provider_reference = send_res.provider_reference
        notif.delivery_status = send_res.delivery_status
        notif.locked_by = None
        notif.locked_at = None

        if send_res.delivery_status in {
            DeliveryEventStatus.ACCEPTED,
            DeliveryEventStatus.SENT,
            DeliveryEventStatus.DELIVERED,
        }:
            notif.status = (
                NotificationStatus.DELIVERED
                if send_res.delivery_status == DeliveryEventStatus.DELIVERED
                else NotificationStatus.SENT
            )
            notif.sent_at = now
            notif.failure_reason = None
            sent_count += 1
        else:
            # UNKNOWN or FAILED: NEVER mark delivered! Retry safely or dead-letter.
            notif.retry_count += 1
            notif.failure_reason = (
                send_res.error_message or send_res.error_code or send_res.delivery_status.value
            )[:480]
            if send_res.retryable and notif.retry_count < settings.max_send_retries:
                backoff_secs = 60 * (2 ** (notif.retry_count - 1))
                notif.status = NotificationStatus.QUEUED
                notif.next_retry_at = now + timedelta(seconds=backoff_secs)
                retried_count += 1
            else:
                notif.status = NotificationStatus.DEAD_LETTER
                dead_letter_count += 1
                _create_channel_failure_exception(
                    db,
                    company_id=company_id,
                    notification_id=notif.id,
                    details=(
                        f"Channel {notif.channel.value} delivery failed: "
                        f"{notif.failure_reason}"
                    ),
                )

    db.commit()
    return ProcessQueueResponse(
        company_id=company_id,
        queue_paused=False,
        recovered_stale_locks=recovered,
        claimed_count=len(claimed),
        sent_count=sent_count,
        blocked_count=blocked_count,
        retried_count=retried_count,
        dead_letter_count=dead_letter_count,
        rate_limited_count=rate_limited_count,
        skipped_duplicate_send_count=skipped_dup_send,
    )


def set_queue_paused(
    db: Session,
    *,
    company_id: int,
    paused: bool,
    actor_user_id: int,
    actor_role: str,
) -> SystemSetting:
    """Pause or resume company notification dispatch and record audit event."""
    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one_or_none()
    if sys_setting is None:
        sys_setting = SystemSetting(company_id=company_id, queue_paused=paused)
        db.add(sys_setting)
    else:
        sys_setting.queue_paused = paused
    db.flush()
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="notifications.queue_paused" if paused else "notifications.queue_resumed",
        entity_type="system_setting",
        entity_id=sys_setting.id,
        after={"queue_paused": paused},
    )
    db.commit()
    db.refresh(sys_setting)
    return sys_setting


def retry_failed_notification(
    db: Session,
    *,
    company_id: int,
    notification_id: int,
    actor_user_id: int,
    actor_role: str,
) -> Notification:
    """Re-queue a failed/dead-letter notification with elevated priority."""
    notif = db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.company_id == company_id,
        )
    ).scalar_one_or_none()
    if notif is None:
        raise ValueError(f"Notification {notification_id} not found")
    if notif.status not in {
        NotificationStatus.FAILED,
        NotificationStatus.DEAD_LETTER,
        NotificationStatus.BLOCKED,
    }:
        raise ValueError(f"Notification in status '{notif.status.value}' cannot be retried")

    notif.status = NotificationStatus.QUEUED
    notif.next_retry_at = datetime.now(UTC)
    notif.priority = min(notif.priority, 10)
    notif.failure_reason = None
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="notification.requeued",
        entity_type="notification",
        entity_id=notif.id,
        after={"priority": notif.priority, "retry_count": notif.retry_count},
    )
    db.commit()
    db.refresh(notif)
    return notif


def cancel_queued_notification(
    db: Session,
    *,
    company_id: int,
    notification_id: int,
    actor_user_id: int,
    actor_role: str,
) -> Notification:
    """Cancel a queued/awaiting-approval notification before dispatch."""
    notif = db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.company_id == company_id,
        )
    ).scalar_one_or_none()
    if notif is None:
        raise ValueError(f"Notification {notification_id} not found")
    if notif.status not in {
        NotificationStatus.QUEUED,
        NotificationStatus.AWAITING_APPROVAL,
        NotificationStatus.APPROVED,
    }:
        raise ValueError(f"Cannot cancel notification in status '{notif.status.value}'")

    notif.status = NotificationStatus.CANCELLED
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="notification.cancelled",
        entity_type="notification",
        entity_id=notif.id,
        after={"status": NotificationStatus.CANCELLED.value},
    )
    db.commit()
    db.refresh(notif)
    return notif


def process_delivery_webhook(
    db: Session,
    *,
    provider_name: str,
    raw_body: bytes,
    signature_header: str | None,
    payload: WebhookEventPayload,
) -> WebhookProcessResponse:
    """Signature-verified, idempotent delivery callback processor."""
    notif = db.execute(
        select(Notification)
        .where(Notification.provider_reference == payload.provider_reference)
        .order_by(Notification.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    if notif is None:
        # Still verify signature against app secret so invalid unauthenticated requests are rejected
        fallback_secret = get_settings().webhook_hmac_secret
        if not verify_webhook_signature(
            secret=fallback_secret, body_bytes=raw_body, provided_signature=signature_header
        ):
            raise PermissionError("Invalid webhook signature")
        return WebhookProcessResponse(
            accepted=False,
            duplicate=False,
            notification_id=None,
            delivery_status=None,
            notification_status=None,
        )

    secret = get_company_webhook_secret(
        db, company_id=notif.company_id, provider_name=provider_name
    )
    if not verify_webhook_signature(
        secret=secret, body_bytes=raw_body, provided_signature=signature_header
    ):
        raise PermissionError("Invalid webhook signature")

    existing_evt = db.execute(
        select(DeliveryEvent).where(
            DeliveryEvent.company_id == notif.company_id,
            DeliveryEvent.provider_name == provider_name,
            DeliveryEvent.webhook_event_id == payload.webhook_event_id,
        )
    ).scalar_one_or_none()
    if existing_evt is not None:
        return WebhookProcessResponse(
            accepted=True,
            duplicate=True,
            notification_id=notif.id,
            delivery_status=existing_evt.event_status,
            notification_status=notif.status,
        )

    mapped_status = normalize_provider_status(payload.status)
    occurred = payload.occurred_at or datetime.now(UTC)
    db.add(
        DeliveryEvent(
            company_id=notif.company_id,
            notification_id=notif.id,
            provider_name=provider_name,
            provider_reference=payload.provider_reference,
            webhook_event_id=payload.webhook_event_id,
            event_status=mapped_status,
            occurred_at=occurred,
            payload_summary_json={
                "webhook_event_id": payload.webhook_event_id,
                "raw_status": payload.status,
                "reason": payload.reason,
                **payload.raw_meta,
            },
        )
    )

    # Strict status transition rules: UNKNOWN must NEVER become DELIVERED!
    notif.delivery_status = mapped_status
    if mapped_status == DeliveryEventStatus.DELIVERED:
        notif.status = NotificationStatus.DELIVERED
    elif mapped_status == DeliveryEventStatus.FAILED:
        notif.status = NotificationStatus.FAILED
        notif.failure_reason = payload.reason or "Provider delivery failure callback"
        _create_channel_failure_exception(
            db,
            company_id=notif.company_id,
            notification_id=notif.id,
            details=f"Webhook reported failure ({provider_name}): {notif.failure_reason}",
        )
    elif mapped_status == DeliveryEventStatus.SENT and notif.status in {
        NotificationStatus.QUEUED,
        NotificationStatus.SENDING,
        NotificationStatus.APPROVED,
    }:
        notif.status = NotificationStatus.SENT

    db.commit()
    return WebhookProcessResponse(
        accepted=True,
        duplicate=False,
        notification_id=notif.id,
        delivery_status=mapped_status,
        notification_status=notif.status,
    )
