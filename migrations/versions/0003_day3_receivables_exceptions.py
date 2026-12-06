"""Add Day 3 party merge reviews, reconciliation metadata, and exception history.

Revision ID: 0003_day3_receivables_exceptions
Revises: 0002_day2_sync_freshness
Create Date: 2026-12-05 00:45:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from shared.db.base import PKIdType, UTCDateTimeType

revision: str = "0003_day3_receivables_exceptions"
down_revision: str | Sequence[str] | None = "0002_day2_sync_freshness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "parties",
        sa.Column("merged_into_party_id", PKIdType, nullable=True),
    )
    op.create_foreign_key(
        "fk_parties_merged_into_party_id",
        "parties",
        "parties",
        ["merged_into_party_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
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
    op.create_index(
        "ix_party_merge_company_status",
        "party_merge_reviews",
        ["company_id", "status"],
    )

    op.add_column(
        "invoices",
        sa.Column("busy_pending_amount", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "invoices",
        sa.Column("dispute_reason", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "invoices",
        sa.Column("disputed_at", UTCDateTimeType, nullable=True),
    )
    op.execute(sa.text("UPDATE invoices SET busy_pending_amount = outstanding_amount"))

    op.add_column(
        "payments",
        sa.Column("is_advance", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "payments",
        sa.Column("confidence_level", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("reconciliation_notes", sa.String(length=500), nullable=True),
    )

    op.add_column(
        "payment_allocations",
        sa.Column("confidence_level", sa.String(length=16), nullable=False, server_default="exact"),
    )
    op.add_column(
        "payment_allocations",
        sa.Column("notes", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "payment_allocations",
        sa.Column("created_by_user_id", PKIdType, nullable=True),
    )
    op.create_foreign_key(
        "fk_allocations_created_by_user_id",
        "payment_allocations",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "exceptions",
        sa.Column("resolution_reason", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "exceptions",
        sa.Column("escalated", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "exceptions",
        sa.Column("escalated_at", UTCDateTimeType, nullable=True),
    )
    op.add_column(
        "exceptions",
        sa.Column("resolved_by_user_id", PKIdType, nullable=True),
    )
    op.create_foreign_key(
        "fk_exceptions_resolved_by_user_id",
        "exceptions",
        "users",
        ["resolved_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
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
    op.create_index(
        "ix_exception_comments_exc",
        "exception_comments",
        ["company_id", "exception_id"],
    )


def downgrade() -> None:
    op.drop_table("exception_comments")

    op.drop_constraint("fk_exceptions_resolved_by_user_id", "exceptions", type_="foreignkey")
    op.drop_column("exceptions", "resolved_by_user_id")
    op.drop_column("exceptions", "escalated_at")
    op.drop_column("exceptions", "escalated")
    op.drop_column("exceptions", "resolution_reason")

    op.drop_constraint(
        "fk_allocations_created_by_user_id", "payment_allocations", type_="foreignkey"
    )
    op.drop_column("payment_allocations", "created_by_user_id")
    op.drop_column("payment_allocations", "notes")
    op.drop_column("payment_allocations", "confidence_level")

    op.drop_column("payments", "reconciliation_notes")
    op.drop_column("payments", "confidence_level")
    op.drop_column("payments", "is_advance")

    op.drop_column("invoices", "disputed_at")
    op.drop_column("invoices", "dispute_reason")
    op.drop_column("invoices", "busy_pending_amount")

    op.drop_table("party_merge_reviews")

    op.drop_constraint("fk_parties_merged_into_party_id", "parties", type_="foreignkey")
    op.drop_column("parties", "merged_into_party_id")
