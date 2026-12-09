"""Add Day 7 composite indexes for fast owner dashboard aggregation & 10k+ invoice queries.

Revision ID: 0006_day7_dashboard_indexes
Revises: 0005_day6_approvals_summary
Create Date: 2026-12-08 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_day7_dashboard_indexes"
down_revision: str | Sequence[str] | None = "0005_day6_approvals_summary"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_parties_company_status_code",
        "parties",
        ["company_id", "status", "busy_party_code"],
    )
    op.create_index(
        "ix_invoices_company_status_due",
        "invoices",
        ["company_id", "status", "due_date"],
    )
    op.create_index(
        "ix_invoices_company_outstanding",
        "invoices",
        ["company_id", "outstanding_amount", "due_date"],
    )
    op.create_index(
        "ix_invoices_company_invno",
        "invoices",
        ["company_id", "invoice_number"],
    )
    op.create_index(
        "ix_notifications_company_created",
        "notifications",
        ["company_id", "created_at"],
    )
    op.create_index(
        "ix_notifications_company_status_created",
        "notifications",
        ["company_id", "status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_notifications_company_status_created", table_name="notifications")
    op.drop_index("ix_notifications_company_created", table_name="notifications")
    op.drop_index("ix_invoices_company_invno", table_name="invoices")
    op.drop_index("ix_invoices_company_outstanding", table_name="invoices")
    op.drop_index("ix_invoices_company_status_due", table_name="invoices")
    op.drop_index("ix_parties_company_status_code", table_name="parties")
