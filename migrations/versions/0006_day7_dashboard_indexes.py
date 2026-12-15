"""Add Day 7 composite indexes for fast owner dashboard aggregation & 10k+ invoice queries.

Revision ID: 0006_day7_dashboard_indexes
Revises: 0005_day6_approvals_summary
Create Date: 2026-12-08 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from migrations.idempotent import create_index_if_missing, drop_index_if_exists

revision: str = "0006_day7_dashboard_indexes"
down_revision: str | Sequence[str] | None = "0005_day6_approvals_summary"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    create_index_if_missing(
        "ix_parties_company_status_code",
        "parties",
        ["company_id", "status", "busy_party_code"],
    )
    create_index_if_missing(
        "ix_invoices_company_status_due",
        "invoices",
        ["company_id", "status", "due_date"],
    )
    create_index_if_missing(
        "ix_invoices_company_outstanding",
        "invoices",
        ["company_id", "outstanding_amount", "due_date"],
    )
    create_index_if_missing(
        "ix_invoices_company_invno",
        "invoices",
        ["company_id", "invoice_number"],
    )
    create_index_if_missing(
        "ix_notifications_company_created",
        "notifications",
        ["company_id", "created_at"],
    )
    create_index_if_missing(
        "ix_notifications_company_status_created",
        "notifications",
        ["company_id", "status", "created_at"],
    )


def downgrade() -> None:
    drop_index_if_exists("ix_notifications_company_status_created", "notifications")
    drop_index_if_exists("ix_notifications_company_created", "notifications")
    drop_index_if_exists("ix_invoices_company_invno", "invoices")
    drop_index_if_exists("ix_invoices_company_outstanding", "invoices")
    drop_index_if_exists("ix_invoices_company_status_due", "invoices")
    drop_index_if_exists("ix_parties_company_status_code", "parties")
