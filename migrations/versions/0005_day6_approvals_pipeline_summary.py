"""Add Day 6 approval escalation, system job metrics, and daily owner summaries.

Revision ID: 0005_day6_approvals_pipeline_summary
Revises: 0004_day5_messaging_orchestrator
Create Date: 2026-12-07 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from shared.db.base import PKIdType, UTCDateTimeType

revision: str = "0005_day6_approvals_summary"
down_revision: str | Sequence[str] | None = "0004_day5_messaging_orchestrator"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "system_jobs",
        sa.Column("last_duration_ms", sa.Integer(), nullable=True),
    )
    op.add_column(
        "system_jobs",
        sa.Column("last_result_json", sa.JSON(), nullable=True),
    )

    op.add_column(
        "approval_tasks",
        sa.Column("expires_at", UTCDateTimeType, nullable=True),
    )
    op.add_column(
        "approval_tasks",
        sa.Column("escalated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "approval_tasks",
        sa.Column("escalated_at", UTCDateTimeType, nullable=True),
    )

    op.create_table(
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
    op.create_index(
        "ix_daily_summary_company_date",
        "daily_summaries",
        ["company_id", "summary_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_daily_summary_company_date", table_name="daily_summaries")
    op.drop_table("daily_summaries")

    op.drop_column("approval_tasks", "escalated_at")
    op.drop_column("approval_tasks", "escalated")
    op.drop_column("approval_tasks", "expires_at")

    op.drop_column("system_jobs", "last_result_json")
    op.drop_column("system_jobs", "last_duration_ms")
