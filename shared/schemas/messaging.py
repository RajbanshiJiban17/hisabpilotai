"""Pydantic v2 schemas for Day 5 templates, AI drafts, queue orchestration, and webhooks."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import Field

from shared.db.models.enums import (
    ChannelType,
    DeliveryEventStatus,
    LanguageCode,
    NotificationStatus,
    ReminderStage,
    SendMode,
)
from shared.schemas.common import APIModel, MoneyString


class TemplateOut(APIModel):
    id: int
    company_id: int
    channel: ChannelType
    language: LanguageCode
    stage: ReminderStage
    version: int
    subject: str | None
    approved_content: str
    is_approved: bool
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime


class TemplateCreateRequest(APIModel):
    channel: ChannelType
    language: LanguageCode
    stage: ReminderStage
    subject: str | None = Field(default=None, max_length=255)
    content: str = Field(min_length=20, max_length=4000)
    approve_immediately: bool = False


class GroundedFacts(APIModel):
    company_name: str = Field(min_length=2, max_length=200)
    customer_name: str = Field(min_length=1, max_length=200)
    amount_npr: Decimal = Field(
        gt=Decimal("0.00"), le=Decimal("999999999999.99"), allow_inf_nan=False
    )
    currency: str = Field(default="NPR", min_length=3, max_length=3)
    invoice_refs: list[str] = Field(min_length=1)
    due_date: date
    stage: ReminderStage
    language: LanguageCode = LanguageCode.EN
    tone: str = "polite_clear"


class TemplatePreviewRequest(APIModel):
    channel: ChannelType
    language: LanguageCode
    stage: ReminderStage
    facts: GroundedFacts
    use_ai_draft: bool = False
    candidate_ai_text: str | None = None


class AIDraftValidationResult(APIModel):
    is_valid: bool
    errors: list[str] = Field(default_factory=list)
    matched_rules: list[str] = Field(default_factory=list)


class TemplatePreviewResponse(APIModel):
    template_id: int
    template_version: int
    subject: str | None
    rendered_text: str
    ai_enabled_effective: bool
    ai_used: bool
    fallback_used: bool
    validation: AIDraftValidationResult


class DeliveryEventOut(APIModel):
    id: int
    notification_id: int
    provider_name: str
    provider_reference: str | None
    webhook_event_id: str | None
    event_status: DeliveryEventStatus
    occurred_at: datetime
    payload_summary_json: dict[str, Any]


class NotificationOut(APIModel):
    id: int
    company_id: int
    party_id: int
    party_name: str | None = None
    contact_id: int
    recipient: str | None = None
    policy_decision_id: int
    invoice_refs_json: list[str]
    channel: ChannelType
    stage: ReminderStage
    language: LanguageCode
    subject_snapshot: str | None
    content_snapshot: str
    amount_npr_snapshot: MoneyString | None
    due_date_snapshot: date | None
    template_id: int | None
    ai_used: bool
    idempotency_key: str
    priority: int
    scheduled_at: datetime
    status: NotificationStatus
    delivery_status: DeliveryEventStatus | None
    provider_name: str | None
    provider_reference: str | None
    failure_reason: str | None
    retry_count: int
    next_retry_at: datetime | None
    sent_at: datetime | None
    is_consolidated: bool
    created_at: datetime


class NotificationDetailOut(NotificationOut):
    delivery_events: list[DeliveryEventOut] = Field(default_factory=list)


class SandboxInboxItemOut(APIModel):
    delivery_event_id: int
    notification_id: int
    party_id: int
    party_name: str | None = None
    channel: ChannelType
    stage: ReminderStage
    language: LanguageCode
    recipient: str
    subject: str | None
    body: str
    invoice_refs: list[str]
    amount_npr: MoneyString | None
    provider_name: str
    provider_reference: str | None
    event_status: DeliveryEventStatus
    occurred_at: datetime


class QueueStatusOut(APIModel):
    company_id: int
    send_mode: SendMode
    effective_send_mode: SendMode
    go_live_approved: bool
    queue_paused: bool
    ai_enabled_global: bool
    ai_drafts_enabled_company: bool
    counts_by_status: dict[str, int]
    counts_by_delivery_status: dict[str, int]
    rate_limits_per_minute: dict[str, int]


class EnqueueNotificationsResponse(APIModel):
    company_id: int
    policy_version: int
    evaluated_count: int
    enqueued_queued_count: int
    enqueued_approval_count: int
    skipped_duplicate_count: int
    consolidated_parties_count: int


class ProcessQueueResponse(APIModel):
    company_id: int
    queue_paused: bool
    recovered_stale_locks: int
    claimed_count: int
    sent_count: int
    blocked_count: int
    retried_count: int
    dead_letter_count: int
    rate_limited_count: int
    skipped_duplicate_send_count: int


class ProviderConfigOut(APIModel):
    channel: ChannelType
    provider_name: str
    is_active: bool
    key_version: int
    has_secret: bool
    public_config: dict[str, Any]
    updated_at: datetime


class ProviderConfigUpsertRequest(APIModel):
    channel: ChannelType
    provider_name: str = Field(min_length=2, max_length=64)
    is_active: bool = True
    public_config: dict[str, Any] = Field(default_factory=dict)
    secret_config: dict[str, str] = Field(default_factory=dict)


class WebhookEventPayload(APIModel):
    webhook_event_id: str = Field(min_length=2, max_length=128)
    provider_reference: str = Field(min_length=2, max_length=128)
    status: str = Field(min_length=2, max_length=32)
    occurred_at: datetime | None = None
    reason: str | None = Field(default=None, max_length=255)
    raw_meta: dict[str, Any] = Field(default_factory=dict)


class WebhookProcessResponse(APIModel):
    accepted: bool
    duplicate: bool
    notification_id: int | None
    delivery_status: DeliveryEventStatus | None
    notification_status: NotificationStatus | None


class DiagnosticBlockerOut(APIModel):
    code: str
    severity: str
    title_en: str
    title_ne: str
    detail_en: str
    detail_ne: str


class MessagingDiagnosisOut(APIModel):
    company_id: int
    env_send_mode: SendMode
    company_send_mode: SendMode
    effective_send_mode: SendMode
    go_live_approved: bool
    queue_paused: bool
    is_data_stale: bool
    is_quiet_hours_now: bool
    timezone: str
    local_time_str: str
    configured_channels: list[str]
    counts_by_status: dict[str, int]
    blockers: list[DiagnosticBlockerOut]
    can_send_sandbox: bool
    can_send_live: bool


class TestSendRequest(APIModel):
    channel: ChannelType
    recipient: str = Field(min_length=3, max_length=255)
    message: str = Field(
        default="HisabPilot AI test delivery: your reminder channel configuration is working.",
        min_length=5,
        max_length=1500,
    )
    subject: str | None = Field(default="HisabPilot AI Test Message", max_length=200)
    use_live_provider: bool = True


class TestSendResult(APIModel):
    channel: ChannelType
    recipient: str
    mode_used: SendMode
    provider_name: str
    delivery_status: DeliveryEventStatus
    provider_reference: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    sent_at: datetime
