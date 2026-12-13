"""Notifications queue, templates, AI preview, sandbox inbox, and provider endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.ai_assistant.drafts import generate_grounded_draft
from services.messaging.adapters import (
    summarize_provider_credentials,
    upsert_provider_credential,
)
from services.messaging.diagnostics import (
    diagnose_messaging_pipeline,
    send_direct_test_message,
)
from services.messaging.orchestrator import (
    cancel_queued_notification,
    enqueue_notifications_from_policy,
    get_effective_send_mode,
    process_company_queue,
    retry_failed_notification,
    set_queue_paused,
)
from services.messaging.templates import (
    approve_template_version,
    create_template_version,
    render_template_text,
    seed_default_templates,
    select_approved_template,
)
from shared.config import get_settings
from shared.db.models.core import SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    DeliveryEventStatus,
    LanguageCode,
    NotificationStatus,
    ReminderStage,
    SendMode,
)
from shared.db.models.notifications import DeliveryEvent, MessageTemplate, Notification
from shared.db.models.receivables import Party, PartyContact
from shared.db.session import get_db
from shared.schemas.messaging import (
    DeliveryEventOut,
    EnqueueNotificationsResponse,
    MessagingDiagnosisOut,
    NotificationDetailOut,
    NotificationOut,
    ProcessQueueResponse,
    ProviderConfigOut,
    ProviderConfigUpsertRequest,
    QueueStatusOut,
    SandboxInboxItemOut,
    TemplateCreateRequest,
    TemplateOut,
    TemplatePreviewRequest,
    TemplatePreviewResponse,
    TestSendRequest,
    TestSendResult,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


def _serialize_notification(
    notif: Notification,
    party_name: str | None,
    recipient: str | None,
) -> NotificationOut:
    return NotificationOut(
        id=notif.id,
        company_id=notif.company_id,
        party_id=notif.party_id,
        party_name=party_name,
        contact_id=notif.contact_id,
        recipient=recipient,
        policy_decision_id=notif.policy_decision_id,
        invoice_refs_json=list(notif.invoice_refs_json),
        channel=notif.channel,
        stage=notif.stage,
        language=notif.language,
        subject_snapshot=notif.subject_snapshot,
        content_snapshot=notif.content_snapshot,
        amount_npr_snapshot=notif.amount_npr_snapshot,
        due_date_snapshot=notif.due_date_snapshot,
        template_id=notif.template_id,
        ai_used=notif.ai_used,
        idempotency_key=notif.idempotency_key,
        priority=notif.priority,
        scheduled_at=notif.scheduled_at,
        status=notif.status,
        delivery_status=notif.delivery_status,
        provider_name=notif.provider_name,
        provider_reference=notif.provider_reference,
        failure_reason=notif.failure_reason,
        retry_count=notif.retry_count,
        next_retry_at=notif.next_retry_at,
        sent_at=notif.sent_at,
        is_consolidated=notif.is_consolidated,
        created_at=notif.created_at,
    )


def _contact_address(contact: PartyContact | None, channel: ChannelType) -> str | None:
    if contact is None:
        return None
    if channel == ChannelType.EMAIL:
        return contact.email
    return contact.phone_e164 or contact.email


@router.get("", response_model=list[NotificationOut])
def list_notifications(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[NotificationStatus | None, Query(alias="status")] = None,
    channel: ChannelType | None = None,
    stage: ReminderStage | None = None,
    party_id: int | None = None,
    delivery_status: DeliveryEventStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> list[NotificationOut]:
    stmt = (
        select(Notification, Party.display_name, PartyContact)
        .join(Party, Party.id == Notification.party_id)
        .join(PartyContact, PartyContact.id == Notification.contact_id)
        .where(Notification.company_id == current_user.company_id)
    )
    if status_filter is not None:
        stmt = stmt.where(Notification.status == status_filter)
    if channel is not None:
        stmt = stmt.where(Notification.channel == channel)
    if stage is not None:
        stmt = stmt.where(Notification.stage == stage)
    if party_id is not None:
        stmt = stmt.where(Notification.party_id == party_id)
    if delivery_status is not None:
        stmt = stmt.where(Notification.delivery_status == delivery_status)

    rows = db.execute(
        stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)
    ).all()
    return [
        _serialize_notification(n, p_name, _contact_address(c, n.channel)) for n, p_name, c in rows
    ]


@router.get("/queue-status", response_model=QueueStatusOut)
def get_queue_status(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> QueueStatusOut:
    settings = get_settings()
    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == current_user.company_id)
    ).scalar_one_or_none()
    status_rows = db.execute(
        select(Notification.status, func.count(Notification.id))
        .where(Notification.company_id == current_user.company_id)
        .group_by(Notification.status)
    ).all()
    deliv_rows = db.execute(
        select(Notification.delivery_status, func.count(Notification.id))
        .where(
            Notification.company_id == current_user.company_id,
            Notification.delivery_status.is_not(None),
        )
        .group_by(Notification.delivery_status)
    ).all()

    return QueueStatusOut(
        company_id=current_user.company_id,
        send_mode=sys_setting.send_mode if sys_setting else SendMode(settings.send_mode),
        effective_send_mode=get_effective_send_mode(sys_setting),
        go_live_approved=bool(sys_setting and sys_setting.go_live_approved),
        queue_paused=bool(sys_setting and sys_setting.queue_paused),
        ai_enabled_global=settings.ai_enabled,
        ai_drafts_enabled_company=bool(sys_setting and sys_setting.ai_drafts_enabled),
        counts_by_status={st.value: int(cnt) for st, cnt in status_rows},
        counts_by_delivery_status={ds.value: int(cnt) for ds, cnt in deliv_rows if ds is not None},
        rate_limits_per_minute={
            "whatsapp": settings.whatsapp_rate_per_minute,
            "sms": settings.sms_rate_per_minute,
            "email": settings.email_rate_per_minute,
        },
    )


@router.get("/diagnose", response_model=MessagingDiagnosisOut)
def get_messaging_diagnosis(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> MessagingDiagnosisOut:
    return diagnose_messaging_pipeline(db, company_id=current_user.company_id)


@router.post(
    "/test-send",
    response_model=TestSendResult,
    dependencies=[Depends(require_csrf)],
)
def trigger_test_send(
    payload: TestSendRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_TRIGGER))],
    db: Annotated[Session, Depends(get_db)],
) -> TestSendResult:
    try:
        return send_direct_test_message(
            db,
            company_id=current_user.company_id,
            payload=payload,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err


@router.get("/sandbox-inbox", response_model=list[SandboxInboxItemOut])
def list_sandbox_inbox(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SandboxInboxItemOut]:
    rows = db.execute(
        select(DeliveryEvent, Notification, Party.display_name, PartyContact)
        .join(Notification, Notification.id == DeliveryEvent.notification_id)
        .join(Party, Party.id == Notification.party_id)
        .join(PartyContact, PartyContact.id == Notification.contact_id)
        .where(
            DeliveryEvent.company_id == current_user.company_id,
            DeliveryEvent.provider_name.in_(["mock_sandbox", "dry_run_simulator"]),
        )
        .order_by(DeliveryEvent.occurred_at.desc(), DeliveryEvent.id.desc())
        .limit(limit)
    ).all()
    items: list[SandboxInboxItemOut] = []
    for evt, notif, p_name, contact in rows:
        summary = evt.payload_summary_json or {}
        recipient = str(
            summary.get("recipient") or _contact_address(contact, notif.channel) or "unknown"
        )
        items.append(
            SandboxInboxItemOut(
                delivery_event_id=evt.id,
                notification_id=notif.id,
                party_id=notif.party_id,
                party_name=p_name,
                channel=notif.channel,
                stage=notif.stage,
                language=notif.language,
                recipient=recipient,
                subject=notif.subject_snapshot,
                body=notif.content_snapshot,
                invoice_refs=list(notif.invoice_refs_json),
                amount_npr=notif.amount_npr_snapshot,
                provider_name=evt.provider_name,
                provider_reference=evt.provider_reference,
                event_status=evt.event_status,
                occurred_at=evt.occurred_at,
            )
        )
    return items


@router.get("/templates", response_model=list[TemplateOut])
def list_templates(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
    stage: ReminderStage | None = None,
    channel: ChannelType | None = None,
    language: LanguageCode | None = None,
) -> list[TemplateOut]:
    existing_any = db.execute(
        select(MessageTemplate.id)
        .where(MessageTemplate.company_id == current_user.company_id)
        .limit(1)
    ).first()
    if existing_any is None:
        seed_default_templates(db, company_id=current_user.company_id)
        db.commit()

    stmt = select(MessageTemplate).where(MessageTemplate.company_id == current_user.company_id)
    if stage is not None:
        stmt = stmt.where(MessageTemplate.stage == stage)
    if channel is not None:
        stmt = stmt.where(MessageTemplate.channel == channel)
    if language is not None:
        stmt = stmt.where(MessageTemplate.language == language)

    rows = list(
        db.execute(
            stmt.order_by(
                MessageTemplate.stage.asc(),
                MessageTemplate.channel.asc(),
                MessageTemplate.language.asc(),
                MessageTemplate.version.desc(),
            )
        )
        .scalars()
        .all()
    )
    return [TemplateOut.model_validate(r) for r in rows]


@router.post(
    "/templates",
    response_model=TemplateOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_template(
    payload: TemplateCreateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.TEMPLATES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> TemplateOut:
    try:
        tpl = create_template_version(
            db,
            company_id=current_user.company_id,
            channel=payload.channel,
            language=payload.language,
            stage=payload.stage,
            subject=payload.subject,
            content=payload.content,
            approve_immediately=payload.approve_immediately,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    return TemplateOut.model_validate(tpl)


@router.post(
    "/templates/{template_id}/approve",
    response_model=TemplateOut,
    dependencies=[Depends(require_csrf)],
)
def approve_template(
    template_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.TEMPLATES_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> TemplateOut:
    try:
        tpl = approve_template_version(
            db,
            company_id=current_user.company_id,
            template_id=template_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    return TemplateOut.model_validate(tpl)


@router.post("/templates/preview", response_model=TemplatePreviewResponse)
def preview_template_and_ai(
    payload: TemplatePreviewRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> TemplatePreviewResponse:
    settings = get_settings()
    sys_setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == current_user.company_id)
    ).scalar_one_or_none()
    company_ai = bool(sys_setting and sys_setting.ai_drafts_enabled)

    try:
        tpl = select_approved_template(
            db,
            company_id=current_user.company_id,
            channel=payload.channel,
            language=payload.language,
            stage=payload.stage,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err

    subject, rendered_body = render_template_text(tpl, payload.facts)
    outcome = generate_grounded_draft(
        facts=payload.facts,
        fallback_text=rendered_body,
        company_ai_enabled=company_ai,
        request_ai=payload.use_ai_draft,
        candidate_override_text=payload.candidate_ai_text,
    )
    db.commit()
    return TemplatePreviewResponse(
        template_id=tpl.id,
        template_version=tpl.version,
        subject=subject,
        rendered_text=outcome.rendered_text,
        ai_enabled_effective=settings.ai_enabled and company_ai,
        ai_used=outcome.ai_used,
        fallback_used=outcome.fallback_used,
        validation=outcome.validation,
    )


@router.get("/providers", response_model=list[ProviderConfigOut])
def get_provider_configs(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> list[ProviderConfigOut]:
    rows = summarize_provider_credentials(db, company_id=current_user.company_id)
    return [ProviderConfigOut.model_validate(r) for r in rows]


@router.put(
    "/providers",
    response_model=ProviderConfigOut,
    dependencies=[Depends(require_csrf)],
)
def save_provider_config(
    payload: ProviderConfigUpsertRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> ProviderConfigOut:
    try:
        cred = upsert_provider_credential(
            db,
            company_id=current_user.company_id,
            channel=payload.channel,
            provider_name=payload.provider_name,
            is_active=payload.is_active,
            public_config=payload.public_config,
            secret_config=payload.secret_config,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err

    rows = summarize_provider_credentials(db, company_id=current_user.company_id)
    for r in rows:
        if r["channel"] == cred.channel and r["provider_name"] == cred.provider_name:
            return ProviderConfigOut.model_validate(r)
    return ProviderConfigOut(
        channel=cred.channel,
        provider_name=cred.provider_name,
        is_active=cred.is_active,
        key_version=cred.key_version,
        has_secret=False,
        public_config=payload.public_config,
        updated_at=cred.updated_at,
    )


@router.post(
    "/enqueue",
    response_model=EnqueueNotificationsResponse,
    dependencies=[Depends(require_csrf)],
)
def trigger_enqueue_from_policy(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_TRIGGER))],
    db: Annotated[Session, Depends(get_db)],
    as_of_datetime: datetime | None = None,
    use_ai_drafts: bool = True,
) -> EnqueueNotificationsResponse:
    return enqueue_notifications_from_policy(
        db,
        company_id=current_user.company_id,
        as_of_utc=as_of_datetime,
        use_ai_drafts=use_ai_drafts,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )


@router.post(
    "/process-queue",
    response_model=ProcessQueueResponse,
    dependencies=[Depends(require_csrf)],
)
def trigger_process_queue(
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_TRIGGER))],
    db: Annotated[Session, Depends(get_db)],
    batch_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> ProcessQueueResponse:
    return process_company_queue(
        db,
        company_id=current_user.company_id,
        worker_id=f"api-user-{current_user.id}",
        batch_size=batch_size,
        now_utc=datetime.now(UTC),
    )


@router.post(
    "/queue/pause",
    response_model=dict[str, bool],
    dependencies=[Depends(require_csrf)],
)
def pause_queue(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, bool]:
    setting = set_queue_paused(
        db,
        company_id=current_user.company_id,
        paused=True,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )
    return {"queue_paused": setting.queue_paused}


@router.post(
    "/queue/resume",
    response_model=dict[str, bool],
    dependencies=[Depends(require_csrf)],
)
def resume_queue(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, bool]:
    setting = set_queue_paused(
        db,
        company_id=current_user.company_id,
        paused=False,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )
    return {"queue_paused": setting.queue_paused}


@router.post(
    "/{notification_id}/retry",
    response_model=NotificationOut,
    dependencies=[Depends(require_csrf)],
)
def retry_notification_endpoint(
    notification_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_TRIGGER))],
    db: Annotated[Session, Depends(get_db)],
) -> NotificationOut:
    try:
        notif = retry_failed_notification(
            db,
            company_id=current_user.company_id,
            notification_id=notification_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err

    party_name = db.execute(
        select(Party.display_name).where(Party.id == notif.party_id)
    ).scalar_one_or_none()
    contact = db.execute(
        select(PartyContact).where(PartyContact.id == notif.contact_id)
    ).scalar_one_or_none()
    return _serialize_notification(notif, party_name, _contact_address(contact, notif.channel))


@router.post(
    "/{notification_id}/cancel",
    response_model=NotificationOut,
    dependencies=[Depends(require_csrf)],
)
def cancel_notification_endpoint(
    notification_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_TRIGGER))],
    db: Annotated[Session, Depends(get_db)],
) -> NotificationOut:
    try:
        notif = cancel_queued_notification(
            db,
            company_id=current_user.company_id,
            notification_id=notification_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err

    party_name = db.execute(
        select(Party.display_name).where(Party.id == notif.party_id)
    ).scalar_one_or_none()
    contact = db.execute(
        select(PartyContact).where(PartyContact.id == notif.contact_id)
    ).scalar_one_or_none()
    return _serialize_notification(notif, party_name, _contact_address(contact, notif.channel))


@router.get("/{notification_id}", response_model=NotificationDetailOut)
def get_notification_detail(
    notification_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.NOTIFICATIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> NotificationDetailOut:
    row = db.execute(
        select(Notification, Party.display_name, PartyContact)
        .join(Party, Party.id == Notification.party_id)
        .join(PartyContact, PartyContact.id == Notification.contact_id)
        .where(
            Notification.id == notification_id,
            Notification.company_id == current_user.company_id,
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    notif, party_name, contact = row

    events = list(
        db.execute(
            select(DeliveryEvent)
            .where(
                DeliveryEvent.company_id == current_user.company_id,
                DeliveryEvent.notification_id == notif.id,
            )
            .order_by(DeliveryEvent.occurred_at.asc(), DeliveryEvent.id.asc())
        )
        .scalars()
        .all()
    )
    base = _serialize_notification(notif, party_name, _contact_address(contact, notif.channel))
    return NotificationDetailOut(
        **base.model_dump(),
        delivery_events=[DeliveryEventOut.model_validate(e) for e in events],
    )
