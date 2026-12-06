"""Template registry, placeholder validation, approved EN+NE defaults, and rendering."""

from __future__ import annotations

import re
import string
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.ai_assistant.drafts import format_npr_plain
from shared.db.models.enums import ChannelType, LanguageCode, ReminderStage
from shared.db.models.notifications import MessageTemplate
from shared.schemas.messaging import GroundedFacts
from shared.security.audit import AuditService

ALLOWED_PLACEHOLDERS: frozenset[str] = frozenset(
    {"customer_name", "amount", "invoice_reference", "due_date", "company_name"}
)
REQUIRED_PLACEHOLDERS: frozenset[str] = frozenset(
    {"customer_name", "amount", "invoice_reference", "due_date", "company_name"}
)
_FIELD_FORMATTER = string.Formatter()
_BRACE_CHECK_RE = re.compile(r"\{([^{}]*)\}")


@dataclass(frozen=True)
class DefaultTemplateSpec:
    stage: ReminderStage
    channel: ChannelType
    language: LanguageCode
    subject: str | None
    content: str


PDF_10_4_EN_BODY = (
    "Dear {customer_name}, our records show an outstanding amount of NPR {amount} "
    "for invoice(s) {invoice_reference}, with due date {due_date}. "
    "Kindly review and arrange payment according to our agreed terms. "
    "If payment has already been made, please share the payment reference or contact "
    "our accounts team so we can verify and update our records. "
    "{company_name} Accounts Team"
)

_EN_BY_STAGE: dict[ReminderStage, tuple[str, str]] = {
    ReminderStage.PRE_DUE: (
        "Upcoming payment reminder",
        (
            "Dear {customer_name}, this is a gentle reminder that invoice(s) {invoice_reference} "
            "for NPR {amount} will fall due on {due_date}. Kindly plan payment as per "
            "agreed terms. "
            "If payment has already been made, please share the payment reference with "
            "{company_name} Accounts Team."
        ),
    ),
    ReminderStage.DUE_TODAY: (
        "Payment due reminder",
        PDF_10_4_EN_BODY,
    ),
    ReminderStage.OVERDUE_1: (
        "Overdue payment reminder",
        (
            "Dear {customer_name}, our records show NPR {amount} remains outstanding for "
            "invoice(s) {invoice_reference}, which was due on {due_date}. "
            "Kindly arrange payment at your earliest convenience. If already paid, "
            "please share the payment reference with {company_name} Accounts Team."
        ),
    ),
    ReminderStage.OVERDUE_2: (
        "Second overdue payment notice",
        (
            "Dear {customer_name}, invoice(s) {invoice_reference} totaling NPR {amount} "
            "(due date {due_date}) remain overdue in our ledger. "
            "Please arrange settlement or reply with payment reference details so we can "
            "reconcile your account. {company_name} Accounts Team"
        ),
    ),
    ReminderStage.FINAL_NOTICE: (
        "Formal overdue account notice",
        (
            "Dear {customer_name}, despite earlier reminders, NPR {amount} for invoice(s) "
            "{invoice_reference} (due date {due_date}) remains unpaid as of our latest sync. "
            "Please contact {company_name} Accounts Team promptly with payment confirmation or "
            "settlement timeline."
        ),
    ),
}

_NE_BY_STAGE: dict[ReminderStage, tuple[str, str]] = {
    ReminderStage.PRE_DUE: (
        "भुक्तानी मिति पूर्व सूचना",
        (
            "आदरणीय {customer_name}, हाम्रो अभिलेख अनुसार बिल नं. {invoice_reference} को "
            "बाँकी रकम रु. {amount} को भुक्तानी मिति {due_date} नजिकिँदैछ। "
            "कृपया समयमै भुक्तानी व्यवस्था गरिदिनुहुन अनुरोध गर्दछौं। "
            "भुक्तानी गरिसक्नुभएको भए विवरण पठाइदिनुहोस् — {company_name} लेखा शाखा।"
        ),
    ),
    ReminderStage.DUE_TODAY: (
        "भुक्तानी मिति स्मरणपत्र",
        (
            "आदरणीय {customer_name}, हाम्रो अभिलेख अनुसार बिल नं. {invoice_reference} "
            "(भुक्तानी मिति {due_date}) को जम्मा बाँकी रकम रु. {amount} रहेको छ। "
            "कृपया समयमै भुक्तानी व्यवस्था गरिदिनुहुन अनुरोध गर्दछौं। "
            "भुक्तानी गरिसक्नुभएको भए कृपया विवरण पठाइदिनुहोस् — {company_name} लेखा शाखा।"
        ),
    ),
    ReminderStage.OVERDUE_1: (
        "म्याद नाघेको भुक्तानी स्मरणपत्र",
        (
            "आदरणीय {customer_name}, बिल नं. {invoice_reference} (भुक्तानी मिति {due_date}) "
            "अनुसारको बाँकी रकम रु. {amount} म्याद नाघेको अभिलेखमा देखिएको छ। "
            "कृपया छिटो भुक्तानी वा भुक्तानी रसिद विवरण {company_name} लेखा शाखामा पठाइदिनुहोला।"
        ),
    ),
    ReminderStage.OVERDUE_2: (
        "दोस्रो म्याद नाघेको भुक्तानी सूचना",
        (
            "आदरणीय {customer_name}, बिल नं. {invoice_reference} को रु. {amount} "
            "(भुक्तानी मिति {due_date}) हालसम्म बाँकी रहेको देखिएको छ। "
            "कृपया खाता मिलानका लागि भुक्तानी व्यवस्था वा रसिद जानकारी {company_name} लेखा शाखामा "
            "पठाइदिनुहुन अनुरोध छ।"
        ),
    ),
    ReminderStage.FINAL_NOTICE: (
        "अन्तिम औपचारिक बक्यौता सूचना",
        (
            "आदरणीय {customer_name}, अघिल्ला स्मरणपत्रहरू पश्चात पनि बिल नं. {invoice_reference} "
            "(भुक्तानी मिति {due_date}) को रु. {amount} बाँकी रहेको छ। "
            "कृपया तत्काल {company_name} लेखा शाखासँग सम्पर्क गरी भुक्तानी पुष्टि गरिदिनुहोला।"
        ),
    ),
}


