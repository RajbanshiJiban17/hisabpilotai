"""Add Day 5 messaging orchestrator, delivery tracking, and queue control columns.

Revision ID: 0004_day5_messaging_orchestrator
Revises: 0003_day3_receivables_exceptions
Create Date: 2026-12-06 22:15:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from migrations.idempotent import (
    add_column_if_missing,
    create_fk_if_missing,
    create_index_if_missing,
    drop_column_if_exists,
    drop_fk_if_exists,
    drop_index_if_exists,
)
from shared.db.base import PKIdType, UTCDateTimeType

revision: str = "0004_day5_messaging_orchestrator"
down_revision: str | Sequence[str] | None = "0003_day3_receivables_exceptions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    add_column_if_missing(
        "system_settings",
        sa.Column("queue_paused", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    add_column_if_missing(
        "system_settings",
        sa.Column("ai_drafts_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    add_column_if_missing(
        "notifications",
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("subject_snapshot", sa.String(length=255), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("amount_npr_snapshot", sa.Numeric(18, 2), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("due_date_snapshot", sa.Date(), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("template_id", PKIdType, nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("provider_name", sa.String(length=64), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("provider_reference", sa.String(length=128), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("delivery_status", sa.String(length=24), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("failure_reason", sa.String(length=500), nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("sent_at", UTCDateTimeType, nullable=True),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("is_consolidated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    add_column_if_missing(
        "notifications",
        sa.Column("paused_at", UTCDateTimeType, nullable=True),
    )
    create_fk_if_missing(
        "fk_notifications_template_id",
        "notifications",
        "message_templates",
        ["template_id"],
        ["id"],
        ondelete="SET NULL",
    )
    create_index_if_missing(
        "ix_notifications_queue_priority",
        "notifications",
        ["status", "scheduled_at", "priority", "id"],
    )


def downgrade() -> None:
    drop_index_if_exists("ix_notifications_queue_priority", "notifications")
    drop_fk_if_exists(
        "notifications", ["template_id"], preferred_name="fk_notifications_template_id"
    )
    drop_column_if_exists("notifications", "paused_at")
    drop_column_if_exists("notifications", "is_consolidated")
    drop_column_if_exists("notifications", "sent_at")
    drop_column_if_exists("notifications", "failure_reason")
    drop_column_if_exists("notifications", "delivery_status")
    drop_column_if_exists("notifications", "provider_reference")
    drop_column_if_exists("notifications", "provider_name")
    drop_column_if_exists("notifications", "template_id")
    drop_column_if_exists("notifications", "due_date_snapshot")
    drop_column_if_exists("notifications", "amount_npr_snapshot")
    drop_column_if_exists("notifications", "subject_snapshot")
    drop_column_if_exists("notifications", "priority")

    drop_column_if_exists("system_settings", "ai_drafts_enabled")
    drop_column_if_exists("system_settings", "queue_paused")
