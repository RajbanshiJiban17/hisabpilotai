"""Add Day 5 messaging orchestrator, delivery tracking, and queue control columns.

Revision ID: 0004_day5_messaging_orchestrator
Revises: 0003_day3_receivables_exceptions
Create Date: 2026-12-06 22:15:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from shared.db.base import PKIdType, UTCDateTimeType

revision: str = "0004_day5_messaging_orchestrator"
down_revision: str | Sequence[str] | None = "0003_day3_receivables_exceptions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "system_settings",
        sa.Column("queue_paused", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "system_settings",
        sa.Column("ai_drafts_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.add_column(
        "notifications",
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
    )
    op.add_column(
        "notifications",
        sa.Column("subject_snapshot", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("amount_npr_snapshot", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("due_date_snapshot", sa.Date(), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("template_id", PKIdType, nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("provider_name", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("provider_reference", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("delivery_status", sa.String(length=24), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("failure_reason", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("sent_at", UTCDateTimeType, nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("is_consolidated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "notifications",
        sa.Column("paused_at", UTCDateTimeType, nullable=True),
    )
    op.create_foreign_key(
        "fk_notifications_template_id",
        "notifications",
        "message_templates",
        ["template_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_notifications_queue_priority",
        "notifications",
        ["status", "scheduled_at", "priority", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_notifications_queue_priority", table_name="notifications")
    op.drop_constraint("fk_notifications_template_id", "notifications", type_="foreignkey")
    op.drop_column("notifications", "paused_at")
    op.drop_column("notifications", "is_consolidated")
    op.drop_column("notifications", "sent_at")
    op.drop_column("notifications", "failure_reason")
    op.drop_column("notifications", "delivery_status")
    op.drop_column("notifications", "provider_reference")
    op.drop_column("notifications", "provider_name")
    op.drop_column("notifications", "template_id")
    op.drop_column("notifications", "due_date_snapshot")
    op.drop_column("notifications", "amount_npr_snapshot")
    op.drop_column("notifications", "subject_snapshot")
    op.drop_column("notifications", "priority")

    op.drop_column("system_settings", "ai_drafts_enabled")
    op.drop_column("system_settings", "queue_paused")
