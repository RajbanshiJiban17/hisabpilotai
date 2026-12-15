"""Add Day 3 party merge reviews, reconciliation metadata, and exception history.

Revision ID: 0003_day3_receivables_exceptions
Revises: 0002_day2_sync_freshness
Create Date: 2026-12-05 00:45:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.idempotent import (
    add_column_if_missing,
    create_fk_if_missing,
    create_index_if_missing,
    create_table_if_missing,
    drop_column_if_exists,
    drop_fk_if_exists,
    drop_table_if_exists,
)
from shared.db.base import PKIdType, UTCDateTimeType

revision: str = "0003_day3_receivables_exceptions"
down_revision: str | Sequence[str] | None = "0002_day2_sync_freshness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    add_column_if_missing(
        "parties",
        sa.Column("merged_into_party_id", PKIdType, nullable=True),
    )
    create_fk_if_missing(
        "fk_parties_merged_into_party_id",
        "parties",
        "parties",
        ["merged_into_party_id"],
        ["id"],
        ondelete="SET NULL",
    )

    create_table_if_missing(
        "party_merge_reviews",
        sa.Column("id", PKIdType, primary_key=True, autoincrement=True),
        sa.Column(
            "company_id",
            PKIdType,
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "primary_party_id",
            PKIdType,
            sa.ForeignKey("parties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "candidate_party_id",
            PKIdType,
            sa.ForeignKey("parties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("similarity_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column(
            "reviewed_by_user_id",
            PKIdType,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolution_reason", sa.String(length=500), nullable=True),
        sa.Column("reviewed_at", UTCDateTimeType, nullable=True),
        sa.Column("created_at", UTCDateTimeType, nullable=False),
        sa.Column("updated_at", UTCDateTimeType, nullable=False),
        sa.UniqueConstraint(
            "company_id",
            "primary_party_id",
            "candidate_party_id",
            name="uq_party_merge_pair",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    create_index_if_missing(
        "ix_party_merge_company_status",
        "party_merge_reviews",
        ["company_id", "status"],
    )

    add_column_if_missing(
        "invoices",
        sa.Column("busy_pending_amount", sa.Numeric(18, 2), nullable=True),
    )
    add_column_if_missing(
        "invoices",
        sa.Column("dispute_reason", sa.String(length=500), nullable=True),
    )
    add_column_if_missing(
        "invoices",
        sa.Column("disputed_at", UTCDateTimeType, nullable=True),
    )
    op.execute(sa.text("UPDATE invoices SET busy_pending_amount = outstanding_amount"))

    add_column_if_missing(
        "payments",
        sa.Column("is_advance", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    add_column_if_missing(
        "payments",
        sa.Column("confidence_level", sa.String(length=16), nullable=True),
    )
    add_column_if_missing(
        "payments",
        sa.Column("reconciliation_notes", sa.String(length=500), nullable=True),
    )

    add_column_if_missing(
        "payment_allocations",
        sa.Column("confidence_level", sa.String(length=16), nullable=False, server_default="exact"),
    )
    add_column_if_missing(
        "payment_allocations",
        sa.Column("notes", sa.String(length=500), nullable=True),
    )
    add_column_if_missing(
        "payment_allocations",
        sa.Column("created_by_user_id", PKIdType, nullable=True),
    )
    create_fk_if_missing(
        "fk_allocations_created_by_user_id",
        "payment_allocations",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    add_column_if_missing(
        "exceptions",
        sa.Column("resolution_reason", sa.String(length=255), nullable=True),
    )
    add_column_if_missing(
        "exceptions",
        sa.Column("escalated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    add_column_if_missing(
        "exceptions",
        sa.Column("escalated_at", UTCDateTimeType, nullable=True),
    )
    add_column_if_missing(
        "exceptions",
        sa.Column("resolved_by_user_id", PKIdType, nullable=True),
    )
    create_fk_if_missing(
        "fk_exceptions_resolved_by_user_id",
        "exceptions",
        "users",
        ["resolved_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    create_table_if_missing(
        "exception_comments",
        sa.Column("id", PKIdType, primary_key=True, autoincrement=True),
        sa.Column(
            "company_id",
            PKIdType,
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "exception_id",
            PKIdType,
            sa.ForeignKey("exceptions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "author_user_id",
            PKIdType,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=32), nullable=False, server_default="comment"),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", UTCDateTimeType, nullable=False),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    create_index_if_missing(
        "ix_exception_comments_exc",
        "exception_comments",
        ["company_id", "exception_id"],
    )


def downgrade() -> None:
    drop_table_if_exists("exception_comments")

    drop_fk_if_exists(
        "exceptions", ["resolved_by_user_id"], preferred_name="fk_exceptions_resolved_by_user_id"
    )
    drop_column_if_exists("exceptions", "resolved_by_user_id")
    drop_column_if_exists("exceptions", "escalated_at")
    drop_column_if_exists("exceptions", "escalated")
    drop_column_if_exists("exceptions", "resolution_reason")

    drop_fk_if_exists(
        "payment_allocations",
        ["created_by_user_id"],
        preferred_name="fk_allocations_created_by_user_id",
    )
    drop_column_if_exists("payment_allocations", "created_by_user_id")
    drop_column_if_exists("payment_allocations", "notes")
    drop_column_if_exists("payment_allocations", "confidence_level")

    drop_column_if_exists("payments", "reconciliation_notes")
    drop_column_if_exists("payments", "confidence_level")
    drop_column_if_exists("payments", "is_advance")

    drop_column_if_exists("invoices", "disputed_at")
    drop_column_if_exists("invoices", "dispute_reason")
    drop_column_if_exists("invoices", "busy_pending_amount")

    drop_table_if_exists("party_merge_reviews")

    drop_fk_if_exists(
        "parties", ["merged_into_party_id"], preferred_name="fk_parties_merged_into_party_id"
    )
    drop_column_if_exists("parties", "merged_into_party_id")
