"""SQLAlchemy 2.0 declarative base, MySQL 8 InnoDB/utf8mb4 types, and mixins."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, Numeric
from sqlalchemy.dialects.mysql import BIGINT as MYSQL_BIGINT
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

PKIdType = (
    BigInteger()
    .with_variant(MYSQL_BIGINT(unsigned=True), "mysql")
    .with_variant(Integer(), "sqlite")
)

UTCDateTimeType = DateTime(timezone=True).with_variant(MYSQL_DATETIME(fsp=6), "mysql")

MoneyType = Numeric(18, 2, asdecimal=True)

MYSQL_TABLE_ARGS: dict[str, str] = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Typed declarative base for all HisabPilot AI ORM models."""

    __table_args__: dict[str, str] | tuple[Any, ...] = MYSQL_TABLE_ARGS


class TimestampMixin:
    """Standard UTC created_at and updated_at columns."""

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTimeType,
        default=utc_now,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTimeType,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


class TenantMixin:
    """Enforces company_id scoping on every tenant-owned table."""

    company_id: Mapped[int] = mapped_column(
        PKIdType,
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


ZERO_DECIMAL = Decimal("0.00")
