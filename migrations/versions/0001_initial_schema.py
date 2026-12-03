"""Initial MySQL 8.0 schema for HisabPilot AI (all proposal + security entities).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-04 00:55:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
from sqlalchemy.engine import Connection

import shared.db.models  # noqa: F401
from shared.db.base import Base

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind: Connection = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind: Connection = op.get_bind()
    Base.metadata.drop_all(bind=bind, checkfirst=True)