def build_default_template_catalog() -> list[DefaultTemplateSpec]:
    """Return approved English + Nepali templates across all stages and active channels."""
    specs: list[DefaultTemplateSpec] = []
    channels = (ChannelType.WHATSAPP, ChannelType.SMS, ChannelType.EMAIL)
    for stage in (
        ReminderStage.PRE_DUE,
        ReminderStage.DUE_TODAY,
        ReminderStage.OVERDUE_1,
        ReminderStage.OVERDUE_2,
        ReminderStage.FINAL_NOTICE,
    ):
        en_subject, en_body = _EN_BY_STAGE[stage]
        ne_subject, ne_body = _NE_BY_STAGE[stage]
        for ch in channels:
            specs.append(
                DefaultTemplateSpec(
                    stage=stage,
                    channel=ch,
                    language=LanguageCode.EN,
                    subject=en_subject if ch in {ChannelType.EMAIL, ChannelType.WHATSAPP} else None,
                    content=en_body,
                )
            )
            specs.append(
                DefaultTemplateSpec(
                    stage=stage,
                    channel=ch,
                    language=LanguageCode.NE,
                    subject=ne_subject if ch in {ChannelType.EMAIL, ChannelType.WHATSAPP} else None,
                    content=ne_body,
                )
            )
    return specs


def validate_template_content(content: str, subject: str | None = None) -> list[str]:
    """Validate template syntax, placeholder names, and required factual anchors."""
    errors: list[str] = []
    text = content.strip()
    if len(text) < 20:
        errors.append("Template content must be at least 20 characters")
        return errors

    found_placeholders: set[str] = set()
    try:
        for _, field_name, format_spec, conversion in _FIELD_FORMATTER.parse(text):
            if field_name is None:
                continue
            if not field_name or format_spec or conversion:
                errors.append(f"Unsupported placeholder format '{{{field_name}}}'")
                continue
            if field_name not in ALLOWED_PLACEHOLDERS:
                errors.append(
                    f"Unknown placeholder '{{{field_name}}}'; allowed: "
                    f"{', '.join(sorted(ALLOWED_PLACEHOLDERS))}"
                )
            else:
                found_placeholders.add(field_name)
    except ValueError as err:
        errors.append(f"Malformed placeholder syntax: {err}")

    missing_required = sorted(REQUIRED_PLACEHOLDERS - found_placeholders)
    if missing_required:
        errors.append(
            "Template missing required placeholders: "
            + ", ".join(f"{{{m}}}" for m in missing_required)
        )

    if subject:
        try:
            for _, field_name, _, _ in _FIELD_FORMATTER.parse(subject):
                if field_name is not None and field_name not in ALLOWED_PLACEHOLDERS:
                    errors.append(f"Unknown subject placeholder '{{{field_name}}}'")
        except ValueError as err:
            errors.append(f"Malformed subject placeholder syntax: {err}")

    return errors


