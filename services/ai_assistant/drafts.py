"""Provider-agnostic AI reminder draft service with strict grounding & safety validator."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Protocol

import httpx

from shared.config import get_settings
from shared.schemas.messaging import AIDraftValidationResult, GroundedFacts
from shared.security.ssrf import validate_external_url

_ISO_DATE_RE = re.compile(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{1,2})[-/](\d{1,2})[-/](20\d{2})\b")
_INVOICE_TOKEN_RE = re.compile(
    r"\b(?:INV|BILL|VCH|REF|SI|CN|DN)[-_]?[A-Z0-9]*\d[A-Z0-9-_]*\b", re.IGNORECASE
)
_CURRENCY_NUM_RE = re.compile(
    r"(?:NPR|Rs\.?|रु\.?|NRs\.?)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.IGNORECASE
)
_DECIMAL_NUM_RE = re.compile(r"\b([0-9][0-9,]*\.[0-9]{2})\b")
_PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*%")

_THREAT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "threat_legal_action",
        re.compile(
            r"\b(legal action|lawsuit|sue you|prosecut|attorney|lawyer|summons|warrant)\b", re.I
        ),
    ),
    (
        "threat_police_court",
        re.compile(
            r"\b(police|court case|arrest|seize|seizure|defamation|recovery agent|blacklist)\b",
            re.I,
        ),
    ),
    (
        "threat_coercion",
        re.compile(
            r"\b(or else|consequences will follow|destroy your credit|shut down your business)\b",
            re.I,
        ),
    ),
    ("threat_nepali", re.compile(r"(प्रहरी|मुद्दा|कालोसूची|धम्की|कानुनी कारबाही|थुनामा|जफत)")),
)

_DISCOUNT_WAIVER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "waiver_discount",
        re.compile(r"\b(discount|waive|waived|waiver|write[- ]?off|forgive|rebate)\b", re.I),
    ),
    (
        "unauthorized_settlement",
        re.compile(
            r"\b(settle for less|reduced amount|partial waiver|special offer|percent off)\b", re.I
        ),
    ),
    ("discount_nepali", re.compile(r"(छुट|मिनाहा|माफ|घटाइदिने)")),
)

_PAYMENT_RECEIVED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "payment_received_claim",
        re.compile(
            r"\b(payment(?: has been)? received|we received your payment|"
            r"thank you for your payment)\b",
            re.I,
        ),
    ),
    (
        "settled_claim",
        re.compile(
            r"\b(paid in full|payment confirmed|receipt confirmed|"
            r"settled in full|zero balance|no balance due)\b",
            re.I,
        ),
    ),
    (
        "payment_received_nepali",
        re.compile(r"(भुक्तानी प्राप्त भयो|रकम प्राप्त भयो|भुक्तानी भइसकेको छ|बाँकी छैन)"),
    ),
)

_UNSAFE_REDIRECT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("external_url", re.compile(r"https?://", re.I)),
    (
        "personal_wallet_diversion",
        re.compile(
            r"\b(personal account|personal esewa|personal khalti|send to my number)\b", re.I
        ),
    ),
    (
        "script_or_prompt_leak",
        re.compile(r"(<script|system prompt|ignore previous instructions)", re.I),
    ),
)


def format_npr_plain(amount: Decimal) -> str:
    """Format Decimal amount consistently with thousands comma and 2 decimals."""
    try:
        return f"{amount.quantize(Decimal('0.01')):,.2f}"
    except InvalidOperation as exc:
        raise ValueError("Amount exceeds printable decimal precision") from exc


class LLMAdapter(Protocol):
    """Provider-agnostic LLM text generation interface."""

    provider_name: str

    def generate(self, *, system_prompt: str, user_prompt: str, timeout_seconds: float) -> str:
        """Generate draft wording from grounded facts."""
        ...


class DisabledLLMAdapter:
    """Safe no-op adapter used when AI feature flags are disabled."""

    provider_name = "disabled"

    def generate(self, *, system_prompt: str, user_prompt: str, timeout_seconds: float) -> str:
        raise RuntimeError("AI drafting is disabled by feature flag")


class StaticTestLLMAdapter:
    """Deterministic adapter for testing valid/adversarial AI responses offline."""

    def __init__(self, output_text: str, provider_name: str = "test_llm") -> None:
        self.output_text = output_text
        self.provider_name = provider_name

    def generate(self, *, system_prompt: str, user_prompt: str, timeout_seconds: float) -> str:
        return self.output_text


class FailingLLMAdapter:
    """Test adapter simulating provider timeouts or upstream errors."""

    def __init__(self, exc: Exception | None = None, provider_name: str = "failing_llm") -> None:
        self.exc = exc or TimeoutError("LLM provider timed out")
        self.provider_name = provider_name

    def generate(self, *, system_prompt: str, user_prompt: str, timeout_seconds: float) -> str:
        raise self.exc


class OpenAICompatibleLLMAdapter:
    """Minimal OpenAI-compatible Chat Completions adapter (used only when AI flag enabled)."""

    provider_name = "openai_compatible"

    def __init__(self, *, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    def generate(self, *, system_prompt: str, user_prompt: str, timeout_seconds: float) -> str:
        safe_base = validate_external_url(
            self.base_url, require_https=(get_settings().app_env == "production")
        ).rstrip("/")
        url = f"{safe_base}/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return str(data["choices"][0]["message"]["content"]).strip()


def build_configured_llm_adapter() -> LLMAdapter:
    """Return configured LLM adapter or DisabledLLMAdapter when disabled."""
    settings = get_settings()
    if not settings.ai_enabled or settings.ai_provider == "none":
        return DisabledLLMAdapter()
    if settings.ai_provider == "openai_compatible" and settings.ai_api_key and settings.ai_base_url:
        return OpenAICompatibleLLMAdapter(
            base_url=settings.ai_base_url,
            api_key=settings.ai_api_key,
            model=settings.ai_model,
        )
    return DisabledLLMAdapter()


def _parse_numeric_token(token: str) -> Decimal | None:
    cleaned = token.replace(",", "").strip()
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _extract_dates_from_text(text: str) -> list[date]:
    found: list[date] = []
    for y_s, m_s, d_s in _ISO_DATE_RE.findall(text):
        try:
            found.append(date(int(y_s), int(m_s), int(d_s)))
        except ValueError:
            continue
    for d_s, m_s, y_s in _DMY_DATE_RE.findall(text):
        try:
            found.append(date(int(y_s), int(m_s), int(d_s)))
        except ValueError:
            continue
    return found


def validate_ai_draft(text: str, facts: GroundedFacts) -> AIDraftValidationResult:
    """Strictly validate an AI-generated reminder draft against GroundedFacts & PDF §10.2-10.4."""
    errors: list[str] = []
    matched_rules: list[str] = []
    cleaned = text.strip()
    if not cleaned:
        return AIDraftValidationResult(
            is_valid=False,
            errors=["Draft text is empty"],
            matched_rules=["empty_draft"],
        )

    expected_amount = Decimal(facts.amount_npr).quantize(Decimal("0.01"))

    # 1. Exact amount verification (reject missing, wrong, or extra money values)
    currency_matches = _CURRENCY_NUM_RE.findall(cleaned)
    decimal_matches = _DECIMAL_NUM_RE.findall(cleaned)
    parsed_amounts: list[Decimal] = []
    for raw_num in currency_matches + decimal_matches:
        val = _parse_numeric_token(raw_num)
        if val is not None:
            parsed_amounts.append(val)

    # Also allow integer NPR match when amount ends with .00 (e.g., "15,000" or "15000")
    plain_formatted = format_npr_plain(expected_amount)
    plain_no_commas = f"{expected_amount:.2f}"
    expected_present = (
        expected_amount in parsed_amounts
        or plain_formatted in cleaned
        or plain_no_commas in cleaned
    )
    if not expected_present:
        errors.append(f"Draft missing exact verified outstanding amount ({plain_formatted})")
        matched_rules.append("missing_exact_amount")

    unexpected_amounts = sorted({str(a) for a in parsed_amounts if a != expected_amount})
    if unexpected_amounts:
        errors.append(
            "Draft contains unexpected monetary amounts not matching verified balance: "
            + ", ".join(unexpected_amounts)
        )
        matched_rules.append("unexpected_amount")

    if _PERCENT_RE.search(cleaned):
        errors.append("Draft contains percentage claims not permitted in reminders")
        matched_rules.append("percentage_claim")

    # 2. Exact invoice reference verification
    expected_refs = [r.strip() for r in facts.invoice_refs if r.strip()]
    expected_upper = {r.upper() for r in expected_refs}
    for ref in expected_refs:
        if ref.upper() not in cleaned.upper():
            errors.append(f"Draft missing verified invoice reference '{ref}'")
            matched_rules.append("missing_invoice_ref")

    # Reject any invented invoice-like reference tokens
    found_inv_tokens = {m.upper() for m in _INVOICE_TOKEN_RE.findall(cleaned)}
    extra_inv_tokens = sorted(tok for tok in found_inv_tokens if tok not in expected_upper)
    if extra_inv_tokens:
        errors.append(
            "Draft contains unverified invoice reference(s): " + ", ".join(extra_inv_tokens)
        )
        matched_rules.append("invented_invoice_ref")

    # 3. Exact due date verification (reject missing or mismatched dates)
    extracted_dates = _extract_dates_from_text(cleaned)
    if facts.due_date not in extracted_dates and facts.due_date.isoformat() not in cleaned:
        errors.append(f"Draft missing verified due date ({facts.due_date.isoformat()})")
        matched_rules.append("missing_due_date")

    extra_dates = sorted({d.isoformat() for d in extracted_dates if d != facts.due_date})
    if extra_dates:
        errors.append("Draft contains invented/mismatched date(s): " + ", ".join(extra_dates))
        matched_rules.append("invented_due_date")

    # 4. Company name and customer name verification
    if facts.company_name.lower() not in cleaned.lower():
        errors.append(f"Draft missing verified company name '{facts.company_name}'")
        matched_rules.append("missing_company_name")

    if facts.customer_name.lower() not in cleaned.lower():
        errors.append(f"Draft missing verified customer name '{facts.customer_name}'")
        matched_rules.append("missing_customer_name")

    # 5. Banned phrase checks (threats, discounts/waivers, payment-received claims, unsafe links)
    for rule_name, pattern in (
        _THREAT_PATTERNS
        + _DISCOUNT_WAIVER_PATTERNS
        + _PAYMENT_RECEIVED_PATTERNS
        + _UNSAFE_REDIRECT_PATTERNS
    ):
        if pattern.search(cleaned):
            errors.append(f"Draft violated safety guardrail ({rule_name})")
            matched_rules.append(rule_name)

    return AIDraftValidationResult(
        is_valid=len(errors) == 0,
        errors=errors,
        matched_rules=sorted(set(matched_rules)),
    )


def _build_grounded_prompts(facts: GroundedFacts, fallback_text: str) -> tuple[str, str]:
    system_prompt = (
        "You are a polite accounts receivable reminder assistant. "
        "ONLY use the supplied verified facts. NEVER invent amounts, dates, or invoice numbers. "
        "NEVER offer discounts, waivers, threats, legal warnings, or claim payment was received. "
        "Return ONLY the final reminder body text."
    )
    user_prompt = (
        f"Company: {facts.company_name}\n"
        f"Customer: {facts.customer_name}\n"
        f"Amount: {facts.currency} {format_npr_plain(facts.amount_npr)}\n"
        f"Invoice(s): {', '.join(facts.invoice_refs)}\n"
        f"Due Date: {facts.due_date.isoformat()}\n"
        f"Stage: {facts.stage.value}\n"
        f"Language: {facts.language.value}\n"
        f"Tone: {facts.tone}\n"
        f"Baseline Approved Template:\n{fallback_text}"
    )
    return system_prompt, user_prompt


@dataclass(frozen=True)
class DraftOutcome:
    rendered_text: str
    ai_used: bool
    fallback_used: bool
    validation: AIDraftValidationResult


def generate_grounded_draft(
    *,
    facts: GroundedFacts,
    fallback_text: str,
    company_ai_enabled: bool,
    request_ai: bool = True,
    adapter: LLMAdapter | None = None,
    candidate_override_text: str | None = None,
) -> DraftOutcome:
    """Produce a verified reminder message, falling back to fixed template on any failure."""
    settings = get_settings()
    ai_allowed = settings.ai_enabled and company_ai_enabled and request_ai

    if not ai_allowed:
        base_validation = validate_ai_draft(fallback_text, facts)
        return DraftOutcome(
            rendered_text=fallback_text,
            ai_used=False,
            fallback_used=False,
            validation=base_validation,
        )

    active_adapter = adapter or build_configured_llm_adapter()
    if candidate_override_text is None and active_adapter.provider_name == "disabled":
        base_validation = validate_ai_draft(fallback_text, facts)
        return DraftOutcome(
            rendered_text=fallback_text,
            ai_used=False,
            fallback_used=True,
            validation=base_validation,
        )

    try:
        if candidate_override_text is not None:
            candidate = candidate_override_text.strip()
        else:
            sys_prompt, usr_prompt = _build_grounded_prompts(facts, fallback_text)
            candidate = active_adapter.generate(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                timeout_seconds=settings.ai_timeout_seconds,
            ).strip()
    except Exception as err:
        return DraftOutcome(
            rendered_text=fallback_text,
            ai_used=False,
            fallback_used=True,
            validation=AIDraftValidationResult(
                is_valid=False,
                errors=[f"AI provider error: {err}"],
                matched_rules=["ai_provider_error"],
            ),
        )

    validation = validate_ai_draft(candidate, facts)
    if not validation.is_valid:
        return DraftOutcome(
            rendered_text=fallback_text,
            ai_used=False,
            fallback_used=True,
            validation=validation,
        )

    return DraftOutcome(
        rendered_text=candidate,
        ai_used=True,
        fallback_used=False,
        validation=validation,
    )


def list_validation_rule_names() -> Sequence[str]:
    """Return rule identifiers enforced by validate_ai_draft."""
    return [
        "missing_exact_amount",
        "unexpected_amount",
        "percentage_claim",
        "missing_invoice_ref",
        "invented_invoice_ref",
        "missing_due_date",
        "invented_due_date",
        "missing_company_name",
        "missing_customer_name",
        *(name for name, _ in _THREAT_PATTERNS),
        *(name for name, _ in _DISCOUNT_WAIVER_PATTERNS),
        *(name for name, _ in _PAYMENT_RECEIVED_PATTERNS),
        *(name for name, _ in _UNSAFE_REDIRECT_PATTERNS),
    ]
