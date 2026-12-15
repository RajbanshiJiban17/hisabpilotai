"""Add Day 6 approval escalation, system job metrics, and daily owner summaries.

Revision ID: 0005_day6_approvals_pipeline_summary
Revises: 0004_day5_messaging_orchestrator
Create Date: 2026-12-07 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from migrations.idempotent import (
    add_column_if_missing,
    create_index_if_missing,
    create_table_if_missing,
    drop_column_if_exists,
    drop_index_if_exists,
    drop_table_if_exists,
)
from shared.db.base import PKIdType, UTCDateTimeType

revision: str = "0005_day6_approvals_summary"
down_revision: str | Sequence[str] | None = "0004_day5_messaging_orchestrator"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    add_column_if_missing(
        "system_jobs",
        sa.Column("last_duration_ms", sa.Integer(), nullable=True),
    )
    add_column_if_missing(
        "system_jobs",
        sa.Column("last_result_json", sa.JSON(), nullable=True),
    )

    add_column_if_missing(
        "approval_tasks",
        sa.Column("expires_at", UTCDateTimeType, nullable=True),
    )
    add_column_if_missing(
        "approval_tasks",
        sa.Column("escalated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    add_column_if_missing(
        "approval_tasks",
        sa.Column("escalated_at", UTCDateTimeType, nullable=True),
    )

    create_table_if_missing(
        "daily_summaries",
        sa.Column("id", PKIdType, primary_key=True, autoincrement=True),
        sa.Column(
            "company_id",
            PKIdType,
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("summary_date", sa.Date(), nullable=False),
        sa.Column("generated_at", UTCDateTimeType, nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("narrative_text", sa.Text(), nullable=False),
        sa.Column("ai_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("email_sent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("email_recipient_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_reference", sa.String(length=128), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", UTCDateTimeType, nullable=False),
        sa.Column("updated_at", UTCDateTimeType, nullable=False),
        sa.UniqueConstraint("company_id", "summary_date", name="uq_daily_summary_company_date"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    create_index_if_missing(
        "ix_daily_summary_company_date",
        "daily_summaries",
        ["company_id", "summary_date"],
    )


def downgrade() -> None:
    drop_index_if_exists("ix_daily_summary_company_date", "daily_summaries")
    drop_table_if_exists("daily_summaries")

    drop_column_if_exists("approval_tasks", "escalated_at")
    drop_column_if_exists("approval_tasks", "escalated")
    drop_column_if_exists("approval_tasks", "expires_at")

    drop_column_if_exists("system_jobs", "last_result_json")
    drop_column_if_exists("system_jobs", "last_duration_ms")
