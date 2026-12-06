"""Pydantic v2 schemas for Day 4 versioned notification policies, holidays, and simulator."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import Field, field_validator, model_validator

from shared.db.models.enums import ChannelType, LanguageCode, PolicyDecisionType, ReminderStage
from shared.schemas.common import APIModel, MoneyString

_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_VALID_WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
_BUCKET_RANGE_RE = re.compile(r"^(\d+)-(\d+)$")
_BUCKET_PLUS_RE = re.compile(r"^(\d+)\+$")


class PolicyRuleConfig(APIModel):
    """Strict, versioned policy rule schema stored in `policies.rule_config_json`."""

    # Freshness & Exclusions
    pause_on_stale_data: bool = True
    stale_after_hours: int = Field(default=26, ge=1, le=720)
    block_disputed: bool = True
    block_opted_out: bool = True
    block_dnc: bool = True
    block_invalid_contact: bool = True
    block_inactive_party: bool = True
    block_blocked_party: bool = True
    block_missing_due_date: bool = True

    # Timing & Calendar
    allowed_days: list[str] = Field(
        default_factory=lambda: ["SUN", "MON", "TUE", "WED", "THU", "FRI"]
    )
    weekly_off_days: list[str] = Field(default_factory=lambda: ["SAT"])
    respect_holidays: bool = True
    send_window_start: str = "08:00"
    send_window_end: str = "20:00"
    quiet_hours_start: str = "20:00"
    quiet_hours_end: str = "08:00"

    # Stage timing & Ageing buckets
    enabled_stages: list[ReminderStage] = Field(
        default_factory=lambda: [
            ReminderStage.PRE_DUE,
            ReminderStage.DUE_TODAY,
            ReminderStage.OVERDUE_1,
            ReminderStage.OVERDUE_2,
            ReminderStage.FINAL_NOTICE,
        ]
    )
    pre_due_days: list[int] = Field(default_factory=lambda: [3, 1])
    overdue_2_min_days: int = Field(default=16, ge=2, le=365)
    final_notice_min_days: int = Field(default=45, ge=5, le=730)
    ageing_buckets: list[str] = Field(
        default_factory=lambda: ["1-7", "8-15", "16-30", "31-60", "60+"]
    )

    # Financial & Segment Eligibility
    min_outstanding_npr: Decimal = Field(default=Decimal("500.00"), ge=Decimal("0.00"))
    allowed_segments: list[str] = Field(default_factory=list)
    excluded_segments: list[str] = Field(default_factory=list)

    # Channels, Frequency & Consolidation
    channel_priority: list[ChannelType] = Field(
        default_factory=lambda: [ChannelType.WHATSAPP, ChannelType.SMS, ChannelType.EMAIL]
    )
    allow_channel_fallback: bool = True
    cooldown_days: int = Field(default=3, ge=0, le=90)
    max_reminders_per_30_days: int = Field(default=4, ge=1, le=60)
    consolidate_per_party: bool = True

    # Language & Tone
    default_language: LanguageCode = LanguageCode.EN
    tone_by_stage: dict[str, str] = Field(
        default_factory=lambda: {
            "pre_due": "polite_gentle",
            "due_today": "polite_clear",
            "overdue_1": "firm_polite",
            "overdue_2": "firm_direct",
            "final_notice": "formal_escalated",
        }
    )

    # Approval Rules
    auto_send_max_amount_npr: Decimal = Field(default=Decimal("100000.00"), ge=Decimal("0.00"))
    require_approval_age_days: int = Field(default=45, ge=1, le=730)
    approval_segments: list[str] = Field(default_factory=list)
    require_approval_for_sensitive: bool = True
    require_approval_stages: list[ReminderStage] = Field(
        default_factory=lambda: [ReminderStage.FINAL_NOTICE]
    )

    @field_validator(
        "send_window_start",
        "send_window_end",
        "quiet_hours_start",
        "quiet_hours_end",
    )
    @classmethod
    def _validate_hhmm(cls, value: str) -> str:
        if not _HHMM_RE.match(value):
            raise ValueError(f"Time '{value}' must be HH:MM (00:00..23:59)")
        return value

    @field_validator("allowed_days", "weekly_off_days")
    @classmethod
    def _validate_weekdays(cls, values: list[str]) -> list[str]:
        norm = [v.strip().upper() for v in values]
        for day in norm:
            if day not in _VALID_WEEKDAYS:
                raise ValueError(f"Invalid weekday '{day}'; expected one of {_VALID_WEEKDAYS}")
        return norm

    @field_validator("pre_due_days")
    @classmethod
    def _validate_pre_due_days(cls, values: list[int]) -> list[int]:
        for d in values:
            if d < 1 or d > 60:
                raise ValueError("pre_due_days values must be between 1 and 60")
        return sorted(set(values), reverse=True)

    @field_validator("channel_priority")
    @classmethod
    def _validate_channels(cls, values: list[ChannelType]) -> list[ChannelType]:
        filtered: list[ChannelType] = [c for c in values if c != ChannelType.NONE]
        if not filtered:
            raise ValueError("channel_priority must include at least one active channel")
        return filtered

    @field_validator("ageing_buckets")
    @classmethod
    def _validate_ageing_buckets(cls, values: list[str]) -> list[str]:
        if not values:
            raise ValueError("ageing_buckets cannot be empty")
        for label in values:
            s = label.strip()
            m_range = _BUCKET_RANGE_RE.match(s)
            m_plus = _BUCKET_PLUS_RE.match(s)
            if m_range:
                lo, hi = int(m_range.group(1)), int(m_range.group(2))
                if lo < 1 or hi < lo:
                    raise ValueError(f"Invalid ageing bucket range '{label}'")
            elif m_plus:
                lo = int(m_plus.group(1))
                if lo < 1:
                    raise ValueError(f"Invalid ageing bucket open-ended range '{label}'")
            else:
                raise ValueError(
                    f"Invalid ageing bucket '{label}'; expected '1-7' or '60+' format"
                )
        return [v.strip() for v in values]

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> PolicyRuleConfig:
        if self.final_notice_min_days <= self.overdue_2_min_days:
            raise ValueError("final_notice_min_days must exceed overdue_2_min_days")
        return self

    def to_storage_json(self) -> dict[str, Any]:
        """Serialize strictly without float values (Decimals stored as '0.00' strings)."""
        dumped = self.model_dump(mode="json")
        dumped["min_outstanding_npr"] = f"{self.min_outstanding_npr:.2f}"
        dumped["auto_send_max_amount_npr"] = f"{self.auto_send_max_amount_npr:.2f}"
        return dumped


class PolicyOut(APIModel):
    id: int
    company_id: int
    version: int
    is_active: bool
    rule_config_json: dict[str, Any]
    created_by: int | None
    activated_at: datetime | None
    created_at: datetime


class PolicyCreateRequest(APIModel):
    rule_config: PolicyRuleConfig
    activate: bool = True


class PolicyDiffItem(APIModel):
    field: str
    old_value: Any
    new_value: Any


class PolicyDiffOut(APIModel):
    from_version: int
    to_version: int
    changes: list[PolicyDiffItem]


class HolidayOut(APIModel):
    id: int
    company_id: int
    holiday_date: date
    name: str
    is_recurring: bool


class HolidayCreateRequest(APIModel):
    holiday_date: date
    name: str = Field(min_length=2, max_length=200)
    is_recurring: bool = False


class PolicyStepTraceOut(APIModel):
    step_no: int
    check_name: str
    passed: bool
    outcome: str
    detail: str


class PolicySimulationRequest(APIModel):
    as_of_datetime: datetime | None = None
    party_id: int | None = None
    policy_version: int | None = None
    draft_rule_config: PolicyRuleConfig | None = None
    limit: int = Field(default=50, ge=1, le=300)


class PolicySimulationDecisionOut(APIModel):
    party_id: int
    party_code: str
    party_name: str
    invoice_id: int | None
    invoice_number: str | None
    invoice_refs: list[str]
    outstanding_amount: MoneyString
    days_until_due: int | None
    days_overdue: int | None
    aging_bucket: str
    stage: ReminderStage | None
    decision: PolicyDecisionType
    reasons: list[str]
    selected_channel: ChannelType | None
    language: LanguageCode
    scheduled_for: datetime | None
    idempotency_key: str
    step_trace: list[PolicyStepTraceOut]


class PolicySimulationResponse(APIModel):
    as_of_local: str
    timezone: str
    policy_version: int
    calculation_timestamp: datetime
    dry_run: bool = True
    summary_counts: dict[str, int]
    decisions: list[PolicySimulationDecisionOut]


class PolicyDecisionOut(APIModel):
    id: int
    company_id: int
    policy_id: int
    policy_version: int
    party_id: int
    invoice_id: int | None
    stage: ReminderStage
    decision: PolicyDecisionType
    reasons_json: list[str]
    input_snapshot_json: dict[str, Any]
    evaluated_at: datetime


class PolicyEvaluateNowResponse(APIModel):
    company_id: int
    policy_version: int
    evaluated_count: int
    eligible_count: int
    approval_required_count: int
    scheduled_count: int
    blocked_count: int
    evaluated_at: datetime
