"""Core tenant, authentication, security, settings, and audit ORM models."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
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
    ChannelType,
    DataMode,
    SendMode,
    SystemJobStatus,
    UserRole,
)


class Company(Base, TimestampMixin):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kathmandu")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    weekly_off_day: Mapped[str] = mapped_column(String(16), nullable=False, default="SAT")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    policy_settings_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    users: Mapped[list[User]] = relationship(back_populates="company")
    system_setting: Mapped[SystemSetting | None] = relationship(back_populates="company")


class User(Base, TenantMixin, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("company_id", "email", name="uq_users_company_email"),
        Index("ix_users_company_role", "company_id", "role"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, native_enum=False, length=32),
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    totp_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)

    company: Mapped[Company] = relationship(back_populates="users")
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(back_populates="user")


class RefreshToken(Base, TenantMixin, TimestampMixin):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_refresh_tokens_hash"),
        Index("ix_refresh_tokens_company_user", "company_id", "user_id"),
        Index("ix_refresh_tokens_family", "family_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    family_id: Mapped[str] = mapped_column(String(36), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTimeType, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    replaced_by_id: Mapped[int | None] = mapped_column(PKIdType, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)

    user: Mapped[User] = relationship(back_populates="refresh_tokens")


class SystemSetting(Base, TenantMixin, TimestampMixin):
    __tablename__ = "system_settings"
    __table_args__ = (
        UniqueConstraint("company_id", name="uq_system_settings_company"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    data_mode: Mapped[DataMode] = mapped_column(
        Enum(DataMode, native_enum=False, length=16),
        nullable=False,
        default=DataMode.DEMO,
    )
    send_mode: Mapped[SendMode] = mapped_column(
        Enum(SendMode, native_enum=False, length=16),
        nullable=False,
        default=SendMode.DRY_RUN,
    )
    go_live_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    go_live_checklist_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    go_live_approved_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    go_live_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    pilot_allowlist_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    retention_policy_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    sync_agent_key_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    sync_agent_hmac_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_sync_time: Mapped[str] = mapped_column(String(5), nullable=False, default="02:00")
    stale_after_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=26)
    last_successful_import_at: Mapped[datetime | None] = mapped_column(
        UTCDateTimeType, nullable=True
    )
    last_agent_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    is_data_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    queue_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ai_drafts_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    company: Mapped[Company] = relationship(back_populates="system_setting")


class Holiday(Base, TenantMixin, TimestampMixin):
    __tablename__ = "holidays"
    __table_args__ = (
        UniqueConstraint("company_id", "holiday_date", name="uq_holidays_company_date"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_recurring: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ProviderCredential(Base, TenantMixin, TimestampMixin):
    __tablename__ = "provider_credentials"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "channel", "provider_name", name="uq_provider_cred_company_channel"
        ),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    channel: Mapped[ChannelType] = mapped_column(
        Enum(ChannelType, native_enum=False, length=24), nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_config: Mapped[str] = mapped_column(Text, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AuditChainHead(Base):
    """Per-company lock row serializing hash-chained inserts into append-only audit_events."""

    __tablename__ = "audit_chain_heads"

    company_id: Mapped[int] = mapped_column(
        PKIdType,
        ForeignKey("companies.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTimeType, default=utc_now, onupdate=utc_now, nullable=False
    )


class AuditEvent(Base, TenantMixin):
    """Append-only tamper-evident audit log (app DB user has SELECT, INSERT only)."""

    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("company_id", "seq", name="uq_audit_company_seq"),
        UniqueConstraint("company_id", "row_hash", name="uq_audit_company_hash"),
        Index("ix_audit_company_created", "company_id", "created_at"),
        Index("ix_audit_company_entity", "company_id", "entity_type", "entity_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    before_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    after_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTimeType, default=utc_now, nullable=False)


class SystemJob(Base, TenantMixin, TimestampMixin):
    __tablename__ = "system_jobs"
    __table_args__ = (
        UniqueConstraint("company_id", "job_type", name="uq_system_jobs_company_type"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    schedule: Mapped[str] = mapped_column(String(64), nullable=False)
    run_status: Mapped[SystemJobStatus] = mapped_column(
        Enum(SystemJobStatus, native_enum=False, length=24),
        nullable=False,
        default=SystemJobStatus.IDLE,
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    last_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
