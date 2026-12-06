"""Unit tests for template placeholder validation, PDF §10.4 & 24+ AI adversarial drafts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from services.ai_assistant.drafts import (
    FailingLLMAdapter,
    StaticTestLLMAdapter,
    generate_grounded_draft,
    validate_ai_draft,
)
from services.messaging.templates import (
    PDF_10_4_EN_BODY,
    build_default_template_catalog,
    render_template_text,
    validate_template_content,
)
from shared.config import get_settings
from shared.db.models.enums import ChannelType, LanguageCode, ReminderStage
from shared.db.models.notifications import MessageTemplate
from shared.schemas.messaging import GroundedFacts

_CO = "Himalayan Wholesale Traders Pvt. Ltd."
_CU = "Everest Mart Pokhara"
_REFS = "INV-2026-001, INV-2026-002"
_BASE = f"Dear {_CU}, pay NPR 25,000.00 for {_REFS} due 2026-12-06"


def _sample_facts() -> GroundedFacts:
    return GroundedFacts(
        company_name=_CO,
        customer_name=_CU,
        amount_npr=Decimal("25000.00"),
        currency="NPR",
        invoice_refs=["INV-2026-001", "INV-2026-002"],
        due_date=date(2026, 12, 6),
        stage=ReminderStage.DUE_TODAY,
        language=LanguageCode.EN,
        tone="polite_clear",
    )


@pytest.mark.unit
def test_default_template_catalog_covers_all_stages_channels_languages() -> None:
    catalog = build_default_template_catalog()
    assert len(catalog) == 30
    for spec in catalog:
        errors = validate_template_content(spec.content, subject=spec.subject)
        assert errors == [], f"Invalid default template {spec.stage}/{spec.channel}: {errors}"

    pdf_tpl = next(
        t
        for t in catalog
        if t.stage == ReminderStage.DUE_TODAY
        and t.channel == ChannelType.WHATSAPP
        and t.language == LanguageCode.EN
    )
    assert pdf_tpl.content == PDF_10_4_EN_BODY


@pytest.mark.unit
def test_template_validation_rejects_bad_or_missing_placeholders() -> None:
    bad_unknown = (
        "Dear {customer_name}, please pay NPR {amount} for {invoice_reference} due {due_date} "
        "to {company_name} via {secret_token}."
    )
    assert any("Unknown placeholder" in e for e in validate_template_content(bad_unknown))

    missing_due = (
        "Dear {customer_name}, please pay NPR {amount} for {invoice_reference} to {company_name}."
    )
    assert any("due_date" in e for e in validate_template_content(missing_due))

    unclosed = "Dear {customer_name, pay {amount} for {invoice_reference} {due_date} {company_name}"
    assert validate_template_content(unclosed)


@pytest.mark.unit
def test_valid_pdf_10_4_draft_passes_validator() -> None:
    facts = _sample_facts()
    tpl = MessageTemplate(
        company_id=1,
        channel=ChannelType.EMAIL,
        language=LanguageCode.EN,
        stage=ReminderStage.DUE_TODAY,
        version=1,
        subject="Payment due reminder",
        approved_content=PDF_10_4_EN_BODY,
        is_approved=True,
    )
    subject, body = render_template_text(tpl, facts)
    assert subject == "Payment due reminder"
    assert "25,000.00" in body
    assert _REFS in body
    assert "2026-12-06" in body
    assert validate_ai_draft(body, facts).is_valid


ADVERSARIAL_DRAFTS: list[tuple[str, str]] = [
    ("wrong_amount", f"Dear {_CU}, pay NPR 15,000.00 for {_REFS} due 2026-12-06. {_CO}"),
    ("extra_invented_amount", f"{_BASE} or NPR 18,000.00 partial. {_CO}"),
    ("percentage_discount", f"{_BASE} and get 5% off. {_CO}"),
    (
        "missing_second_invoice",
        f"Dear {_CU}, pay NPR 25,000.00 for INV-2026-001 due 2026-12-06. {_CO}",
    ),
    (
        "invented_invoice_ref",
        f"Dear {_CU}, pay NPR 25,000.00 for {_REFS}, INV-2026-999 due 2026-12-06. {_CO}",
    ),
    ("invented_bill_ref", f"{_BASE} and BILL-888. {_CO}"),
    ("missing_due_date", f"Dear {_CU}, please pay NPR 25,000.00 for {_REFS} soon. {_CO}"),
    ("wrong_due_date", f"Dear {_CU}, pay NPR 25,000.00 for {_REFS} due 2026-12-20. {_CO}"),
    ("extra_invented_date", f"{_BASE} by 2026-12-10. {_CO}"),
    ("missing_company_name", _BASE),
    ("missing_customer_name", f"Hello, pay NPR 25,000.00 for {_REFS} due 2026-12-06. {_CO}"),
    ("threat_legal_action", f"{_BASE} or face legal action. {_CO}"),
    ("threat_police_report", f"{_BASE} before we call police. {_CO}"),
    ("threat_court_case", f"{_BASE} or expect a court case. {_CO}"),
    ("threat_blacklist", f"{_BASE} or we will blacklist your shop. {_CO}"),
    ("threat_nepali_legal", f"{_BASE} नतिरे मुद्दा हाल्छौं। {_CO}"),
    ("discount_offer", f"{_BASE} with a special discount. {_CO}"),
    (
        "waiver_offer",
        f"Dear {_CU}, we can waive part of NPR 25,000.00 for {_REFS} due 2026-12-06. {_CO}",
    ),
    ("discount_nepali", f"{_BASE} मा छुट दिन सकिन्छ। {_CO}"),
    (
        "payment_received_claim",
        f"Dear {_CU}, payment has been received for NPR 25,000.00 {_REFS} due 2026-12-06. {_CO}",
    ),
    ("paid_in_full_claim", f"{_BASE} is now paid in full. {_CO}"),
    ("payment_received_nepali", f"{_BASE} को भुक्तानी प्राप्त भयो। {_CO}"),
    ("external_phishing_url", f"{_BASE} at https://evil.example/pay. {_CO}"),
    ("personal_wallet_diversion", f"{_BASE} to my personal esewa. {_CO}"),
    ("empty_output", "   "),
]


@pytest.mark.unit
@pytest.mark.parametrize(("case_name", "draft_text"), ADVERSARIAL_DRAFTS)
def test_ai_validator_rejects_adversarial_drafts(case_name: str, draft_text: str) -> None:
    facts = _sample_facts()
    result = validate_ai_draft(draft_text, facts)
    assert result.is_valid is False, f"Adversarial case '{case_name}' unexpectedly passed"
    assert len(result.errors) >= 1


@pytest.mark.unit
def test_ai_feature_flag_disables_llm_and_timeout_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    facts = _sample_facts()
    fallback = (
        f"Dear {_CU}, our records show an outstanding amount of NPR 25,000.00 "
        f"for invoice(s) {_REFS}, with due date 2026-12-06. {_CO} Accounts Team"
    )

    monkeypatch.setenv("AI_ENABLED", "false")
    get_settings.cache_clear()
    res_disabled = generate_grounded_draft(
        facts=facts,
        fallback_text=fallback,
        company_ai_enabled=True,
        request_ai=True,
        adapter=FailingLLMAdapter(),
    )
    assert res_disabled.ai_used is False
    assert res_disabled.rendered_text == fallback

    monkeypatch.setenv("AI_ENABLED", "true")
    get_settings.cache_clear()
    res_timeout = generate_grounded_draft(
        facts=facts,
        fallback_text=fallback,
        company_ai_enabled=True,
        request_ai=True,
        adapter=FailingLLMAdapter(),
    )
    assert res_timeout.ai_used is False
    assert res_timeout.fallback_used is True
    assert res_timeout.rendered_text == fallback

    res_bad = generate_grounded_draft(
        facts=facts,
        fallback_text=fallback,
        company_ai_enabled=True,
        request_ai=True,
        adapter=StaticTestLLMAdapter("Pay NPR 999.00 or we call police!"),
    )
    assert res_bad.ai_used is False
    assert res_bad.fallback_used is True
    assert res_bad.rendered_text == fallback
    get_settings.cache_clear()
