"""Pydantic v2 schemas for Day 6 approvals, suppression, daily pipeline, summary, & health."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    ConsentStatus,
    LanguageCode,
    NotificationStatus,
    ReminderStage,
    SendMode,
    SystemJobStatus,
)
from shared.schemas.common import APIModel, MoneyString


class PriorReminderHistoryItem(APIModel):
    notification_id: int
    stage: ReminderStage
    channel: ChannelType
    status: NotificationStatus
    amount_npr: MoneyString | None
    sent_at: datetime | None
    created_at: datetime


class ApprovalTaskOut(APIModel):
    id: int
    company_id: int
    notification_id: int
    trigger_reason: str
    assigned_to_user_id: int | None
    assigned_to_name: str | None = None
    decided_by_user_id: int | None
    decided_by_name: str | None = None
    decision: ApprovalDecision
    edited_content: str | None
    comments: str | None
    deferred_until: datetime | None
    decided_at: datetime | None
    expires_at: datetime | None
    escalated: bool
    escalated_at: datetime | None
    is_expired: bool = False
    created_at: datetime

    # Linked notification & party facts
    party_id: int
    party_name: str
    party_code: str
    invoice_refs: list[str]
    amount_npr: MoneyString | None
    due_date: date | None
    channel: ChannelType
    stage: ReminderStage
    language: LanguageCode
    subject_snapshot: str | None
    proposed_content: str
    notification_status: NotificationStatus
    prior_history: list[PriorReminderHistoryItem] = Field(default_factory=list)


class ApprovalAssignRequest(APIModel):
    assigned_to_user_id: int


class ApprovalDecisionRequest(APIModel):
    action: Literal["approve", "edit_approve", "reject", "defer"]
    edited_content: str | None = Field(default=None, max_length=4000)
    comments: str | None = Field(default=None, max_length=1000)
    deferred_until: datetime | None = None


class ApprovalEscalateResponse(APIModel):
    company_id: int
    escalated_count: int


class ContactSuppressionRequest(APIModel):
    opted_out: bool
    consent_status: ConsentStatus
    reason: str = Field(min_length=3, max_length=500)
    review_date: date | None = None


class PipelineStageResultOut(APIModel):
    stage: str
    job_type: str
    status: SystemJobStatus
    duration_ms: int
    metrics: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class DailyPipelineRunResponse(APIModel):
    company_id: int
    as_of_utc: datetime
    overall_status: SystemJobStatus
    stages: list[PipelineStageResultOut]
    summary_id: int | None = None


class SystemJobOut(APIModel):
    id: int
    company_id: int
    job_type: str
    schedule: str
    run_status: SystemJobStatus
    retry_count: int
    last_error: str | None
    last_run_at: datetime | None
    next_run_at: datetime | None
    last_duration_ms: int | None
    last_result_json: dict[str, Any] | None


class DailySummaryOut(APIModel):
    id: int
    company_id: int
    summary_date: date
    generated_at: datetime
    metrics_json: dict[str, Any]
    narrative_text: str
    ai_used: bool
    email_sent: bool
    email_recipient_count: int
    provider_reference: str | None
    is_read: bool


class DailySummaryGenerateRequest(APIModel):
    summary_date: date | None = None
    send_email: bool = True
    use_ai: bool = True


class OperationalAlertOut(APIModel):
    code: str
    severity: Literal["warning", "critical"]
    title: str
    detail: str
    triggered_at: datetime


class DetailedHealthComponentOut(APIModel):
    name: str
    status: Literal["ok", "warning", "unavailable"]
    detail: str
    meta: dict[str, Any] = Field(default_factory=dict)


class DetailedHealthResponse(APIModel):
    overall_status: Literal["ok", "degraded", "unhealthy"]
    checked_at: datetime
    data_mode: str
    send_mode: SendMode
    stale_data_alert: bool
    failed_job_alert: bool = False
    alerts: list[OperationalAlertOut] = Field(default_factory=list)
    components: list[DetailedHealthComponentOut]
    recent_jobs: list[SystemJobOut] = Field(default_factory=list)
