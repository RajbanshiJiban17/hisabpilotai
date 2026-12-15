"""Add covering index on invoices for sub-100ms owner dashboard aggregations."""

from __future__ import annotations

from migrations.idempotent import create_index_if_missing, drop_index_if_exists

revision = "0007_dashboard_covering_index"
down_revision = "0006_day7_dashboard_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_index_if_missing(
        "ix_invoices_dashboard_cover",
        "invoices",
        [
            "company_id",
            "outstanding_amount",
            "status",
            "due_date_missing",
            "due_date",
            "party_id",
        ],
    )


def downgrade() -> None:
    drop_index_if_exists("ix_invoices_dashboard_cover", "invoices")
