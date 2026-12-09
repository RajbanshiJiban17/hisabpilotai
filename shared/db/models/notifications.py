"""Policy, template, notification queue, delivery, approval, and exception ORM models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.db.base import (
    MYSQL_TABLE_ARGS,
    Base,
    PKIdType,
    TenantMixin,
    TimestampMixin,
    UTCDateTimeType,
    utc_now,
)
from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    DeliveryEventStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    LanguageCode,
    NotificationStatus,
    PolicyDecisionType,
    ReminderStage,
)


class Policy(Base, TenantMixin, TimestampMixin):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("company_id", "version", name="uq_policies_company_version"),
        Index("ix_policies_company_active", "company_id", "is_active"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rule_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)


class PolicyDecision(Base, TenantMixin):
    __tablename__ = "policy_decisions"
    __table_args__ = (
        Index("ix_policy_decisions_party_eval", "company_id", "party_id", "evaluated_at"),
        Index("ix_policy_decisions_invoice", "company_id", "invoice_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    policy_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("policies.id", ondelete="RESTRICT"), nullable=False
    )
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True
    )
    stage: Mapped[ReminderStage] = mapped_column(
        Enum(ReminderStage, native_enum=False, length=24), nullable=False
    )
    decision: Mapped[PolicyDecisionType] = mapped_column(
        Enum(PolicyDecisionType, native_enum=False, length=24), nullable=False
    )
    reasons_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    input_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(UTCDateTimeType, default=utc_now, nullable=False)


class MessageTemplate(Base, TenantMixin, TimestampMixin):
    __tablename__ = "message_templates"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "channel",
            "language",
            "stage",
            "version",
            name="uq_templates_unique",
        ),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    channel: Mapped[ChannelType] = mapped_column(
        Enum(ChannelType, native_enum=False, length=24), nullable=False
    )
    language: Mapped[LanguageCode] = mapped_column(
        Enum(LanguageCode, native_enum=False, length=8), nullable=False
    )
    stage: Mapped[ReminderStage] = mapped_column(
        Enum(ReminderStage, native_enum=False, length=24), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    approved_content: Mapped[str] = mapped_column(Text, nullable=False)
    is_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approved_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)


class Notification(Base, TenantMixin, TimestampMixin):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "idempotency_key", name="uq_notifications_company_idempotency"
        ),
        Index("ix_notifications_claim_queue", "status", "scheduled_at"),
        Index(
            "ix_notifications_queue_priority",
            "status",
            "scheduled_at",
            "priority",
            "id",
        ),
        Index("ix_notifications_company_party_status", "company_id", "party_id", "status"),
        Index("ix_notifications_company_created", "company_id", "created_at"),
        Index("ix_notifications_company_status_created", "company_id", "status", "created_at"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
    )
    contact_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("party_contacts.id", ondelete="RESTRICT"), nullable=False
    )
    policy_decision_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("policy_decisions.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_refs_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    channel: Mapped[ChannelType] = mapped_column(
        Enum(ChannelType, native_enum=False, length=24), nullable=False
    )
    stage: Mapped[ReminderStage] = mapped_column(
        Enum(ReminderStage, native_enum=False, length=24), nullable=False
    )
    language: Mapped[LanguageCode] = mapped_column(
        Enum(LanguageCode, native_enum=False, length=8), nullable=False
    )
    content_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    ai_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(UTCDateTimeType, nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(
        Enum(NotificationStatus, native_enum=False, length=24),
        nullable=False,
        default=NotificationStatus.QUEUED,
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    subject_snapshot: Mapped[str | None] = mapped_column(String(255), nullable=True)
    amount_npr_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    due_date_snapshot: Mapped[date | None] = mapped_column(Date, nullable=True)
    template_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("message_templates.id", ondelete="SET NULL"), nullable=True
    )
    provider_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    delivery_status: Mapped[DeliveryEventStatus | None] = mapped_column(
        Enum(DeliveryEventStatus, native_enum=False, length=24), nullable=True
    )
    failure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    is_consolidated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    paused_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)


class DeliveryEvent(Base, TenantMixin):
    __tablename__ = "delivery_events"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "provider_name",
            "webhook_event_id",
            name="uq_delivery_webhook_replay",
        ),
        Index("ix_delivery_events_notification", "company_id", "notification_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    webhook_event_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_status: Mapped[DeliveryEventStatus] = mapped_column(
        Enum(DeliveryEventStatus, native_enum=False, length=24), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTimeType, default=utc_now, nullable=False)
    payload_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class ApprovalTask(Base, TenantMixin, TimestampMixin):
    __tablename__ = "approval_tasks"
    __table_args__ = (
        UniqueConstraint("company_id", "notification_id", name="uq_approval_tasks_notification"),
        Index("ix_approval_tasks_company_decision", "company_id", "decision"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    trigger_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    assigned_to_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_by_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decision: Mapped[ApprovalDecision] = mapped_column(
        Enum(ApprovalDecision, native_enum=False, length=24),
        nullable=False,
        default=ApprovalDecision.PENDING,
    )
    edited_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    deferred_until: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    escalated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalated_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)


class ExceptionRecord(Base, TenantMixin, TimestampMixin):
    __tablename__ = "exceptions"
    __table_args__ = (
        Index("ix_exceptions_company_status_type", "company_id", "status", "exception_type"),
        Index("ix_exceptions_linked", "company_id", "linked_entity_type", "linked_entity_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    exception_type: Mapped[ExceptionType] = mapped_column(
        Enum(ExceptionType, native_enum=False, length=32), nullable=False
    )
    linked_entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    linked_entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[ExceptionSeverity] = mapped_column(
        Enum(ExceptionSeverity, native_enum=False, length=16),
        nullable=False,
        default=ExceptionSeverity.MEDIUM,
    )
    owner_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[ExceptionStatus] = mapped_column(
        Enum(ExceptionStatus, native_enum=False, length=24),
        nullable=False,
        default=ExceptionStatus.OPEN,
    )
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    escalated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalated_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    resolved_by_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)

    comments: Mapped[list[ExceptionComment]] = relationship(
        back_populates="exception", order_by="ExceptionComment.id.asc()"
    )


class ExceptionComment(Base, TenantMixin):
    __tablename__ = "exception_comments"
    __table_args__ = (
        Index("ix_exception_comments_exc", "company_id", "exception_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    exception_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("exceptions.id", ondelete="CASCADE"), nullable=False
    )
    author_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, default="comment")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTimeType, default=utc_now, nullable=False)

    exception: Mapped[ExceptionRecord] = relationship(back_populates="comments")


class DailySummary(Base, TenantMixin, TimestampMixin):
    __tablename__ = "daily_summaries"
    __table_args__ = (
        UniqueConstraint("company_id", "summary_date", name="uq_daily_summary_company_date"),
        Index("ix_daily_summary_company_date", "company_id", "summary_date"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    summary_date: Mapped[date] = mapped_column(Date, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(UTCDateTimeType, default=utc_now, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    narrative_text: Mapped[str] = mapped_column(Text, nullable=False)
    ai_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    email_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    email_recipient_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
