"""Pydantic v2 schemas for Day 7 Owner Dashboard, drill-downs, and server-side pagination."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from shared.schemas.common import APIModel, MoneyString
from shared.schemas.receivables import InvoiceSummaryOut, PartySummaryOut


class OwnerDashboardKpisOut(APIModel):
    as_of_date: date
    upcoming_days: int
    total_outstanding_npr: MoneyString
    open_invoices_count: int
    due_today_npr: MoneyString
    due_today_count: int
    upcoming_due_npr: MoneyString
    upcoming_due_count: int
    overdue_npr: MoneyString
    overdue_count: int
    due_date_missing_npr: MoneyString
    due_date_missing_count: int
    total_payments_allocated_npr: MoneyString
    total_unapplied_receipts_npr: MoneyString
    total_advance_receipts_npr: MoneyString
    open_exceptions_count: int
    pending_approvals_count: int
    failed_imports_count: int


class AgingBucketStatOut(APIModel):
    bucket: str
    label: str
    count: int
    amount_npr: MoneyString


class TopDebtorPartyOut(APIModel):
    party_id: int
    busy_party_code: str
    display_name: str
    open_invoice_count: int
    outstanding_npr: MoneyString
    overdue_npr: MoneyString
    dnc_active: bool


class ReminderFunnelOut(APIModel):
    queued: int = 0
    approved: int = 0
    awaiting_approval: int = 0
    sending: int = 0
    sent: int = 0
    delivered: int = 0
    failed: int = 0
    dead_letter: int = 0
    blocked: int = 0
    cancelled: int = 0


class TrendPointOut(APIModel):
    trend_date: date
    collections_npr: MoneyString
    reminders_sent: int
    reminders_delivered: int
    outstanding_npr: MoneyString | None = None


class ActivityTimelineItemOut(APIModel):
    id: int
    timestamp: datetime
    actor_role: str
    action: str
    entity_type: str
    entity_id: str


class SyncHealthOverviewOut(APIModel):
    is_data_stale: bool
    freshness_reason: str
    last_successful_import_at: datetime | None
    next_scheduled_sync_at: datetime | None
    last_agent_heartbeat_at: datetime | None


class OwnerDashboardResponse(APIModel):
    kpis: OwnerDashboardKpisOut
    sync_health: SyncHealthOverviewOut
    aging_buckets: list[AgingBucketStatOut]
    top_debtors: list[TopDebtorPartyOut]
    reminder_funnel: ReminderFunnelOut
    daily_trends: list[TrendPointOut]
    activity_timeline: list[ActivityTimelineItemOut]


class PagedInvoicesSummaryOut(APIModel):
    total_outstanding_npr: MoneyString
    open_count: int
    disputed_count: int


class PagedInvoicesResponse(APIModel):
    items: list[InvoiceSummaryOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    summary: PagedInvoicesSummaryOut


class PagedPartiesResponse(APIModel):
    items: list[PartySummaryOut]
    total: int
    page: int
    page_size: int
    total_pages: int


InvoiceSortField = Literal[
    "due_date",
    "invoice_date",
    "invoice_amount",
    "outstanding_amount",
    "invoice_number",
    "status",
]
PartySortField = Literal["outstanding", "name", "code", "open_invoices"]
SortDirection = Literal["asc", "desc"]