def seed_default_templates(db: Session, *, company_id: int) -> int:
    """Idempotently seed approved v1 EN + NE templates for all stages and channels."""
    inserted = 0
    now = datetime.now(UTC)
    for spec in build_default_template_catalog():
        existing = db.execute(
            select(MessageTemplate).where(
                MessageTemplate.company_id == company_id,
                MessageTemplate.channel == spec.channel,
                MessageTemplate.language == spec.language,
                MessageTemplate.stage == spec.stage,
                MessageTemplate.version == 1,
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                MessageTemplate(
                    company_id=company_id,
                    channel=spec.channel,
                    language=spec.language,
                    stage=spec.stage,
                    version=1,
                    subject=spec.subject,
                    approved_content=spec.content,
                    is_approved=True,
                    approved_at=now,
                )
            )
            inserted += 1
    db.flush()
    return inserted


def create_template_version(
    db: Session,
    *,
    company_id: int,
    channel: ChannelType,
    language: LanguageCode,
    stage: ReminderStage,
    subject: str | None,
    content: str,
    approve_immediately: bool,
    actor_user_id: int,
    actor_role: str,
) -> MessageTemplate:
    """Validate and persist a new versioned message template."""
    if channel == ChannelType.NONE:
        raise ValueError("Cannot create template for channel 'none'")
    errors = validate_template_content(content, subject=subject)
    if errors:
        raise ValueError("; ".join(errors))

    existing_versions = list(
        db.execute(
            select(MessageTemplate.version)
            .where(
                MessageTemplate.company_id == company_id,
                MessageTemplate.channel == channel,
                MessageTemplate.language == language,
                MessageTemplate.stage == stage,
            )
            .order_by(MessageTemplate.version.desc())
        )
        .scalars()
        .all()
    )
    next_ver = (existing_versions[0] + 1) if existing_versions else 1
    now = datetime.now(UTC)
    tpl = MessageTemplate(
        company_id=company_id,
        channel=channel,
        language=language,
        stage=stage,
        version=next_ver,
        subject=subject.strip() if subject else None,
        approved_content=content.strip(),
        is_approved=approve_immediately,
        approved_by=actor_user_id if approve_immediately else None,
        approved_at=now if approve_immediately else None,
    )
    db.add(tpl)
    db.flush()
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="template.created",
        entity_type="message_template",
        entity_id=tpl.id,
        after={
            "channel": channel.value,
            "language": language.value,
            "stage": stage.value,
            "version": next_ver,
            "is_approved": approve_immediately,
        },
    )
    db.commit()
    db.refresh(tpl)
    return tpl


def approve_template_version(
    db: Session,
    *,
    company_id: int,
    template_id: int,
    actor_user_id: int,
    actor_role: str,
) -> MessageTemplate:
    """Mark a validated template version as approved for production sending."""
    tpl = db.execute(
        select(MessageTemplate).where(
            MessageTemplate.id == template_id,
            MessageTemplate.company_id == company_id,
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise ValueError(f"Template {template_id} not found")
    errors = validate_template_content(tpl.approved_content, subject=tpl.subject)
    if errors:
        raise ValueError("; ".join(errors))

    tpl.is_approved = True
    tpl.approved_by = actor_user_id
    tpl.approved_at = datetime.now(UTC)
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="template.approved",
        entity_type="message_template",
        entity_id=tpl.id,
        after={"version": tpl.version, "is_approved": True},
    )
    db.commit()
    db.refresh(tpl)
    return tpl


def select_approved_template(
    db: Session,
    *,
    company_id: int,
    channel: ChannelType,
    language: LanguageCode,
    stage: ReminderStage,
) -> MessageTemplate:
    """Resolve latest approved template, lazily seeding defaults if company has none."""
    tpl = db.execute(
        select(MessageTemplate)
        .where(
            MessageTemplate.company_id == company_id,
            MessageTemplate.channel == channel,
            MessageTemplate.language == language,
            MessageTemplate.stage == stage,
            MessageTemplate.is_approved.is_(True),
        )
        .order_by(MessageTemplate.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if tpl is not None:
        return tpl

    # Ensure default catalog is seeded cleanly once, then retry exact and fallback lookups
    seed_default_templates(db, company_id=company_id)
    for lang_cand in (language, LanguageCode.EN):
        for ch_cand in (channel, ChannelType.WHATSAPP, ChannelType.EMAIL):
            found = db.execute(
                select(MessageTemplate)
                .where(
                    MessageTemplate.company_id == company_id,
                    MessageTemplate.channel == ch_cand,
                    MessageTemplate.language == lang_cand,
                    MessageTemplate.stage == stage,
                    MessageTemplate.is_approved.is_(True),
                )
                .order_by(MessageTemplate.version.desc())
                .limit(1)
            ).scalar_one_or_none()
            if found is not None:
                return found

    raise ValueError(
        f"No approved template found for {stage.value}/{channel.value}/{language.value}"
    )


def render_template_text(template: MessageTemplate, facts: GroundedFacts) -> tuple[str | None, str]:
    """Render approved template using verified GroundedFacts."""
    amount_str = format_npr_plain(Decimal(facts.amount_npr))
    refs_str = ", ".join(facts.invoice_refs)
    due_str = facts.due_date.isoformat()
    values = {
        "customer_name": facts.customer_name,
        "amount": amount_str,
        "invoice_reference": refs_str,
        "due_date": due_str,
        "company_name": facts.company_name,
    }
    rendered_body = template.approved_content.format(**values)
    rendered_subject = template.subject.format(**values) if template.subject else None
    return rendered_subject, rendered_body
