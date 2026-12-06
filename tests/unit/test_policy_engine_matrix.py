"""Table-driven unit tests (65+ cases), due/ageing tests, and determinism checks for Day 4."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.policy.due_engine import evaluate_invoice_due_state, parse_ageing_buckets
from services.policy.evaluator import (
    CandidateContext,
    ContactCandidate,
    _compute_idempotency_key,
    evaluate_policy_candidate,
)
from shared.db.models.core import Holiday
from shared.db.models.enums import (
    ChannelType,
    ConsentStatus,
    LanguageCode,
    PartyStatus,
    PolicyDecisionType,
    ReminderStage,
)
from shared.schemas.policy import PolicyRuleConfig

pytestmark = pytest.mark.unit

KATHMANDU = ZoneInfo("Asia/Kathmandu")


def _base_contact(**kwargs: Any) -> ContactCandidate:
    defaults: dict[str, Any] = {
        "phone_e164": "+9779841234567",
        "is_mobile_valid": True,
        "is_landline": False,
        "email": "party@example.com.np",
        "preferred_channel": ChannelType.WHATSAPP,
        "preferred_language": LanguageCode.EN,
        "consent_status": ConsentStatus.GRANTED,
        "opted_out": False,
    }
    defaults.update(kwargs)
    return ContactCandidate(**defaults)


def _base_ctx(**kwargs: Any) -> CandidateContext:
    # Default: Sunday 2026-11-22 10:30 +05:45 (working day in Nepal)
    defaults: dict[str, Any] = {
        "company_id": 1,
        "timezone": "Asia/Kathmandu",
        "eval_dt_local": datetime(2026, 11, 22, 10, 30, tzinfo=KATHMANDU),
        "is_data_stale": False,
        "party_id": 10,
        "party_code": "PTY-0010",
        "party_name": "Everest Wholesale",
        "party_status": PartyStatus.ACTIVE,
        "party_segment": "wholesale",
        "party_is_sensitive": False,
        "party_dnc_active": False,
        "has_unconfident_match": False,
        "unconfident_match_detail": None,
        "invoice_id": 100,
        "invoice_refs": ("INV/2083/00100",),
        "outstanding_amount": Decimal("15000.00"),
        "days_until_due": 0,
        "days_overdue": 5,
        "aging_bucket": "1-7",
        "due_date_missing": False,
        "is_disputed": False,
        "stage": ReminderStage.OVERDUE_1,
        "contacts": (_base_contact(),),
        "holidays": (
            Holiday(
                company_id=1,
                holiday_date=date(2026, 4, 14),
                name="Nepali New Year",
                is_recurring=True,
            ),
            Holiday(
                company_id=1,
                holiday_date=date(2026, 10, 20),
                name="Dashain Holiday",
                is_recurring=False,
            ),
        ),
        "reminders_last_30_days": 0,
        "last_reminder_sent_at_utc": None,
        "existing_idempotency_keys": frozenset(),
    }
    defaults.update(kwargs)
    return CandidateContext(**defaults)


POLICY_CASES: list[
    tuple[str, dict[str, Any], dict[str, Any], PolicyDecisionType, str]
] = [
    # --- Step 1: Fresh sync checks ---
    ("01_baseline_eligible", {}, {}, PolicyDecisionType.ELIGIBLE, "POLICY_ELIGIBLE"),
    ("02_stale_paused", {}, {"is_data_stale": True}, PolicyDecisionType.BLOCKED, "STALE_DATA"),
    (
        "03_stale_pause_disabled",
        {"pause_on_stale_data": False},
        {"is_data_stale": True},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "04_stale_precedes_other_errors",
        {},
        {"is_data_stale": True, "is_disputed": True, "party_dnc_active": True},
        PolicyDecisionType.BLOCKED,
        "STALE_DATA",
    ),
    # --- Step 2: Confident match & due/stage ---
    (
        "05_due_date_missing_blocked",
        {},
        {"due_date_missing": True, "stage": None},
        PolicyDecisionType.BLOCKED,
        "DUE_DATE_MISSING",
    ),
    (
        "06_due_date_missing_allowed_if_configured_off_still_needs_stage",
        {"block_missing_due_date": False},
        {"due_date_missing": True, "stage": None},
        PolicyDecisionType.BLOCKED,
        "STAGE_NOT_ELIGIBLE",
    ),
    (
        "07_unconfident_match_blocked",
        {},
        {"has_unconfident_match": True},
        PolicyDecisionType.BLOCKED,
        "UNCONFIDENT_MATCH",
    ),
    (
        "08_unconfident_precedes_dispute",
        {},
        {"has_unconfident_match": True, "is_disputed": True},
        PolicyDecisionType.BLOCKED,
        "UNCONFIDENT_MATCH",
    ),
    (
        "09_stage_none_not_eligible",
        {},
        {"stage": None},
        PolicyDecisionType.BLOCKED,
        "STAGE_NOT_ELIGIBLE",
    ),
    (
        "10_stage_disabled_in_policy",
        {"enabled_stages": [ReminderStage.DUE_TODAY, ReminderStage.OVERDUE_1]},
        {"stage": ReminderStage.PRE_DUE},
        PolicyDecisionType.BLOCKED,
        "STAGE_NOT_ELIGIBLE",
    ),
    (
        "11_pre_due_stage_eligible",
        {},
        {"stage": ReminderStage.PRE_DUE, "days_until_due": 3, "days_overdue": 0},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "12_due_today_stage_eligible",
        {},
        {"stage": ReminderStage.DUE_TODAY, "days_until_due": 0, "days_overdue": 0},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "13_overdue_2_stage_eligible",
        {},
        {"stage": ReminderStage.OVERDUE_2, "days_overdue": 20},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    # --- Step 3: Amount & Segments ---
    (
        "14_zero_outstanding",
        {},
        {"outstanding_amount": Decimal("0.00")},
        PolicyDecisionType.BLOCKED,
        "NON_POSITIVE_OUTSTANDING",
    ),
    (
        "15_negative_outstanding",
        {},
        {"outstanding_amount": Decimal("-10.00")},
        PolicyDecisionType.BLOCKED,
        "NON_POSITIVE_OUTSTANDING",
    ),
    (
        "16_below_min_amount",
        {"min_outstanding_npr": Decimal("500.00")},
        {"outstanding_amount": Decimal("499.99")},
        PolicyDecisionType.BLOCKED,
        "BELOW_MIN_AMOUNT",
    ),
    (
        "17_exact_min_amount_eligible",
        {"min_outstanding_npr": Decimal("500.00")},
        {"outstanding_amount": Decimal("500.00")},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "18_partial_payment_remaining_above_min",
        {"min_outstanding_npr": Decimal("500.00")},
        {"outstanding_amount": Decimal("1200.00")},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "19_excluded_segment_blocked",
        {"excluded_segments": ["vip_hold"]},
        {"party_segment": "VIP_HOLD"},
        PolicyDecisionType.BLOCKED,
        "SEGMENT_EXCLUDED",
    ),
    (
        "20_allowed_segments_mismatch",
        {"allowed_segments": ["retail", "semi_wholesale"]},
        {"party_segment": "wholesale"},
        PolicyDecisionType.BLOCKED,
        "SEGMENT_NOT_INCLUDED",
    ),
    (
        "21_allowed_segments_match",
        {"allowed_segments": ["wholesale"]},
        {"party_segment": "Wholesale"},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    # --- Step 4: Contacts, Opt-out, DNC & Channels ---
    (
        "22_missing_contacts",
        {},
        {"contacts": ()},
        PolicyDecisionType.BLOCKED,
        "INVALID_OR_MISSING_CONTACT",
    ),
    (
        "23_dnc_active",
        {},
        {"party_dnc_active": True},
        PolicyDecisionType.BLOCKED,
        "DO_NOT_CONTACT_ACTIVE",
    ),
    (
        "24_all_contacts_opted_out",
        {},
        {"contacts": (_base_contact(opted_out=True),)},
        PolicyDecisionType.BLOCKED,
        "CONTACT_OPTED_OUT",
    ),
    (
        "25_consent_revoked",
        {},
        {"contacts": (_base_contact(consent_status=ConsentStatus.REVOKED),)},
        PolicyDecisionType.BLOCKED,
        "CONSENT_NOT_GRANTED",
    ),
    (
        "26_consent_pending",
        {},
        {"contacts": (_base_contact(consent_status=ConsentStatus.PENDING),)},
        PolicyDecisionType.BLOCKED,
        "CONSENT_NOT_GRANTED",
    ),
    (
        "27_landline_and_no_email",
        {},
        {
            "contacts": (
                _base_contact(
                    phone_e164="+97714412345",
                    is_mobile_valid=False,
                    is_landline=True,
                    email=None,
                ),
            )
        },
        PolicyDecisionType.BLOCKED,
        "INVALID_OR_MISSING_CONTACT",
    ),
    (
        "28_invalid_mobile_with_valid_email_fallback",
        {"allow_channel_fallback": True},
        {
            "contacts": (
                _base_contact(
                    phone_e164=None,
                    is_mobile_valid=False,
                    email="finance@party.com.np",
                    preferred_channel=ChannelType.WHATSAPP,
                ),
            )
        },
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "29_invalid_mobile_fallback_disabled",
        {"allow_channel_fallback": False},
        {
            "contacts": (
                _base_contact(
                    phone_e164=None,
                    is_mobile_valid=False,
                    email="finance@party.com.np",
                    preferred_channel=ChannelType.WHATSAPP,
                ),
            )
        },
        PolicyDecisionType.BLOCKED,
        "INVALID_OR_MISSING_CONTACT",
    ),
    (
        "30_sms_preferred_valid_mobile",
        {},
        {
            "contacts": (
                _base_contact(
                    preferred_channel=ChannelType.SMS, preferred_language=LanguageCode.NE
                ),
            )
        },
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "31_primary_opted_out_secondary_consented_eligible",
        {},
        {
            "contacts": (
                _base_contact(opted_out=True),
                _base_contact(phone_e164="+9779801112233", opted_out=False),
            )
        },
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "32_channel_none_falls_back_when_allowed",
        {"allow_channel_fallback": True},
        {"contacts": (_base_contact(preferred_channel=ChannelType.NONE),)},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    # --- Step 5: Dispute & Party status ---
    (
        "33_disputed_invoice_blocked",
        {},
        {"is_disputed": True},
        PolicyDecisionType.BLOCKED,
        "INVOICE_DISPUTED",
    ),
    (
        "34_disputed_allowed_if_block_disputed_false",
        {"block_disputed": False},
        {"is_disputed": True},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "35_party_blocked",
        {},
        {"party_status": PartyStatus.BLOCKED},
        PolicyDecisionType.BLOCKED,
        "PARTY_BLOCKED",
    ),
    (
        "36_party_inactive",
        {},
        {"party_status": PartyStatus.INACTIVE},
        PolicyDecisionType.BLOCKED,
        "PARTY_INACTIVE",
    ),
    (
        "37_party_inactive_allowed_when_configured_off",
        {"block_inactive_party": False},
        {"party_status": PartyStatus.INACTIVE},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    # --- Step 6: Calendar, Weekly Off, Holidays, Quiet Hours, Frequency ---
    (
        "38_saturday_weekly_off",
        {"weekly_off_days": ["SAT"]},
        {"eval_dt_local": datetime(2026, 11, 21, 10, 30, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "WEEKLY_OFF_DAY",
    ),
    (
        "39_disallowed_weekday_monday",
        {"allowed_days": ["SUN", "TUE", "WED", "THU", "FRI"], "weekly_off_days": ["SAT"]},
        {"eval_dt_local": datetime(2026, 11, 23, 10, 30, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "DISALLOWED_WEEKDAY",
    ),
    (
        "40_recurring_public_holiday",
        {},
        {"eval_dt_local": datetime(2027, 4, 14, 10, 30, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "PUBLIC_HOLIDAY",
    ),
    (
        "41_exact_public_holiday",
        {},
        {"eval_dt_local": datetime(2026, 10, 20, 11, 0, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "PUBLIC_HOLIDAY",
    ),
    (
        "42_holidays_ignored_when_respect_holidays_false",
        {"respect_holidays": False},
        {"eval_dt_local": datetime(2026, 10, 20, 11, 0, tzinfo=KATHMANDU)},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "43_quiet_hours_evening_20_00",
        {"quiet_hours_start": "20:00", "quiet_hours_end": "08:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 20, 0, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "QUIET_HOURS",
    ),
    (
        "44_quiet_hours_late_night_23_45",
        {"quiet_hours_start": "20:00", "quiet_hours_end": "08:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 23, 45, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "QUIET_HOURS",
    ),
    (
        "45_quiet_hours_early_morning_06_15",
        {"quiet_hours_start": "20:00", "quiet_hours_end": "08:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 6, 15, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "QUIET_HOURS",
    ),
    (
        "46_quiet_hours_end_08_00_eligible",
        {"quiet_hours_start": "20:00", "quiet_hours_end": "08:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 8, 0, tzinfo=KATHMANDU)},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "47_outside_narrow_send_window_18_30",
        {"send_window_start": "09:00", "send_window_end": "17:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 18, 30, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "OUTSIDE_SEND_WINDOW",
    ),
    (
        "48_outside_narrow_send_window_08_30",
        {"send_window_start": "09:00", "send_window_end": "17:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 8, 30, tzinfo=KATHMANDU)},
        PolicyDecisionType.SCHEDULED,
        "OUTSIDE_SEND_WINDOW",
    ),
    (
        "49_inside_narrow_send_window_16_59",
        {"send_window_start": "09:00", "send_window_end": "17:00"},
        {"eval_dt_local": datetime(2026, 11, 22, 16, 59, tzinfo=KATHMANDU)},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "50_frequency_cap_reached",
        {"max_reminders_per_30_days": 4},
        {"reminders_last_30_days": 4},
        PolicyDecisionType.BLOCKED,
        "FREQUENCY_CAP_REACHED",
    ),
    (
        "51_below_frequency_cap",
        {"max_reminders_per_30_days": 4},
        {"reminders_last_30_days": 3},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "52_cooldown_active_1d_ago",
        {"cooldown_days": 3},
        {"last_reminder_sent_at_utc": datetime(2026, 11, 21, 5, 0, tzinfo=UTC)},
        PolicyDecisionType.SCHEDULED,
        "COOLDOWN_ACTIVE",
    ),
    (
        "53_cooldown_expired_4d_ago",
        {"cooldown_days": 3},
        {"last_reminder_sent_at_utc": datetime(2026, 11, 18, 4, 0, tzinfo=UTC)},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "54_cooldown_zero_days_always_clear",
        {"cooldown_days": 0},
        {"last_reminder_sent_at_utc": datetime(2026, 11, 22, 4, 0, tzinfo=UTC)},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    # --- Step 7: Approval rules ---
    (
        "55_high_value_exact_threshold_requires_approval",
        {"auto_send_max_amount_npr": Decimal("100000.00")},
        {"outstanding_amount": Decimal("100000.00")},
        PolicyDecisionType.APPROVAL_REQUIRED,
        "HIGH_VALUE_THRESHOLD",
    ),
    (
        "56_high_value_above_threshold_requires_approval",
        {"auto_send_max_amount_npr": Decimal("100000.00")},
        {"outstanding_amount": Decimal("375000.00")},
        PolicyDecisionType.APPROVAL_REQUIRED,
        "HIGH_VALUE_THRESHOLD",
    ),
    (
        "57_just_below_high_value_eligible",
        {"auto_send_max_amount_npr": Decimal("100000.00")},
        {"outstanding_amount": Decimal("99999.99")},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "58_overdue_age_threshold_requires_approval",
        {"require_approval_age_days": 45},
        {"days_overdue": 45, "stage": ReminderStage.OVERDUE_2},
        PolicyDecisionType.APPROVAL_REQUIRED,
        "OVERDUE_AGE_THRESHOLD",
    ),
    (
        "59_sensitive_account_requires_approval",
        {"require_approval_for_sensitive": True},
        {"party_is_sensitive": True},
        PolicyDecisionType.APPROVAL_REQUIRED,
        "SENSITIVE_ACCOUNT",
    ),
    (
        "60_sensitive_flag_ignored_when_off",
        {"require_approval_for_sensitive": False},
        {"party_is_sensitive": True},
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
    (
        "61_segment_approval_rule",
        {"approval_segments": ["key_account"]},
        {"party_segment": "Key_Account"},
        PolicyDecisionType.APPROVAL_REQUIRED,
        "SEGMENT_APPROVAL_RULE",
    ),
    (
        "62_escalation_final_notice_requires_approval",
        {"require_approval_stages": [ReminderStage.FINAL_NOTICE]},
        {"stage": ReminderStage.FINAL_NOTICE, "days_overdue": 50},
        PolicyDecisionType.APPROVAL_REQUIRED,
        "ESCALATION_STAGE_APPROVAL",
    ),
    (
        "63_high_value_on_saturday_still_schedules_step6_before_step7",
        {"weekly_off_days": ["SAT"], "auto_send_max_amount_npr": Decimal("100000.00")},
        {
            "eval_dt_local": datetime(2026, 11, 21, 10, 30, tzinfo=KATHMANDU),
            "outstanding_amount": Decimal("250000.00"),
        },
        PolicyDecisionType.SCHEDULED,
        "WEEKLY_OFF_DAY",
    ),
    # --- Step 8: Idempotency ---
    (
        "64_duplicate_idempotency_blocked",
        {},
        {
            "existing_idempotency_keys": frozenset(
                {
                    _compute_idempotency_key(
                        company_id=1,
                        party_id=10,
                        invoice_refs=("INV/2083/00100",),
                        stage=ReminderStage.OVERDUE_1,
                        local_date=date(2026, 11, 22),
                        policy_version=1,
                    )
                }
            )
        },
        PolicyDecisionType.BLOCKED,
        "DUPLICATE_IDEMPOTENCY",
    ),
    (
        "65_different_policy_version_key_not_duplicate",
        {},
        {
            "existing_idempotency_keys": frozenset(
                {
                    _compute_idempotency_key(
                        company_id=1,
                        party_id=10,
                        invoice_refs=("INV/2083/00100",),
                        stage=ReminderStage.OVERDUE_1,
                        local_date=date(2026, 11, 22),
                        policy_version=99,
                    )
                }
            )
        },
        PolicyDecisionType.ELIGIBLE,
        "POLICY_ELIGIBLE",
    ),
]


@pytest.mark.parametrize(
    ("case_id", "cfg_overrides", "ctx_overrides", "expected_decision", "expected_reason"),
    POLICY_CASES,
    ids=[c[0] for c in POLICY_CASES],
)
def test_policy_evaluator_matrix_65_cases(
    case_id: str,
    cfg_overrides: dict[str, Any],
    ctx_overrides: dict[str, Any],
    expected_decision: PolicyDecisionType,
    expected_reason: str,
) -> None:
    cfg = PolicyRuleConfig(**cfg_overrides)
    ctx = _base_ctx(**ctx_overrides)
    res = evaluate_policy_candidate(config=cfg, policy_version=1, ctx=ctx)

    assert res.decision == expected_decision, f"{case_id}: got {res.decision} ({res.reasons})"
    assert expected_reason in res.reasons, f"{case_id}: expected {expected_reason} in {res.reasons}"
    assert len(res.step_trace) >= 1
    if res.decision == PolicyDecisionType.SCHEDULED:
        assert res.scheduled_for is not None
        sched_local = res.scheduled_for.astimezone(KATHMANDU)
        assert sched_local.date().weekday() != 5  # never scheduled onto Saturday weekly-off


@given(
    amount=st.decimals(
        min_value=Decimal("0.00"),
        max_value=Decimal("500000.00"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
    days_overdue=st.integers(min_value=0, max_value=120),
    hour=st.integers(min_value=0, max_value=23),
    stale=st.booleans(),
    disputed=st.booleans(),
)
@settings(max_examples=80)
def test_policy_evaluation_is_strictly_deterministic(
    amount: Decimal,
    days_overdue: int,
    hour: int,
    stale: bool,
    disputed: bool,
) -> None:
    cfg = PolicyRuleConfig()
    ctx = replace(
        _base_ctx(),
        eval_dt_local=datetime(2026, 11, 22, hour, 15, tzinfo=KATHMANDU),
        outstanding_amount=amount,
        days_overdue=days_overdue,
        is_data_stale=stale,
        is_disputed=disputed,
    )
    r1 = evaluate_policy_candidate(config=cfg, policy_version=3, ctx=ctx)
    r2 = evaluate_policy_candidate(config=cfg, policy_version=3, ctx=ctx)
    assert r1 == r2


def test_due_engine_configurable_buckets_and_no_guessing() -> None:
    buckets = parse_ageing_buckets(["1-5", "6-14", "15+"])
    as_of = date(2026, 11, 22)

    missing = evaluate_invoice_due_state(
        invoice_id=1,
        party_id=1,
        invoice_number="INV/1",
        due_date=None,
        due_date_missing=True,
        outstanding_amount=Decimal("1000.00"),
        as_of_date=as_of,
        buckets=buckets,
    )
    assert missing.due_date_missing is True
    assert missing.days_until_due is None
    assert missing.days_overdue is None
    assert missing.aging_bucket == "due_date_missing"
    assert missing.suggested_stage is None

    ov_10 = evaluate_invoice_due_state(
        invoice_id=2,
        party_id=1,
        invoice_number="INV/2",
        due_date=as_of - timedelta(days=10),
        due_date_missing=False,
        outstanding_amount=Decimal("1000.00"),
        as_of_date=as_of,
        buckets=buckets,
    )
    assert ov_10.days_overdue == 10
    assert ov_10.aging_bucket == "6-14"
    assert ov_10.suggested_stage == ReminderStage.OVERDUE_1
