"""Receivables, party/contact, mapping, import, invoice, payment, and adjustment ORM models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.db.base import (
    MYSQL_TABLE_ARGS,
    ZERO_DECIMAL,
    Base,
    MoneyType,
    PKIdType,
    TenantMixin,
    TimestampMixin,
    UTCDateTimeType,
)
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationMethod,
    AllocationStatus,
    ChannelType,
    ConfidenceLevel,
    ConsentStatus,
    DatasetType,
    ImportStatus,
    InvoiceStatus,
    IssueResolutionStatus,
    LanguageCode,
    MergeReviewStatus,
    PartyStatus,
    PaymentStatus,
)


class Party(Base, TenantMixin, TimestampMixin):
    __tablename__ = "parties"
    __table_args__ = (
        UniqueConstraint("company_id", "busy_party_code", name="uq_parties_company_busy_code"),
        Index("ix_parties_company_norm_name", "company_id", "normalized_name"),
        Index("ix_parties_company_status_code", "company_id", "status", "busy_party_code"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    busy_party_code: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    segment: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credit_limit: Mapped[Decimal] = mapped_column(MoneyType, nullable=False, default=ZERO_DECIMAL)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    account_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    merged_into_party_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[PartyStatus] = mapped_column(
        Enum(PartyStatus, native_enum=False, length=24),
        nullable=False,
        default=PartyStatus.ACTIVE,
    )

    contacts: Mapped[list[PartyContact]] = relationship(back_populates="party")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="party")


class PartyMergeReview(Base, TenantMixin, TimestampMixin):
    __tablename__ = "party_merge_reviews"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "primary_party_id",
            "candidate_party_id",
            name="uq_party_merge_pair",
        ),
        Index("ix_party_merge_company_status", "company_id", "status"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    primary_party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
    )
    candidate_party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
    )
    similarity_score: Mapped[Decimal] = mapped_column(Numeric(5, 4, asdecimal=True), nullable=False)
    status: Mapped[MergeReviewStatus] = mapped_column(
        Enum(MergeReviewStatus, native_enum=False, length=24),
        nullable=False,
        default=MergeReviewStatus.PENDING,
    )
    reviewed_by_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolution_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)


class PartyContact(Base, TenantMixin, TimestampMixin):
    __tablename__ = "party_contacts"
    __table_args__ = (
        Index("ix_party_contacts_company_party", "company_id", "party_id"),
        Index("ix_party_contacts_company_phone", "company_id", "phone_e164"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
    )
    contact_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    phone_e164: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_mobile_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_landline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    preferred_channel: Mapped[ChannelType] = mapped_column(
        Enum(ChannelType, native_enum=False, length=24),
        nullable=False,
        default=ChannelType.WHATSAPP,
    )
    preferred_language: Mapped[LanguageCode] = mapped_column(
        Enum(LanguageCode, native_enum=False, length=8),
        nullable=False,
        default=LanguageCode.EN,
    )
    consent_status: Mapped[ConsentStatus] = mapped_column(
        Enum(ConsentStatus, native_enum=False, length=24),
        nullable=False,
        default=ConsentStatus.PENDING,
    )
    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    party: Mapped[Party] = relationship(back_populates="contacts")


class DoNotContact(Base, TenantMixin, TimestampMixin):
    __tablename__ = "do_not_contacts"
    __table_args__ = (
        Index("ix_dnc_company_party_active", "company_id", "party_id", "active"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="CASCADE"), nullable=False
    )
    contact_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("party_contacts.id", ondelete="SET NULL"), nullable=True
    )
    channel: Mapped[str] = mapped_column(String(24), nullable=False, default="all")
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    review_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    re_enabled_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    re_enabled_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)


class ColumnMapping(Base, TenantMixin, TimestampMixin):
    __tablename__ = "column_mappings"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "dataset_type", "version", name="uq_col_map_company_dataset_ver"
        ),
        Index("ix_col_map_active", "company_id", "dataset_type", "is_active"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    dataset_type: Mapped[DatasetType] = mapped_column(
        Enum(DatasetType, native_enum=False, length=24), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_assumed_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mapping_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ImportJob(Base, TenantMixin, TimestampMixin):
    __tablename__ = "import_jobs"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "file_checksum", "dataset_type", name="uq_import_jobs_checksum"
        ),
        Index("ix_import_jobs_company_status", "company_id", "status", "created_at"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    source_file: Mapped[str] = mapped_column(String(255), nullable=False)
    file_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_type: Mapped[DatasetType] = mapped_column(
        Enum(DatasetType, native_enum=False, length=24), nullable=False
    )
    mapping_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quarantined_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[ImportStatus] = mapped_column(
        Enum(ImportStatus, native_enum=False, length=32),
        nullable=False,
        default=ImportStatus.PENDING,
    )
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    stored_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    issues: Mapped[list[ImportRowIssue]] = relationship(back_populates="import_job")


class ImportRowIssue(Base, TenantMixin, TimestampMixin):
    __tablename__ = "import_row_issues"
    __table_args__ = (
        Index("ix_import_issues_job_status", "company_id", "import_job_id", "resolution_status"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    import_job_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("import_jobs.id", ondelete="CASCADE"), nullable=False
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    issue_code: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    raw_row_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    resolution_status: Mapped[IssueResolutionStatus] = mapped_column(
        Enum(IssueResolutionStatus, native_enum=False, length=24),
        nullable=False,
        default=IssueResolutionStatus.OPEN,
    )

    import_job: Mapped[ImportJob] = relationship(back_populates="issues")


class Invoice(Base, TenantMixin, TimestampMixin):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "busy_voucher_key", name="uq_invoices_company_busy_key"),
        Index("ix_invoices_company_party_status", "company_id", "party_id", "status"),
        Index("ix_invoices_company_due_date", "company_id", "due_date"),
        Index("ix_invoices_company_status_due", "company_id", "status", "due_date"),
        Index("ix_invoices_company_outstanding", "company_id", "outstanding_amount", "due_date"),
        Index(
            "ix_invoices_dashboard_cover",
            "company_id",
            "outstanding_amount",
            "status",
            "due_date_missing",
            "due_date",
            "party_id",
        ),
        Index("ix_invoices_company_invno", "company_id", "invoice_number"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
    )
    busy_voucher_key: Mapped[str] = mapped_column(String(128), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(128), nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invoice_amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    busy_pending_amount: Mapped[Decimal | None] = mapped_column(MoneyType, nullable=True)
    outstanding_amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    reference_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_disputed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dispute_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    disputed_at: Mapped[datetime | None] = mapped_column(UTCDateTimeType, nullable=True)
    status: Mapped[InvoiceStatus] = mapped_column(
        Enum(InvoiceStatus, native_enum=False, length=24),
        nullable=False,
        default=InvoiceStatus.OPEN,
    )
    last_import_job_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("import_jobs.id", ondelete="SET NULL"), nullable=True
    )

    party: Mapped[Party] = relationship(back_populates="invoices")
    allocations: Mapped[list[PaymentAllocation]] = relationship(back_populates="invoice")
    adjustments: Mapped[list[Adjustment]] = relationship(back_populates="invoice")


class Payment(Base, TenantMixin, TimestampMixin):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("company_id", "busy_receipt_key", name="uq_payments_company_busy_key"),
        Index("ix_payments_company_party_status", "company_id", "party_id", "status"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    party_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="RESTRICT"), nullable=True
    )
    busy_receipt_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    unallocated_amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_advance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confidence_level: Mapped[ConfidenceLevel | None] = mapped_column(
        Enum(ConfidenceLevel, native_enum=False, length=16), nullable=True
    )
    reconciliation_notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, native_enum=False, length=24),
        nullable=False,
        default=PaymentStatus.UNMATCHED,
    )
    last_import_job_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("import_jobs.id", ondelete="SET NULL"), nullable=True
    )

    party: Mapped[Party | None] = relationship()
    allocations: Mapped[list[PaymentAllocation]] = relationship(back_populates="payment")


class PaymentAllocation(Base, TenantMixin, TimestampMixin):
    __tablename__ = "payment_allocations"
    __table_args__ = (
        Index("ix_alloc_company_payment", "company_id", "payment_id"),
        Index("ix_alloc_company_invoice", "company_id", "invoice_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    payment_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("payments.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False
    )
    allocated_amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    matching_method: Mapped[AllocationMethod] = mapped_column(
        Enum(AllocationMethod, native_enum=False, length=24), nullable=False
    )
    confidence_level: Mapped[ConfidenceLevel] = mapped_column(
        Enum(ConfidenceLevel, native_enum=False, length=16),
        nullable=False,
        default=ConfidenceLevel.EXACT,
    )
    confidence_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2, asdecimal=True), nullable=False, default=Decimal("100.00")
    )
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by_user_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[AllocationStatus] = mapped_column(
        Enum(AllocationStatus, native_enum=False, length=24),
        nullable=False,
        default=AllocationStatus.ACTIVE,
    )

    payment: Mapped[Payment] = relationship(back_populates="allocations")
    invoice: Mapped[Invoice] = relationship(back_populates="allocations")


class Adjustment(Base, TenantMixin, TimestampMixin):
    __tablename__ = "adjustments"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "source_reference", name="uq_adjustments_company_source_ref"
        ),
        Index("ix_adjustments_company_party", "company_id", "party_id"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(PKIdType, primary_key=True, autoincrement=True)
    party_id: Mapped[int] = mapped_column(
        PKIdType, ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[int | None] = mapped_column(
        PKIdType, ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True
    )
    adjustment_type: Mapped[AdjustmentType] = mapped_column(
        Enum(AdjustmentType, native_enum=False, length=24), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MoneyType, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NPR")
    adjustment_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[AdjustmentStatus] = mapped_column(
        Enum(AdjustmentStatus, native_enum=False, length=24),
        nullable=False,
        default=AdjustmentStatus.UNLINKED,
    )

    invoice: Mapped[Invoice | None] = relationship(back_populates="adjustments")
