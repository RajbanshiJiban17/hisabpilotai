"""Pydantic v2 schemas for Day 3 parties, invoices, payments, exceptions, and reconciliation."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field

from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    AllocationMethod,
    AllocationStatus,
    ChannelType,
    ConfidenceLevel,
    ConsentStatus,
    DeliveryEventStatus,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    InvoiceStatus,
    LanguageCode,
    MergeReviewStatus,
    NotificationStatus,
    PartyStatus,
    PaymentStatus,
    ReminderStage,
)
from shared.schemas.common import APIModel, MoneyString


class PartyContactOut(APIModel):
    id: int
    company_id: int
    party_id: int
    contact_name: str | None
    phone_e164: str | None
    is_mobile_valid: bool
    is_landline: bool
    email: str | None
    preferred_channel: ChannelType
    preferred_language: LanguageCode
    consent_status: ConsentStatus
    opted_out: bool
    is_primary: bool
    created_at: datetime


class PartyContactCreateRequest(APIModel):
    contact_name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=255)
    preferred_channel: ChannelType = ChannelType.WHATSAPP
    preferred_language: LanguageCode = LanguageCode.EN
    consent_status: ConsentStatus = ConsentStatus.PENDING
    opted_out: bool = False
    is_primary: bool = False


class DoNotContactOut(APIModel):
    id: int
    company_id: int
    party_id: int
    contact_id: int | None
    channel: str
    reason: str
    review_date: date | None
    active: bool
    created_at: datetime
    re_enabled_at: datetime | None


class DoNotContactRequest(APIModel):
    active: bool
    channel: str = Field(default="all", max_length=24)
    reason: str = Field(min_length=2, max_length=500)
    review_date: date | None = None


class PartySummaryOut(APIModel):
    id: int
    company_id: int
    busy_party_code: str
    display_name: str
    normalized_name: str
    segment: str | None
    credit_limit: MoneyString
    currency: str
    is_sensitive: bool
    account_notes: str | None
    merged_into_party_id: int | None
    status: PartyStatus
    primary_phone: str | None
    primary_email: str | None
    preferred_channel: ChannelType | None
    preferred_language: LanguageCode | None
    opted_out: bool
    dnc_active: bool
    open_invoice_count: int
    total_outstanding: MoneyString
    unapplied_credit: MoneyString
    created_at: datetime


class PartyUpdateRequest(APIModel):
    account_notes: str | None = Field(default=None, max_length=2000)
    segment: str | None = Field(default=None, max_length=64)
    is_sensitive: bool | None = None
    status: PartyStatus | None = None


class PartyMergeReviewOut(APIModel):
    id: int
    company_id: int
    primary_party_id: int
    primary_party_code: str
    primary_party_name: str
    candidate_party_id: int
    candidate_party_code: str
    candidate_party_name: str
    similarity_score: Decimal
    status: MergeReviewStatus
    reviewed_by_user_id: int | None
    resolution_reason: str | None
    reviewed_at: datetime | None
    created_at: datetime


class PartyMergeDecisionRequest(APIModel):
    action: Literal["merge", "dismiss"]
    resolution_reason: str = Field(min_length=2, max_length=500)


class InvoiceSummaryOut(APIModel):
    id: int
    company_id: int
    party_id: int
    party_code: str
    party_name: str
    busy_voucher_key: str
    invoice_number: str
    invoice_date: date
    due_date: date | None
    due_date_missing: bool
    days_overdue: int
    aging_bucket: str
    invoice_amount: MoneyString
    busy_pending_amount: MoneyString
    allocated_amount: MoneyString
    linked_adjustment_net: MoneyString
    outstanding_amount: MoneyString
    currency: str
    reference_number: str | None
    is_disputed: bool
    dispute_reason: str | None
    status: InvoiceStatus


class InvoiceDisputeRequest(APIModel):
    is_disputed: bool
    reason: str = Field(min_length=2, max_length=500)


class PaymentAllocationOut(APIModel):
    id: int
    payment_id: int
    invoice_id: int
    invoice_number: str
    allocated_amount: MoneyString
    matching_method: AllocationMethod
    confidence_level: ConfidenceLevel
    confidence_score: Decimal
    notes: str | None
    status: AllocationStatus
    created_at: datetime


class PaymentOut(APIModel):
    id: int
    company_id: int
    party_id: int | None
    party_code: str | None
    party_name: str | None
    busy_receipt_key: str
    payment_date: date
    amount: MoneyString
    unallocated_amount: MoneyString
    allocated_amount: MoneyString
    currency: str
    reference: str | None
    is_advance: bool
    confidence_level: ConfidenceLevel | None
    reconciliation_notes: str | None
    status: PaymentStatus
    allocations: list[PaymentAllocationOut]


class ManualAllocationRequest(APIModel):
    invoice_id: int
    amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    notes: str = Field(default="", max_length=500)


class ReverseAllocationRequest(APIModel):
    reason: str = Field(min_length=2, max_length=500)


class ReconcileRunOut(APIModel):
    processed_payments: int
    exact_allocations_created: int
    matched_count: int
    partial_count: int
    ambiguous_count: int
    unmatched_count: int
    advance_count: int
    unlinked_adjustments_flagged: int


class AdjustmentOut(APIModel):
    id: int
    company_id: int
    party_id: int
    party_code: str
    party_name: str
    invoice_id: int | None
    invoice_number: str | None
    adjustment_type: AdjustmentType
    amount: MoneyString
    currency: str
    adjustment_date: date
    source_reference: str
    status: AdjustmentStatus


class LinkAdjustmentRequest(APIModel):
    invoice_id: int


class PartyNotificationHistoryOut(APIModel):
    id: int
    stage: ReminderStage
    channel: ChannelType
    language: LanguageCode
    status: NotificationStatus
    delivery_status: DeliveryEventStatus | None
    amount_npr_snapshot: MoneyString | None
    invoice_refs_json: list[str]
    content_snapshot: str
    scheduled_at: datetime
    sent_at: datetime | None
    created_at: datetime


class PartyLedgerTotalsOut(APIModel):
    gross_billed: MoneyString
    total_allocated: MoneyString
    linked_credits: MoneyString
    linked_debits: MoneyString
    total_outstanding: MoneyString
    unapplied_credit: MoneyString


class PartyDetailOut(APIModel):
    party: PartySummaryOut
    contacts: list[PartyContactOut]
    do_not_contacts: list[DoNotContactOut]
    invoices: list[InvoiceSummaryOut]
    payments: list[PaymentOut]
    adjustments: list[AdjustmentOut]
    notifications: list[PartyNotificationHistoryOut] = Field(default_factory=list)
    ledger_totals: PartyLedgerTotalsOut | None = None


class ExceptionCommentOut(APIModel):
    id: int
    exception_id: int
    author_user_id: int | None
    author_name: str | None
    event_type: str
    body: str
    created_at: datetime


class ExceptionOut(APIModel):
    id: int
    company_id: int
    exception_type: ExceptionType
    linked_entity_type: str
    linked_entity_id: str
    severity: ExceptionSeverity
    owner_user_id: int | None
    owner_name: str | None
    status: ExceptionStatus
    details: str | None
    resolution_reason: str | None
    resolution_notes: str | None
    escalated: bool
    escalated_at: datetime | None
    resolved_by_user_id: int | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    comments: list[ExceptionCommentOut] = Field(default_factory=list)


class ExceptionAssignRequest(APIModel):
    owner_user_id: int | None


class ExceptionCommentRequest(APIModel):
    body: str = Field(min_length=1, max_length=2000)


class ExceptionEscalateRequest(APIModel):
    reason: str = Field(min_length=2, max_length=500)


class ExceptionResolveRequest(APIModel):
    status: ExceptionStatus
    resolution_reason: str = Field(default="", max_length=255)
    resolution_notes: str | None = Field(default=None, max_length=2000)


class PartyReconciliationRowOut(APIModel):
    party_id: int
    busy_party_code: str
    display_name: str
    invoice_count: int
    gross_invoice_amount: MoneyString
    busy_pending_amount: MoneyString
    allocated_amount: MoneyString
    linked_credit_amount: MoneyString
    linked_debit_amount: MoneyString
    computed_outstanding: MoneyString
    unapplied_payment_amount: MoneyString
    advance_amount: MoneyString
    variance_vs_busy: MoneyString


class InvoiceReconciliationRowOut(APIModel):
    invoice_id: int
    busy_voucher_key: str
    invoice_number: str
    party_id: int
    busy_party_code: str
    party_name: str
    invoice_date: date
    due_date: date | None
    due_date_missing: bool
    days_overdue: int
    aging_bucket: str
    invoice_amount: MoneyString
    busy_pending_amount: MoneyString
    allocated_amount: MoneyString
    linked_adjustment_net: MoneyString
    computed_outstanding: MoneyString
    variance_vs_busy: MoneyString
    status: str
    is_disputed: bool


class CompanyReconciliationTotalsOut(APIModel):
    as_of_date: date
    total_invoices_count: int
    gross_invoice_amount: MoneyString
    busy_exported_pending_amount: MoneyString
    total_allocations_applied: MoneyString
    total_linked_credits: MoneyString
    total_linked_debits: MoneyString
    computed_net_outstanding: MoneyString
    variance_vs_busy_pending: MoneyString
    total_payments_received: MoneyString
    total_payments_allocated: MoneyString
    total_unapplied_receipts: MoneyString
    total_advance_receipts: MoneyString
    total_unlinked_adjustments: MoneyString
    reconciliation_balanced: bool


class ReconciliationReportOut(APIModel):
    totals: CompanyReconciliationTotalsOut
    party_rows: list[PartyReconciliationRowOut]
    invoice_rows: list[InvoiceReconciliationRowOut]
