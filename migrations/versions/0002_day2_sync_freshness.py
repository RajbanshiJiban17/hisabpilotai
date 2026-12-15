"""Add sync freshness tracking to system_settings and stored_file_path to import_jobs.

Revision ID: 0002_day2_sync_freshness
Revises: 0001_initial_schema
Create Date: 2026-12-04 23:30:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from migrations.idempotent import add_column_if_missing, drop_column_if_exists
from shared.db.base import UTCDateTimeType

revision: str = "0002_day2_sync_freshness"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    add_column_if_missing(
        "system_settings",
        sa.Column(
            "expected_sync_time", sa.String(length=5), nullable=False, server_default="02:00"
        ),
    )
    add_column_if_missing(
        "system_settings",
        sa.Column("stale_after_hours", sa.Integer(), nullable=False, server_default="26"),
    )
    add_column_if_missing(
        "system_settings",
        sa.Column("last_successful_import_at", UTCDateTimeType, nullable=True),
    )
    add_column_if_missing(
        "system_settings",
        sa.Column("last_agent_heartbeat_at", UTCDateTimeType, nullable=True),
    )
    add_column_if_missing(
        "system_settings",
        sa.Column("is_data_stale", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    add_column_if_missing(
        "import_jobs",
        sa.Column("stored_file_path", sa.String(length=500), nullable=True),
    )


def downgrade() -> None:
    drop_column_if_exists("import_jobs", "stored_file_path")
    drop_column_if_exists("system_settings", "is_data_stale")
    drop_column_if_exists("system_settings", "last_agent_heartbeat_at")
    drop_column_if_exists("system_settings", "last_successful_import_at")
    drop_column_if_exists("system_settings", "stale_after_hours")
    drop_column_if_exists("system_settings", "expected_sync_time")
