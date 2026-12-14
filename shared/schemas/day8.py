"""Day 8 schemas for 8 PDF 11.4 reports, global DNC manager, and Admin/Go-Live console."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from shared.schemas.common import APIModel
from shared.schemas.company import CompanyOut, SystemSettingOut
from shared.schemas.day6 import SystemJobOut
from shared.schemas.messaging import ProviderConfigOut

ReportTypeLiteral = Literal[
    "outstanding",
    "due_overdue",
    "reminder_activity",
    "delivery_failure",
    "reconciliation",
    "import_sync_health",
    "approval_exception",
    "audit",
]

ReportExportFormat = Literal["csv", "xlsx", "pdf"]


class ReportColumnOut(APIModel):
    key: str
    label: str
    align: Literal["left", "right"] = "left"


class ReportDataOut(APIModel):
    report_type: ReportTypeLiteral
    title: str
    subtitle: str
    as_of_date: date
    generated_at: datetime
    columns: list[ReportColumnOut]
    rows: list[dict[str, Any]]
    totals: dict[str, Any] = Field(default_factory=dict)


class GlobalDncItemOut(APIModel):
    id: int
    party_id: int
    busy_party_code: str
    party_name: str
    contact_id: int | None = None
    channel: str
    reason: str
    review_date: date | None = None
    active: bool
    created_at: datetime
    re_enabled_at: datetime | None = None


class GlobalContactOptOutItemOut(APIModel):
    contact_id: int
    party_id: int
    busy_party_code: str
    party_name: str
    contact_name: str | None = None
    phone_e164: str | None = None
    email: str | None = None
    consent_status: str
    opted_out: bool


class GlobalDncOverviewResponse(APIModel):
    dnc_holds: list[GlobalDncItemOut]
    opted_out_contacts: list[GlobalContactOptOutItemOut]


class BackupFileOut(APIModel):
    filename: str
    size_bytes: int
    modified_at: datetime


class GoLiveChecklistItemOut(APIModel):
    key: str
    section: str = "16.1"
    label: str
    passed: bool
    detail: str
    required: bool = True
    manual_attestation_key: str | None = None


class AdminOverviewResponse(APIModel):
    company: CompanyOut
    settings: SystemSettingOut
    masked_providers: list[ProviderConfigOut]
    sync_agent_key_id: str | None = None
    sync_agent_secret_masked: str | None = None
    ai_provider_configured: bool
    backup_dir: str
    backups: list[BackupFileOut]
    recent_jobs: list[SystemJobOut]
    checklist: list[GoLiveChecklistItemOut]


class GoLiveDecisionRequest(APIModel):
    approve: bool
    notes: str | None = Field(default=None, max_length=500)
    reconciliation_test_date: str | None = Field(default=None, max_length=32)
    support_contact: str | None = Field(default=None, max_length=200)
    attestations: dict[str, bool] = Field(default_factory=dict)
