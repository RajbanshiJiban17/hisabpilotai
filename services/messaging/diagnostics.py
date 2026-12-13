"""Live messaging pipeline diagnostics and single-recipient channel test dispatch."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.messaging.adapters import ProviderSendRequest, resolve_channel_adapter
from services.messaging.orchestrator import get_effective_send_mode
from services.policy.manager import get_active_policy, parse_policy_config
from shared.config import get_settings
from shared.db.models.core import Company, ProviderCredential, SystemSetting
from shared.db.models.enums import ChannelType, LanguageCode, SendMode
from shared.db.models.notifications import Notification
from shared.schemas.messaging import (
    DiagnosticBlockerOut,
    MessagingDiagnosisOut,
    TestSendRequest,
    TestSendResult,
)
from shared.security.audit import AuditService


def _hm_minutes(hm: str) -> int:
    try:
        hh, mm = hm.split(":", 1)
        return int(hh) * 60 + int(mm)
    except Exception:
        return 0


def _is_quiet_now(local_dt: datetime, quiet_start: str, quiet_end: str) -> bool:
    now_m = local_dt.hour * 60 + local_dt.minute
    q_s = _hm_minutes(quiet_start)
    q_e = _hm_minutes(quiet_end)
    if q_s < q_e:
        return q_s <= now_m < q_e
    return now_m >= q_s or now_m < q_e


def diagnose_messaging_pipeline(db: Session, *, company_id: int) -> MessagingDiagnosisOut:
    """Inspect all runtime blockers explaining why messages are not delivering externally."""
    settings = get_settings()
    company = db.execute(select(Company).where(Company.id == company_id)).scalar_one()
    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company_id)
    ).scalar_one_or_none()
    pol = get_active_policy(db, company_id=company_id)
    cfg = parse_policy_config(pol)

    tz_name = company.timezone or settings.app_timezone or "Asia/Kathmandu"
    local_dt = datetime.now(UTC).astimezone(ZoneInfo(tz_name))
    is_quiet = _is_quiet_now(local_dt, cfg.quiet_hours_start, cfg.quiet_hours_end)

    env_mode = SendMode(settings.send_mode)
    company_mode = sys_setting.send_mode if sys_setting else SendMode.DRY_RUN
    effective_mode = get_effective_send_mode(sys_setting)
    go_live_ok = bool(sys_setting and sys_setting.go_live_approved)
    paused = bool(sys_setting and sys_setting.queue_paused)
    stale = bool(sys_setting and sys_setting.is_data_stale)

    creds = list(
        db.execute(
            select(ProviderCredential).where(
                ProviderCredential.company_id == company_id,
                ProviderCredential.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    configured = sorted({c.channel.value for c in creds})
    if settings.smtp_host and "email" not in configured:
        configured.append("email")

    status_rows = db.execute(
        select(Notification.status, func.count(Notification.id))
        .where(Notification.company_id == company_id)
        .group_by(Notification.status)
    ).all()
    counts = {st.value: int(cnt) for st, cnt in status_rows}

    blockers: list[DiagnosticBlockerOut] = []

    if paused:
        blockers.append(
            DiagnosticBlockerOut(
                code="QUEUE_PAUSED",
                severity="high",
                title_en="Notification Queue is Paused",
                title_ne="म्यासेज पठाउने Queue हाल Pause छ",
                detail_en=(
                    "Resume the queue from Notifications or Copilot so queued reminders dispatch."
                ),
                detail_ne="Queued म्यासेजहरू पठाउन पहिले Queue लाई Resume गर्नुहोस्।",
            )
        )

    if env_mode == SendMode.DRY_RUN:
        blockers.append(
            DiagnosticBlockerOut(
                code="ENV_DRY_RUN_LOCK",
                severity="high",
                title_en="Server `.env` SEND_MODE is locked to dry_run",
                title_ne="सर्भर `.env` मा SEND_MODE dry_run मा लक छ",
                detail_en=(
                    "Set SEND_MODE=live in `.env` (company sandbox/go-live guard still protects "
                    "demo accounts) to allow sandbox or live dispatch."
                ),
                detail_ne=(
                    "Sandbox वा वास्तविक म्यासेज पठाउन `.env` मा SEND_MODE=live सेट गर्नुहोस् "
                    "(Go-Live स्वीकृति बिना डेमो ग्राहकलाई म्यासेज जाँदैन)।"
                ),
            )
        )
    elif company_mode == SendMode.DRY_RUN:
        blockers.append(
            DiagnosticBlockerOut(
                code="COMPANY_DRY_RUN",
                severity="high",
                title_en="Company Send Mode is set to Dry-Run",
                title_ne="कम्पनीको Send Mode Dry-Run मा छ",
                detail_en=(
                    "Switch Company Send Mode to Sandbox (safe testing) or Live (after Go-Live "
                    "approval) under Users & Admin."
                ),
                detail_ne=(
                    "सुरक्षित परीक्षणका लागि Sandbox वा वास्तविक पठाउन Go-Live पछि Live मोड छान्नुहोस्।"
                ),
            )
        )

    if effective_mode != SendMode.LIVE and not go_live_ok:
        blockers.append(
            DiagnosticBlockerOut(
                code="GO_LIVE_NOT_APPROVED",
                severity="medium",
                title_en="Go-Live Approval Pending (External sends isolated)",
                title_ne="Go-Live स्वीकृति बाँकी छ (बाहिरी म्यासेज रोकिएको छ)",
                detail_en=(
                    "Real SMS/WhatsApp/Email dispatch requires Owner Go-Live sign-off on Admin & "
                    "Users; direct Test Send works anytime."
                ),
                detail_ne=(
                    "ग्राहकलाई वास्तविक SMS/WhatsApp/Email पठाउन Admin बाट Go-Live स्वीकृति चाहिन्छ; "
                    "सिधै Test Send बाट भने अहिले नै जाँच गर्न मिल्छ।"
                ),
            )
        )

    if not configured:
        blockers.append(
            DiagnosticBlockerOut(
                code="NO_PROVIDER_CREDENTIALS",
                severity="high",
                title_en="No Email / SMS / WhatsApp Provider Configured",
                title_ne="कुनै Email / SMS / WhatsApp प्रदायक सेट गरिएको छैन",
                detail_en=(
                    "Configure SMTP (Gmail/SES/Brevo), SparrowSMS/AakashSMS/Twilio, or Meta "
                    "WhatsApp Cloud credentials in Reminders -> Channels."
                ),
                detail_ne=(
                    "Reminders -> Channels मा गएर SMTP Email, SparrowSMS/AakashSMS वा Meta "
                    "WhatsApp API विवरण सेभ गर्नुहोस्।"
                ),
            )
        )

    if stale:
        blockers.append(
            DiagnosticBlockerOut(
                code="STALE_DATA",
                severity="high",
                title_en="BUSY Sync Data Marked Stale",
                title_ne="BUSY डाटा पुरानो (Stale) देखिएको छ",
                detail_en=(
                    "Run a fresh BUSY import so policy pauses do not block reminders on old data."
                ),
                detail_ne="नयाँ BUSY फाइल Import गर्नुहोस् ताकि पुरानो हिसाबमा गलत म्यासेज नजाओस्।",
            )
        )

    if is_quiet:
        blockers.append(
            DiagnosticBlockerOut(
                code="QUIET_HOURS",
                severity="medium",
                title_en=(
                    f"Quiet Hours Active ({cfg.quiet_hours_start}-{cfg.quiet_hours_end} {tz_name})"
                ),
                title_ne=(f"Quiet Hours ({cfg.quiet_hours_start}-{cfg.quiet_hours_end}) चलिरहेको छ"),
                detail_en="Automated bulk reminders wait until daytime send hours.",
                detail_ne="राति म्यासेज नजाओस् भनेर स्वचालित रिमाइन्डर दिनको समयमा मात्र पठाइन्छ।",
            )
        )

    total_notifs = sum(counts.values())
    if total_notifs == 0:
        blockers.append(
            DiagnosticBlockerOut(
                code="NOTHING_ENQUEUED",
                severity="medium",
                title_en="No Reminders Evaluated / Enqueued Yet",
                title_ne="अहिलेसम्म कुनै रिमाइन्डर Queue मा हालिएको छैन",
                detail_en=(
                    "Click 'Evaluate & Enqueue Reminders' or run the Copilot action to populate "
                    "the reminder queue."
                ),
                detail_ne="रिमाइन्डर तयार गर्न 'Evaluate & Enqueue' वा Copilot बाट Queue चलाउनुहोस्।",
            )
        )

    return MessagingDiagnosisOut(
        company_id=company_id,
        env_send_mode=env_mode,
        company_send_mode=company_mode,
        effective_send_mode=effective_mode,
        go_live_approved=go_live_ok,
        queue_paused=paused,
        is_data_stale=stale,
        is_quiet_hours_now=is_quiet,
        timezone=tz_name,
        local_time_str=local_dt.strftime("%Y-%m-%d %H:%M"),
        configured_channels=configured,
        counts_by_status=counts,
        blockers=blockers,
        can_send_sandbox=(
            not paused and env_mode != SendMode.DRY_RUN and company_mode != SendMode.DRY_RUN
        ),
        can_send_live=(effective_mode == SendMode.LIVE and not paused and bool(configured)),
    )


def send_direct_test_message(
    db: Session,
    *,
    company_id: int,
    payload: TestSendRequest,
    actor_user_id: int,
    actor_role: str,
) -> TestSendResult:
    """Send a single explicit test message via configured live adapter or sandbox."""
    if payload.channel == ChannelType.NONE:
        raise ValueError("Choose email, sms, or whatsapp for test delivery")

    recipient = payload.recipient.strip()
    if payload.channel == ChannelType.EMAIL and "@" not in recipient:
        raise ValueError("Provide a valid destination email address")
    if (
        payload.channel in {ChannelType.SMS, ChannelType.WHATSAPP}
        and sum(ch.isdigit() for ch in recipient) < 7
    ):
        raise ValueError("Provide a valid destination mobile number with country code or 10 digits")

    target_mode = SendMode.LIVE if payload.use_live_provider else SendMode.SANDBOX
    adapter = resolve_channel_adapter(
        db,
        company_id=company_id,
        channel=payload.channel,
        effective_send_mode=target_mode,
    )
    req = ProviderSendRequest(
        notification_id=0,
        company_id=company_id,
        channel=payload.channel,
        recipient=recipient,
        subject=payload.subject or "HisabPilot AI Test Message",
        body=payload.message,
        idempotency_key=f"test-{company_id}-{uuid.uuid4().hex[:16]}",
        language=LanguageCode.EN,
    )
    res = adapter.send(req, effective_send_mode=target_mode)
    now = datetime.now(UTC)

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="notification.test_sent",
        entity_type="provider_test",
        entity_id=f"{payload.channel.value}:{res.provider_name}",
        after={
            "channel": payload.channel.value,
            "mode_used": target_mode.value,
            "provider_name": res.provider_name,
            "delivery_status": res.delivery_status.value,
            "error_code": res.error_code,
        },
    )
    db.commit()

    return TestSendResult(
        channel=payload.channel,
        recipient=recipient,
        mode_used=target_mode,
        provider_name=res.provider_name,
        delivery_status=res.delivery_status,
        provider_reference=res.provider_reference,
        error_code=res.error_code,
        error_message=res.error_message,
        sent_at=now,
    )
