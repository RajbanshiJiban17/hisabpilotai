"""Zero-hallucination, SQL-grounded bilingual (English + Nepali) receivables Copilot."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from services.ai_assistant.drafts import format_npr_plain
from services.messaging.diagnostics import diagnose_messaging_pipeline
from services.messaging.orchestrator import (
    enqueue_notifications_from_policy,
    process_company_queue,
    set_queue_paused,
)
from services.messaging.templates import render_template_text, select_approved_template
from services.reporting.owner_dashboard import build_owner_dashboard
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import (
    ApprovalDecision,
    ChannelType,
    ConsentStatus,
    ExceptionStatus,
    InvoiceStatus,
    LanguageCode,
    PartyStatus,
    ReminderStage,
    SendMode,
)
from shared.db.models.notifications import ApprovalTask, ExceptionRecord, Notification
from shared.db.models.receivables import DoNotContact, Invoice, Party, PartyContact
from shared.schemas.assistant import (
    ChatbotActionRequest,
    ChatbotActionResponse,
    ChatbotActionSuggestion,
    ChatbotCardRow,
    ChatbotQueryRequest,
    ChatbotQueryResponse,
)
from shared.schemas.messaging import GroundedFacts
from shared.security.audit import AuditService
from shared.security.rbac import ROLE_PERMISSIONS, Permission

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
_ROMAN_NEPALI_WORDS = frozenset(
    {
        "kasko",
        "kaslai",
        "kati",
        "baki",
        "baaki",
        "uthaunu",
        "uthaune",
        "pareu",
        "paryo",
        "aaja",
        "kina",
        "gayena",
        "aayena",
        "aaudaina",
        "herau",
        "vanosh",
        "bhanus",
        "bhan",
        "garnu",
        "garne",
        "pathau",
        "pathaune",
        "hisab",
        "chha",
        "xa",
        "xaina",
        "chaina",
        "sabai",
        "tyo",
        "yesko",
        "usko",
        "tesko",
        "maile",
        "malai",
        "hamro",
        "pani",
        "raixa",
        "rakhnu",
        "milau",
        "milaideu",
        "deu",
        "dinus",
        "namaste",
        "namaskar",
        "sanchai",
        "kasto",
    }
)
_QUERY_STOPWORDS = _ROMAN_NEPALI_WORDS | frozenset(
    {
        "who",
        "what",
        "which",
        "whose",
        "how",
        "much",
        "many",
        "why",
        "when",
        "where",
        "owes",
        "owe",
        "owed",
        "outstanding",
        "overdue",
        "due",
        "today",
        "balance",
        "balances",
        "payment",
        "payments",
        "invoice",
        "invoices",
        "bill",
        "bills",
        "party",
        "parties",
        "customer",
        "customers",
        "client",
        "clients",
        "collect",
        "collection",
        "collections",
        "priority",
        "priorities",
        "suggest",
        "suggestion",
        "suggestions",
        "recommend",
        "reminder",
        "reminders",
        "message",
        "messages",
        "sms",
        "whatsapp",
        "email",
        "send",
        "sending",
        "sent",
        "deliver",
        "delivery",
        "not",
        "working",
        "going",
        "out",
        "summary",
        "overview",
        "status",
        "report",
        "check",
        "show",
        "list",
        "all",
        "top",
        "best",
        "help",
        "please",
        "for",
        "from",
        "with",
        "this",
        "that",
        "them",
        "their",
        "his",
        "her",
        "the",
        "and",
        "are",
        "is",
        "ko",
        "lai",
        "ma",
        "ta",
        "ni",
        "ho",
        "haru",
        "ekdam",
        "real",
    }
)


def _fmt_npr(val: Decimal | str | int | float | None) -> str:
    dec = Decimal(str(val)) if val is not None else Decimal("0.00")
    return f"NPR {format_npr_plain(dec)}"


def _detect_language(text: str, requested: str) -> LanguageCode:
    if requested == "ne":
        return LanguageCode.NE
    if requested == "en":
        return LanguageCode.EN
    if _DEVANAGARI_RE.search(text):
        return LanguageCode.NE
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    if tokens & _ROMAN_NEPALI_WORDS:
        return LanguageCode.NE
    return LanguageCode.EN


def _user_has_perm(user: User, perm: Permission) -> bool:
    return perm in ROLE_PERMISSIONS.get(user.role, frozenset())


def _default_quick_prompts(lang: LanguageCode) -> list[str]:
    if lang == LanguageCode.NE:
        return [
            "कसको कति बाँकी छ?",
            "आज कसलाई payment reminder पठाउने?",
            "म्यासेज किन गइरहेको छैन?",
            "आजको समग्र हिसाब र सुझाव दिनुहोस्",
        ]
    return [
        "Who owes how much right now?",
        "Who should we collect payments from today?",
        "Why aren't reminders going out?",
        "Give me today's collection summary & suggestions",
    ]


def _find_matching_party(
    db: Session,
    *,
    company_id: int,
    query_text: str,
    context_party_id: int | None,
) -> Party | None:
    lower_q = query_text.strip().lower()

    # Direct BUSY party code (e.g., PTY-0005)
    code_match = re.search(r"\b(PTY[-_ ]?\d{1,6})\b", query_text, re.IGNORECASE)
    if code_match:
        code_norm = code_match.group(1).upper().replace(" ", "")
        party = db.execute(
            select(Party).where(
                Party.company_id == company_id,
                func.upper(Party.busy_party_code) == code_norm,
            )
        ).scalar_one_or_none()
        if party is not None:
            return party

    # Direct invoice ref lookup (e.g., INV/2083/00021)
    inv_match = re.search(r"\b((?:INV|BILL|VCH|REF)[/-][A-Z0-9/-]{2,32})\b", query_text, re.I)
    if inv_match:
        inv_num = inv_match.group(1).strip()
        inv = db.execute(
            select(Invoice).where(
                Invoice.company_id == company_id,
                func.lower(Invoice.invoice_number) == inv_num.lower(),
            )
        ).scalar_one_or_none()
        if inv is not None:
            return db.execute(
                select(Party).where(Party.id == inv.party_id, Party.company_id == company_id)
            ).scalar_one_or_none()

    # Follow-up pronoun resolution using active UI/chat context party
    if context_party_id is not None and any(
        tok in lower_q.split()
        for tok in ("tyo", "tesko", "yesko", "usko", "them", "their", "this", "that")
    ):
        ctx_p = db.execute(
            select(Party).where(Party.id == context_party_id, Party.company_id == company_id)
        ).scalar_one_or_none()
        if ctx_p is not None:
            return ctx_p

    # Extract meaningful non-stopword search terms for fuzzy name match
    words = [
        w
        for w in re.findall(r"[a-zA-Z0-9\u0900-\u097f]{3,}", lower_q)
        if w not in _QUERY_STOPWORDS and not w.isdigit()
    ]
    if not words:
        return None

    for term in words:
        matches = list(
            db.execute(
                select(Party)
                .where(
                    Party.company_id == company_id,
                    or_(
                        Party.normalized_name.contains(term),
                        func.lower(Party.display_name).contains(term),
                        func.lower(Party.busy_party_code).contains(term),
                    ),
                )
                .order_by(Party.id.asc())
                .limit(5)
            )
            .scalars()
            .all()
        )
        if matches:
            return matches[0]
    return None


def _classify_intent(query_text: str, matched_party: Party | None) -> str:
    q = query_text.strip().lower()
    tokens = set(re.findall(r"[a-zA-Z0-9\u0900-\u097f]+", q))

    diag_kws = (
        "kina",
        "why",
        "not sending",
        "not going",
        "not coming",
        "aayena",
        "aaudaina",
        "aai raxaina",
        "aaudai",
        "gayena",
        "paused",
        "dry_run",
        "diagnos",
        "किन",
        "आएन",
        "गएन",
        "पठाइएन",
    )
    if any(k in q for k in diag_kws) and any(
        m in q
        for m in ("message", "msg", "reminder", "sms", "whatsapp", "email", "म्यासेज", "रिमाइन्डर")
    ):
        return "messaging_diagnostics"
    if any(k in q for k in ("diagnos", "queue status", "smtp", "whatsapp config", "real message")):
        return "messaging_diagnostics"

    if matched_party is not None:
        return "party_detail"

    greeting_words = {
        "hi",
        "hello",
        "hey",
        "namaste",
        "namaskar",
        "sanchai",
        "नमस्ते",
        "नमस्कार",
        "हाय",
        "हेल्लो",
    }
    greeting_phrases = ("good morning", "good afternoon", "good evening", "k xa", "ke xa", "के छ")
    has_ledger_term = bool(
        tokens
        & {
            "baki",
            "baaki",
            "owe",
            "owes",
            "due",
            "overdue",
            "payment",
            "invoice",
            "bill",
            "hisab",
            "summary",
            "approval",
            "exception",
            "message",
            "reminder",
            "uthaunu",
            "बाँकी",
            "हिसाब",
            "म्यासेज",
        }
    )
    if not has_ledger_term and (
        bool(tokens & greeting_words) or any(p in q for p in greeting_phrases)
    ):
        return "greeting"

    if any(k in q for k in ("approval", "approvals", "approve", "स्वीकृत")):
        return "approvals_status"

    if any(k in q for k in ("exception", "exceptions", "dispute", "unmatched", "dnc", "विवाद")):
        return "exceptions_status"

    if any(k in q for k in ("due today", "aaja due", "आज due", "आजको due", "upcoming")):
        return "due_today"

    collect_kws = (
        "uthaunu",
        "uthaune",
        "collect",
        "collection",
        "priority",
        "aaja kaslai",
        "kaslai",
        "suggest",
        "action",
        "plan",
        "follow up",
        "followup",
        "call",
        "पठाउने",
        "उठाउनु",
        "सुझाव",
    )
    if any(k in q for k in collect_kws):
        return "collection_plan"

    owe_kws = (
        "kasko",
        "baki",
        "baaki",
        "owe",
        "owes",
        "owed",
        "debtor",
        "due",
        "overdue",
        "balance",
        "list",
        "sabai",
        "कसको",
        "बाँकी",
        "कति",
        "बक्यौता",
        "तिर्न",
    )
    if any(k in q for k in owe_kws):
        return "who_owes_what"

    if any(
        k in q
        for k in (
            "summary",
            "overview",
            "hisab",
            "status",
            "report",
            "help",
            "सारांश",
            "हिसाब",
            "सहायता",
        )
    ):
        return "portfolio_summary"

    return "out_of_scope"


@dataclass(frozen=True)
class _PartyBalanceSnapshot:
    party_id: int
    busy_party_code: str
    display_name: str
    party_status: str
    open_bills: int
    total_billed: Decimal
    net_outstanding: Decimal
    overdue_amount: Decimal
    oldest_due: date | None
    max_overdue_days: int
    has_disputed: bool
    dnc_active: bool
    opted_out: bool
    has_valid_contact: bool
    preferred_channel: str
    contact_dest: str | None


def _top_party_balances(
    db: Session,
    *,
    company_id: int,
    today_local: date,
    limit: int = 10,
) -> list[_PartyBalanceSnapshot]:
    open_cond = Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED])
    overdue_expr = case(
        (
            (open_cond) & (Invoice.due_date.is_not(None)) & (Invoice.due_date < today_local),
            Invoice.outstanding_amount,
        ),
        else_=Decimal("0.00"),
    )
    stmt = (
        select(
            Party.id,
            Party.busy_party_code,
            Party.display_name,
            Party.status,
            func.count(case((open_cond & (Invoice.outstanding_amount > 0), Invoice.id))).label(
                "open_bills"
            ),
            func.coalesce(func.sum(Invoice.invoice_amount), Decimal("0.00")).label("total_billed"),
            func.coalesce(
                func.sum(case((open_cond, Invoice.outstanding_amount), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ).label("net_outstanding"),
            func.coalesce(func.sum(overdue_expr), Decimal("0.00")).label("overdue_amount"),
            func.min(
                case((open_cond & (Invoice.outstanding_amount > 0), Invoice.due_date), else_=None)
            ).label("oldest_due"),
            func.max(case((open_cond & Invoice.is_disputed.is_(True), 1), else_=0)).label(
                "has_disputed"
            ),
        )
        .join(Invoice, Invoice.party_id == Party.id)
        .where(Party.company_id == company_id, Invoice.company_id == company_id)
        .group_by(Party.id, Party.busy_party_code, Party.display_name, Party.status)
        .having(
            func.coalesce(
                func.sum(case((open_cond, Invoice.outstanding_amount), else_=Decimal("0.00"))),
                Decimal("0.00"),
            )
            > 0
        )
        .order_by(
            func.coalesce(func.sum(overdue_expr), Decimal("0.00")).desc(),
            func.coalesce(
                func.sum(case((open_cond, Invoice.outstanding_amount), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ).desc(),
        )
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    party_ids = [int(r.id) for r in rows]
    dnc_ids = (
        set(
            db.execute(
                select(DoNotContact.party_id).where(
                    DoNotContact.company_id == company_id,
                    DoNotContact.party_id.in_(party_ids),
                    DoNotContact.active.is_(True),
                )
            )
            .scalars()
            .all()
        )
        if party_ids
        else set()
    )
    contacts_by_party: dict[int, PartyContact] = {}
    if party_ids:
        for c in (
            db.execute(
                select(PartyContact)
                .where(
                    PartyContact.company_id == company_id,
                    PartyContact.party_id.in_(party_ids),
                )
                .order_by(PartyContact.is_primary.desc(), PartyContact.id.asc())
            )
            .scalars()
            .all()
        ):
            contacts_by_party.setdefault(c.party_id, c)

    result: list[_PartyBalanceSnapshot] = []
    for r in rows:
        pid = int(r.id)
        contact = contacts_by_party.get(pid)
        has_valid_contact = bool(
            contact is not None
            and not contact.opted_out
            and contact.consent_status == ConsentStatus.GRANTED
            and ((contact.phone_e164 and contact.is_mobile_valid) or contact.email)
        )
        oldest_due: date | None = r.oldest_due
        max_overdue_days = max(0, (today_local - oldest_due).days) if oldest_due is not None else 0
        result.append(
            _PartyBalanceSnapshot(
                party_id=pid,
                busy_party_code=r.busy_party_code,
                display_name=r.display_name,
                party_status=r.status.value,
                open_bills=int(r.open_bills or 0),
                total_billed=Decimal(str(r.total_billed or 0)),
                net_outstanding=Decimal(str(r.net_outstanding or 0)),
                overdue_amount=Decimal(str(r.overdue_amount or 0)),
                oldest_due=oldest_due,
                max_overdue_days=max_overdue_days,
                has_disputed=bool(r.has_disputed),
                dnc_active=pid in dnc_ids,
                opted_out=bool(contact and contact.opted_out),
                has_valid_contact=has_valid_contact,
                preferred_channel=contact.preferred_channel.value if contact else "none",
                contact_dest=(
                    (contact.phone_e164 or contact.email) if contact is not None else None
                ),
            )
        )
    return result


def _handle_who_owes_what(
    db: Session,
    *,
    company: Company,
    lang: LanguageCode,
    today_local: date,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    dash = build_owner_dashboard(db, company_id=company.id)
    kpis = dash.kpis
    rows = _top_party_balances(db, company_id=company.id, today_local=today_local, limit=10)

    if not rows:
        reply = (
            "तपाईँको खातामा हाल कुनै बाँकी रकम (outstanding balance) देखिएको छैन।"
            if lang == LanguageCode.NE
            else "All tracked party balances are currently settled (NPR 0.00 outstanding)."
        )
        return reply, {"total_outstanding_npr": "0.00", "parties_count": 0}, [], [], None

    lines: list[str] = []
    if lang == LanguageCode.NE:
        lines.append(
            f"कुल बाँकी: **{_fmt_npr(kpis.total_outstanding_npr)}** "
            f"({kpis.open_invoices_count} खुला बिल) | "
            f"Overdue: **{_fmt_npr(kpis.overdue_npr)}** | "
            f"आज Due: **{_fmt_npr(kpis.due_today_npr)}**"
        )
        lines.append("शीर्ष बक्यौता रहेका ग्राहकहरू:")
        for idx, row in enumerate(rows[:8], start=1):
            ov_tag = (
                f" ({row.max_overdue_days} दिन ढिला)"
                if row.max_overdue_days > 0
                else " (समय बाँकी/Due)"
            )
            flag = " [विवादित]" if row.has_disputed else (" [DNC/रोक]" if row.dnc_active else "")
            lines.append(
                f"{idx}. **{row.display_name}** ({row.busy_party_code}): "
                f"**{_fmt_npr(row.net_outstanding)}** ({row.open_bills} बिल){ov_tag}{flag}"
            )
    else:
        lines.append(
            f"Total Outstanding: **{_fmt_npr(kpis.total_outstanding_npr)}** "
            f"({kpis.open_invoices_count} open bills) | "
            f"Overdue: **{_fmt_npr(kpis.overdue_npr)}** | "
            f"Due Today: **{_fmt_npr(kpis.due_today_npr)}**"
        )
        lines.append("Top customers with pending balances:")
        for idx, row in enumerate(rows[:8], start=1):
            ov_tag = (
                f" ({row.max_overdue_days}d overdue)"
                if row.max_overdue_days > 0
                else " (not yet overdue)"
            )
            flag = " [DISPUTED]" if row.has_disputed else (" [DNC]" if row.dnc_active else "")
            lines.append(
                f"{idx}. **{row.display_name}** ({row.busy_party_code}): "
                f"**{_fmt_npr(row.net_outstanding)}** ({row.open_bills} bills)"
                f"{ov_tag}{flag}"
            )

    cards = [
        ChatbotCardRow(
            title=f"{r.display_name} ({r.busy_party_code})",
            subtitle=(
                f"{r.open_bills} bills · "
                + (
                    f"Overdue {r.max_overdue_days}d"
                    if r.max_overdue_days > 0
                    else "Upcoming/Current"
                )
            ),
            amount_npr=_fmt_npr(r.net_outstanding),
            badge="Disputed"
            if r.has_disputed
            else ("DNC" if r.dnc_active else r.preferred_channel.upper()),
            badge_tone="danger"
            if (r.has_disputed or r.dnc_active)
            else ("warn" if r.max_overdue_days > 0 else "good"),
            href=f"/parties?party_id={r.party_id}",
            party_id=r.party_id,
        )
        for r in rows[:6]
    ]
    actions = [
        ChatbotActionSuggestion(
            action_id="open_link",
            label="सबै ग्राहक सूची" if lang == LanguageCode.NE else "Open Customer Ledger",
            description="View full customer summary and bill-by-bill reports",
            href="/reports",
        )
    ]
    facts: dict[str, Any] = {
        "total_outstanding_npr": str(kpis.total_outstanding_npr),
        "overdue_npr": str(kpis.overdue_npr),
        "due_today_npr": str(kpis.due_today_npr),
        "open_invoices_count": kpis.open_invoices_count,
        "top_parties": [
            {"code": r.busy_party_code, "net": str(r.net_outstanding)} for r in rows[:8]
        ],
    }
    return "\n".join(lines), facts, cards, actions, None


def _handle_collection_plan(
    db: Session,
    *,
    company: Company,
    user: User,
    lang: LanguageCode,
    today_local: date,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    rows = _top_party_balances(db, company_id=company.id, today_local=today_local, limit=25)
    diag = diagnose_messaging_pipeline(db, company_id=company.id)
    pending_approvals = int(
        db.execute(
            select(func.count(ApprovalTask.id)).where(
                ApprovalTask.company_id == company.id,
                ApprovalTask.decision == ApprovalDecision.PENDING,
            )
        ).scalar_one()
    )
    open_exceptions = int(
        db.execute(
            select(func.count(ExceptionRecord.id)).where(
                ExceptionRecord.company_id == company.id,
                ExceptionRecord.status == ExceptionStatus.OPEN,
            )
        ).scalar_one()
    )

    ready_now = [
        r
        for r in rows
        if r.overdue_amount > Decimal("0")
        and not r.has_disputed
        and not r.dnc_active
        and not r.opted_out
        and r.has_valid_contact
        and r.party_status == PartyStatus.ACTIVE.value
    ]
    blocked_or_hold = [
        r for r in rows if r.has_disputed or r.dnc_active or r.opted_out or not r.has_valid_contact
    ]

    can_run_queue = _user_has_perm(user, Permission.NOTIFICATIONS_TRIGGER) and _user_has_perm(
        user, Permission.SETTINGS_MANAGE
    )

    lines: list[str] = []
    if lang == LanguageCode.NE:
        lines.append("**आजको Payment Collection प्राथमिकता र सुझाव:**")
        if ready_now:
            total_ready = sum((r.overdue_amount for r in ready_now[:10]), Decimal("0.00"))
            lines.append(
                f"१. **तुरुन्त ताकेता गर्न मिल्ने ({len(ready_now)} ग्राहक — "
                f"शीर्ष १० मा {_fmt_npr(total_ready)} overdue):**"
            )
            for i, r in enumerate(ready_now[:5], start=1):
                ch_u = r.preferred_channel.upper()
                lines.append(
                    f"   {i}. {r.display_name} ({r.busy_party_code}): "
                    f"**{_fmt_npr(r.overdue_amount)}** overdue "
                    f"({r.max_overdue_days} दिन) · {ch_u} ({r.contact_dest})"
                )
        else:
            lines.append("१. हाल तुरुन्त म्यासेज पठाउन मिल्ने valid overdue ग्राहक छैनन्।")
        if pending_approvals > 0:
            lines.append(
                f"२. **Approval पर्खिरहेका ({pending_approvals}):** "
                "उच्च रकमका रिमाइन्डर Approval Centre बाट स्वीकृत गर्नुहोस्।"
            )
        if blocked_or_hold:
            lines.append(
                f"३. **रोकिएका / विवादित खाता ({len(blocked_or_hold)}):** "
                f"पहिले फोन/लेजर मिलाउनुहोस् (open exceptions: {open_exceptions})।"
            )
        if diag.queue_paused or diag.effective_send_mode != SendMode.LIVE:
            q_state = "Paused" if diag.queue_paused else "Active"
            lines.append(
                f"४. **नोट:** Queue हाल `{q_state}` र `{diag.effective_send_mode.value}` मोडमा छ।"
            )
    else:
        lines.append("**Today's Grounded Payment Collection Plan & Suggestions:**")
        if ready_now:
            total_ready = sum((r.overdue_amount for r in ready_now[:10]), Decimal("0.00"))
            lines.append(
                f"1. **Ready to Contact ({len(ready_now)} overdue parties · "
                f"top 10 hold {_fmt_npr(total_ready)} overdue):**"
            )
            for i, r in enumerate(ready_now[:5], start=1):
                ch_u = r.preferred_channel.upper()
                lines.append(
                    f"   {i}. {r.display_name} ({r.busy_party_code}): "
                    f"**{_fmt_npr(r.overdue_amount)}** overdue "
                    f"({r.max_overdue_days}d) · {ch_u} ({r.contact_dest})"
                )
        else:
            lines.append("1. No eligible overdue parties require automated contact right now.")
        if pending_approvals > 0:
            lines.append(
                f"2. **Awaiting Sign-Off ({pending_approvals} tasks):** "
                "Review high-value reminders in Approval Centre."
            )
        if blocked_or_hold:
            lines.append(
                f"3. **Manual Review Needed ({len(blocked_or_hold)} held):** "
                f"Check disputed/DNC/invalid contacts alongside {open_exceptions} open exceptions."
            )
        if diag.queue_paused or diag.effective_send_mode != SendMode.LIVE:
            q_state = "paused" if diag.queue_paused else "active"
            lines.append(
                f"4. **Dispatch Status:** Queue `{q_state}` in "
                f"`{diag.effective_send_mode.value}` mode."
            )

    cards = [
        ChatbotCardRow(
            title=f"{r.display_name} ({r.busy_party_code})",
            subtitle=(
                f"{r.max_overdue_days}d overdue · {r.preferred_channel.upper()} · {r.contact_dest}"
            ),
            amount_npr=_fmt_npr(r.overdue_amount),
            badge="Ready",
            badge_tone="warn",
            href=f"/parties?party_id={r.party_id}",
            party_id=r.party_id,
        )
        for r in ready_now[:5]
    ]
    actions: list[ChatbotActionSuggestion] = [
        ChatbotActionSuggestion(
            action_id="resume_and_run_queue",
            label=(
                "Queue खोलेर रिमाइन्डर चलाउनुहोस्"
                if lang == LanguageCode.NE
                else "Resume Queue & Run Reminders"
            ),
            description=(
                "Unpause queue, evaluate active policy, and dispatch via current send mode"
            ),
            requires_permission=Permission.NOTIFICATIONS_TRIGGER.value,
            allowed_for_user=can_run_queue,
        ),
        ChatbotActionSuggestion(
            action_id="open_link",
            label="Approval Centre" if lang == LanguageCode.EN else "Approval हेर्नुहोस्",
            description=f"{pending_approvals} pending approval(s)",
            href="/approvals",
        ),
    ]
    facts: dict[str, Any] = {
        "eligible_overdue_count": len(ready_now),
        "held_count": len(blocked_or_hold),
        "pending_approvals": pending_approvals,
        "open_exceptions": open_exceptions,
        "queue_paused": diag.queue_paused,
        "effective_send_mode": diag.effective_send_mode.value,
    }
    return "\n".join(lines), facts, cards, actions, None


def _handle_party_detail(
    db: Session,
    *,
    company: Company,
    party: Party,
    user: User,
    lang: LanguageCode,
    today_local: date,
) -> tuple[str, dict[str, object], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    invs = list(
        db.execute(
            select(Invoice)
            .where(
                Invoice.company_id == company.id,
                Invoice.party_id == party.id,
                Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
                Invoice.outstanding_amount > 0,
            )
            .order_by(Invoice.due_date.asc())
        )
        .scalars()
        .all()
    )
    contacts = list(
        db.execute(
            select(PartyContact)
            .where(PartyContact.company_id == company.id, PartyContact.party_id == party.id)
            .order_by(PartyContact.is_primary.desc(), PartyContact.id.asc())
        )
        .scalars()
        .all()
    )
    dnc = db.execute(
        select(DoNotContact).where(
            DoNotContact.company_id == company.id,
            DoNotContact.party_id == party.id,
            DoNotContact.active.is_(True),
        )
    ).scalar_one_or_none()
    recent_notifs = list(
        db.execute(
            select(Notification)
            .where(Notification.company_id == company.id, Notification.party_id == party.id)
            .order_by(Notification.created_at.desc())
            .limit(3)
        )
        .scalars()
        .all()
    )

    total_out = sum((inv.outstanding_amount for inv in invs), Decimal("0.00"))
    overdue_out = sum(
        (inv.outstanding_amount for inv in invs if inv.due_date and inv.due_date < today_local),
        Decimal("0.00"),
    )
    disputed_cnt = sum(1 for inv in invs if inv.is_disputed)
    primary_c = contacts[0] if contacts else None

    draft_preview = ""
    if total_out > 0 and invs:
        try:
            due_dt = min((i.due_date for i in invs if i.due_date is not None), default=today_local)
            stage = ReminderStage.OVERDUE_1 if overdue_out > 0 else ReminderStage.DUE_TODAY
            tpl_ch = (
                primary_c.preferred_channel
                if primary_c and primary_c.preferred_channel != ChannelType.NONE
                else ChannelType.WHATSAPP
            )
            tpl = select_approved_template(
                db,
                company_id=company.id,
                channel=tpl_ch,
                language=lang,
                stage=stage,
            )
            _, draft_preview = render_template_text(
                tpl,
                GroundedFacts(
                    company_name=company.name,
                    customer_name=party.display_name,
                    amount_npr=min(total_out, Decimal("999999999999.99")),
                    currency=company.currency,
                    invoice_refs=[i.invoice_number for i in invs[:5]],
                    due_date=due_dt,
                    stage=stage,
                    language=lang,
                    tone="polite_clear",
                ),
            )
        except Exception:
            draft_preview = ""

    contact_desc = (
        f"{primary_c.phone_e164 or primary_c.email or 'No address'} "
        f"(opt-out={primary_c.opted_out}, consent={primary_c.consent_status.value})"
        if primary_c
        else "No contact record"
    )
    lines: list[str] = []
    if lang == LanguageCode.NE:
        lines.append(f"**{party.display_name}** (`{party.busy_party_code}`)")
        lines.append(
            f"• जम्मा बाँकी: **{_fmt_npr(total_out)}** ({len(invs)} खुला बिल) | "
            f"Overdue: **{_fmt_npr(overdue_out)}**"
        )
        lines.append(f"• सम्पर्क: {contact_desc}")
        if dnc is not None or disputed_cnt > 0:
            lines.append(f"• सावधानी: DNC={'छ' if dnc else 'छैन'}, विवादित बिल={disputed_cnt}")
        if draft_preview:
            lines.append(f"\n**प्रस्तावित म्यासेज नमूना ({lang.value.upper()}):**\n> {draft_preview}")
    else:
        lines.append(f"**{party.display_name}** (`{party.busy_party_code}`)")
        lines.append(
            f"• Total Outstanding: **{_fmt_npr(total_out)}** ({len(invs)} open bills) | "
            f"Overdue: **{_fmt_npr(overdue_out)}**"
        )
        lines.append(f"• Contact: {contact_desc}")
        if dnc is not None or disputed_cnt > 0:
            lines.append(f"• Holds: DNC={'Yes' if dnc else 'No'}, Disputed bills={disputed_cnt}")
        if draft_preview:
            lines.append(f"\n**Grounded Draft Preview ({lang.value.upper()}):**\n> {draft_preview}")

    cards = [
        ChatbotCardRow(
            title=inv.invoice_number,
            subtitle=(
                f"Due {inv.due_date.isoformat() if inv.due_date else 'Missing'}"
                + (" · DISPUTED" if inv.is_disputed else "")
            ),
            amount_npr=_fmt_npr(inv.outstanding_amount),
            badge=(
                "Disputed"
                if inv.is_disputed
                else ("Overdue" if inv.due_date and inv.due_date < today_local else "Open")
            ),
            badge_tone="danger"
            if inv.is_disputed
            else ("warn" if inv.due_date and inv.due_date < today_local else "good"),
            href=f"/parties?party_id={party.id}",
            party_id=party.id,
        )
        for inv in invs[:6]
    ]
    can_trigger = _user_has_perm(user, Permission.NOTIFICATIONS_TRIGGER)
    actions = [
        ChatbotActionSuggestion(
            action_id="queue_party_reminder",
            label=(
                f"{party.busy_party_code} लाई रिमाइन्डर पठाउनुहोस्"
                if lang == LanguageCode.NE
                else f"Queue Reminder for {party.busy_party_code}"
            ),
            description="Runs policy check & queues/dispatches reminder for this party",
            party_id=party.id,
            requires_permission=Permission.NOTIFICATIONS_TRIGGER.value,
            allowed_for_user=can_trigger,
        ),
        ChatbotActionSuggestion(
            action_id="open_link",
            label="Party Dossier" if lang == LanguageCode.EN else "ग्राहक विवरण खोल्नुहोस्",
            description="Inspect full ledger, notes, and contacts",
            href=f"/parties?party_id={party.id}",
        ),
    ]
    facts = {
        "party_id": party.id,
        "busy_party_code": party.busy_party_code,
        "total_outstanding_npr": str(total_out),
        "overdue_npr": str(overdue_out),
        "open_bills": len(invs),
        "recent_notifications": len(recent_notifs),
    }
    return "\n".join(lines), facts, cards, actions, party.id


def _handle_messaging_diagnostics(
    db: Session,
    *,
    company: Company,
    user: User,
    lang: LanguageCode,
) -> tuple[str, dict[str, object], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    diag = diagnose_messaging_pipeline(db, company_id=company.id)
    can_run = _user_has_perm(user, Permission.NOTIFICATIONS_TRIGGER) and _user_has_perm(
        user, Permission.SETTINGS_MANAGE
    )

    lines: list[str] = []
    q_lbl = "Paused" if diag.queue_paused else "Active"
    prov_lbl = ", ".join(diag.configured_channels)
    if lang == LanguageCode.NE:
        lines.append(
            f"**म्यासेज किन गइरहेको छैन — वास्तविक जाँच ({diag.local_time_str} {diag.timezone}):**"
        )
        lines.append(
            f"• हालको मोड: `{diag.effective_send_mode.value.upper()}` "
            f"(Env: `{diag.env_send_mode.value}`, Queue: `{q_lbl}`)"
        )
        lines.append(f"• सेटअप भएका च्यानल: {prov_lbl or 'कुनै पनि छैन'}")
        for idx, b in enumerate(diag.blockers, start=1):
            lines.append(f"{idx}. **{b.title_ne}:** {b.detail_ne}")
    else:
        lines.append(f"**Live Messaging Diagnostics ({diag.local_time_str} {diag.timezone}):**")
        lines.append(
            f"• Effective Mode: `{diag.effective_send_mode.value.upper()}` "
            f"(Env: `{diag.env_send_mode.value}`, Queue: `{q_lbl}`)"
        )
        lines.append(f"• Configured Providers: {prov_lbl or 'None'}")
        for idx, b in enumerate(diag.blockers, start=1):
            lines.append(f"{idx}. **{b.title_en}:** {b.detail_en}")

    cards = [
        ChatbotCardRow(
            title=b.title_ne if lang == LanguageCode.NE else b.title_en,
            subtitle=b.detail_ne if lang == LanguageCode.NE else b.detail_en,
            badge=b.severity.upper(),
            badge_tone="danger" if b.severity == "high" else "warn",
            href="/notifications?tab=channels",
        )
        for b in diag.blockers
    ]
    actions = [
        ChatbotActionSuggestion(
            action_id="resume_and_run_queue",
            label=(
                "Queue Resume गरी रिमाइन्डर चलाउनुहोस्"
                if lang == LanguageCode.NE
                else "Resume Queue & Run Reminders"
            ),
            description="Resumes queue, evaluates policy, and dispatches queued messages",
            requires_permission=Permission.NOTIFICATIONS_TRIGGER.value,
            allowed_for_user=can_run,
        ),
        ChatbotActionSuggestion(
            action_id="open_link",
            label="Channel Setup & Test Send"
            if lang == LanguageCode.EN
            else "SMS/WhatsApp/Email सेटअप",
            description="Configure real SMTP/WhatsApp/SMS credentials and send a real test message",
            href="/notifications",
        ),
    ]
    return "\n".join(lines), diag.model_dump(mode="json"), cards, actions, None


def _handle_portfolio_summary(
    db: Session,
    *,
    company: Company,
    user: User,
    lang: LanguageCode,
) -> tuple[str, dict[str, object], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    dash = build_owner_dashboard(db, company_id=company.id)
    diag = diagnose_messaging_pipeline(db, company_id=company.id)
    k = dash.kpis
    top3 = dash.top_debtors[:3]
    can_run = _user_has_perm(user, Permission.NOTIFICATIONS_TRIGGER) and _user_has_perm(
        user, Permission.SETTINGS_MANAGE
    )

    lines: list[str] = []
    q_lbl = "Paused" if diag.queue_paused else "Active"
    if lang == LanguageCode.NE:
        lines.append(f"**{company.name} — आजको वास्तविक हिसाब सारांश ({k.as_of_date}):**")
        lines.append(
            f"• कुल बाँकी: **{_fmt_npr(k.total_outstanding_npr)}** ({k.open_invoices_count} बिल)"
        )
        lines.append(
            f"• Overdue: **{_fmt_npr(k.overdue_npr)}** ({k.overdue_count} बिल) | "
            f"आज Due: **{_fmt_npr(k.due_today_npr)}**"
        )
        lines.append(
            f"• Pending Approvals: **{k.pending_approvals_count}** | "
            f"Exceptions: **{k.open_exceptions_count}** | "
            f"Queue: `{q_lbl}` (`{diag.effective_send_mode.value}`)"
        )
        if top3:
            top_txt = ", ".join(f"{p.display_name} ({_fmt_npr(p.outstanding_npr)})" for p in top3)
            lines.append(f"• शीर्ष बक्यौता: {top_txt}")
    else:
        lines.append(f"**{company.name} — Live Receivables Summary ({k.as_of_date}):**")
        lines.append(
            f"• Total Outstanding: **{_fmt_npr(k.total_outstanding_npr)}** "
            f"({k.open_invoices_count} open bills)"
        )
        lines.append(
            f"• Overdue: **{_fmt_npr(k.overdue_npr)}** ({k.overdue_count} bills) | "
            f"Due Today: **{_fmt_npr(k.due_today_npr)}**"
        )
        lines.append(
            f"• Pending Approvals: **{k.pending_approvals_count}** | "
            f"Exceptions: **{k.open_exceptions_count}** | "
            f"Queue: `{q_lbl}` (`{diag.effective_send_mode.value}`)"
        )
        if top3:
            top_txt = ", ".join(f"{p.display_name} ({_fmt_npr(p.outstanding_npr)})" for p in top3)
            lines.append(f"• Top Debtors: {top_txt}")

    cards = [
        ChatbotCardRow(
            title=f"{p.display_name} ({p.busy_party_code})",
            subtitle=f"{p.open_invoice_count} open bills · Overdue {_fmt_npr(p.overdue_npr)}",
            amount_npr=_fmt_npr(p.outstanding_npr),
            badge="DNC" if p.dnc_active else "Open",
            badge_tone="danger" if p.dnc_active else "warn",
            href=f"/parties?party_id={p.party_id}",
            party_id=p.party_id,
        )
        for p in top3
    ]
    actions = [
        ChatbotActionSuggestion(
            action_id="resume_and_run_queue",
            label="Resume Queue & Run Reminders"
            if lang == LanguageCode.EN
            else "Queue खोलेर रिमाइन्डर पठाउनुहोस्",
            description="Unpause queue, evaluate policy, and dispatch due reminders",
            requires_permission=Permission.NOTIFICATIONS_TRIGGER.value,
            allowed_for_user=can_run,
        )
    ]
    facts = {
        "total_outstanding_npr": str(k.total_outstanding_npr),
        "overdue_npr": str(k.overdue_npr),
        "due_today_npr": str(k.due_today_npr),
        "pending_approvals_count": k.pending_approvals_count,
        "open_exceptions_count": k.open_exceptions_count,
    }
    return "\n".join(lines), facts, cards, actions, None


def _handle_greeting(
    *,
    user: User,
    lang: LanguageCode,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    first_name = (user.full_name or "there").split("(", 1)[0].strip().split()[0]
    if lang == LanguageCode.NE:
        reply = (
            f"नमस्ते **{first_name}**! के सहयोग गरौँ?\n"
            "तपाईँ मलाई सिधै सोध्न सक्नुहुन्छ:\n"
            "• कसको कति बाँकी छ?\n"
            "• आज कसलाई payment उठाउने / म्यासेज पठाउने?\n"
            "• म्यासेज किन आइरहेको छैन?\n"
            "• कुनै ग्राहक वा बिलको विवरण (जस्तै `PTY-0001`)"
        )
    else:
        reply = (
            f"Namaste **{first_name}**! How can I help you today?\n"
            "Ask me anything specific about your ledger:\n"
            "• Who owes how much right now?\n"
            "• Who should we collect payments from today?\n"
            "• Why aren't messages going out?\n"
            "• A specific party or invoice (e.g. `PTY-0001`)"
        )
    return reply, {"greeting": True}, [], [], None


def _handle_out_of_scope(
    *,
    lang: LanguageCode,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    if lang == LanguageCode.NE:
        reply = (
            "माफ गर्नुहोला, म केवल तपाईँको **HisabPilot खाता (बाँकी रकम, due बिल, approval, "
            "exception, र reminder delivery)** बारे मात्र वास्तविक डाटाबाट जवाफ दिन्छु।\n"
            "तलका प्रश्नहरू मध्ये एक सोधेर हेर्नुहोस्।"
        )
    else:
        reply = (
            "I only answer questions grounded in your **HisabPilot ledger (customer balances, "
            "overdue/due-today bills, approvals, exceptions, and reminder delivery)**.\n"
            "Try asking about a party, dues, or message status."
        )
    return reply, {"out_of_scope": True}, [], [], None


def _handle_due_today(
    db: Session,
    *,
    company: Company,
    lang: LanguageCode,
    today_local: date,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    dash = build_owner_dashboard(db, company_id=company.id)
    k = dash.kpis
    invs = list(
        db.execute(
            select(Invoice, Party.display_name, Party.busy_party_code)
            .join(Party, Party.id == Invoice.party_id)
            .where(
                Invoice.company_id == company.id,
                Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
                Invoice.outstanding_amount > 0,
                Invoice.due_date == today_local,
            )
            .order_by(Invoice.outstanding_amount.desc())
            .limit(8)
        ).all()
    )
    if lang == LanguageCode.NE:
        reply = (
            f"आज (`{today_local}`) Due भएका बिल: **{k.due_today_count}** | "
            f"रकम: **{_fmt_npr(k.due_today_npr)}**\n"
            f"आगामी {k.upcoming_days} दिनभित्र Due: **{k.upcoming_due_count}** बिल "
            f"(**{_fmt_npr(k.upcoming_due_npr)}**)"
        )
    else:
        reply = (
            f"Due Today (`{today_local}`): **{k.due_today_count}** bill(s) totaling "
            f"**{_fmt_npr(k.due_today_npr)}**.\n"
            f"Upcoming ({k.upcoming_days}d): **{k.upcoming_due_count}** bill(s) totaling "
            f"**{_fmt_npr(k.upcoming_due_npr)}**."
        )
    cards = [
        ChatbotCardRow(
            title=f"{p_name} ({p_code})",
            subtitle=f"{inv.invoice_number} · Due {today_local.isoformat()}",
            amount_npr=_fmt_npr(inv.outstanding_amount),
            badge="Due Today",
            badge_tone="warn",
            href=f"/parties?party_id={inv.party_id}",
            party_id=inv.party_id,
        )
        for inv, p_name, p_code in invs
    ]
    facts: dict[str, Any] = {
        "due_today_npr": str(k.due_today_npr),
        "due_today_count": k.due_today_count,
        "upcoming_due_npr": str(k.upcoming_due_npr),
    }
    return reply, facts, cards, [], None


def _handle_approvals_status(
    db: Session,
    *,
    company: Company,
    lang: LanguageCode,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    rows = list(
        db.execute(
            select(ApprovalTask, Notification, Party.display_name, Party.busy_party_code)
            .join(Notification, Notification.id == ApprovalTask.notification_id)
            .join(Party, Party.id == Notification.party_id)
            .where(
                ApprovalTask.company_id == company.id,
                ApprovalTask.decision == ApprovalDecision.PENDING,
            )
            .order_by(Notification.amount_npr_snapshot.desc())
            .limit(6)
        ).all()
    )
    total_pending = int(
        db.execute(
            select(func.count(ApprovalTask.id)).where(
                ApprovalTask.company_id == company.id,
                ApprovalTask.decision == ApprovalDecision.PENDING,
            )
        ).scalar_one()
    )
    if lang == LanguageCode.NE:
        reply = (
            f"हाल स्वीकृति (Approval) पर्खिरहेका कार्य: **{total_pending}**।"
            if total_pending > 0
            else "हाल कुनै Approval कार्य बाँकी छैन।"
        )
    else:
        reply = (
            f"There are currently **{total_pending}** pending high-value approval task(s)."
            if total_pending > 0
            else "There are no pending approval tasks right now."
        )
    cards = [
        ChatbotCardRow(
            title=f"{p_name} ({p_code})",
            subtitle=f"Stage: {notif.stage.value} · Channel: {notif.channel.value.upper()}",
            amount_npr=_fmt_npr(notif.amount_npr_snapshot),
            badge="Pending",
            badge_tone="warn",
            href="/approvals",
            party_id=notif.party_id,
        )
        for _task, notif, p_name, p_code in rows
    ]
    actions = [
        ChatbotActionSuggestion(
            action_id="open_link",
            label="Approval Centre" if lang == LanguageCode.EN else "Approval Centre खोल्नुहोस्",
            description="Review and approve/reject pending reminders",
            href="/approvals",
        )
    ]
    return reply, {"pending_approvals": total_pending}, cards, actions, None


def _handle_exceptions_status(
    db: Session,
    *,
    company: Company,
    lang: LanguageCode,
) -> tuple[str, dict[str, Any], list[ChatbotCardRow], list[ChatbotActionSuggestion], int | None]:
    counts = db.execute(
        select(ExceptionRecord.exception_type, func.count(ExceptionRecord.id))
        .where(
            ExceptionRecord.company_id == company.id,
            ExceptionRecord.status == ExceptionStatus.OPEN,
        )
        .group_by(ExceptionRecord.exception_type)
    ).all()
    total = sum(int(c) for _, c in counts)
    if lang == LanguageCode.NE:
        reply = f"हाल खुला Exceptions: **{total}**।" if total > 0 else "हाल कुनै खुला Exception छैन।"
    else:
        reply = (
            f"There are **{total}** open exception(s) requiring review."
            if total > 0
            else "There are no open exceptions right now."
        )
    cards = [
        ChatbotCardRow(
            title=exc_type.value.replace("_", " ").title(),
            subtitle="Open exception requiring staff verification",
            badge=f"{cnt} open",
            badge_tone="danger" if cnt > 0 else "good",
            href="/exceptions",
        )
        for exc_type, cnt in counts
    ]
    actions = [
        ChatbotActionSuggestion(
            action_id="open_link",
            label="Exception Centre" if lang == LanguageCode.EN else "Exceptions हेर्नुहोस्",
            description="Resolve unmatched receipts, duplicates, or missing contacts",
            href="/exceptions",
        )
    ]
    return (
        reply,
        {"open_exceptions": total, "by_type": {t.value: int(c) for t, c in counts}},
        cards,
        actions,
        None,
    )


def answer_chatbot_query(
    db: Session,
    *,
    user: User,
    payload: ChatbotQueryRequest,
) -> ChatbotQueryResponse:
    """Answer user queries strictly from verified company database rows."""
    company = db.execute(select(Company).where(Company.id == user.company_id)).scalar_one()
    lang = _detect_language(payload.message, payload.language)
    tz = ZoneInfo(company.timezone or "Asia/Kathmandu")
    today_local = datetime.now(UTC).astimezone(tz).date()

    matched_party = _find_matching_party(
        db,
        company_id=company.id,
        query_text=payload.message,
        context_party_id=payload.context_party_id,
    )
    intent = _classify_intent(payload.message, matched_party)

    if intent == "greeting":
        reply, facts, cards, actions, active_pid = _handle_greeting(user=user, lang=lang)
    elif intent == "out_of_scope":
        reply, facts, cards, actions, active_pid = _handle_out_of_scope(lang=lang)
    elif intent == "messaging_diagnostics":
        reply, facts, cards, actions, active_pid = _handle_messaging_diagnostics(
            db, company=company, user=user, lang=lang
        )
    elif intent == "party_detail" and matched_party is not None:
        reply, facts, cards, actions, active_pid = _handle_party_detail(
            db,
            company=company,
            party=matched_party,
            user=user,
            lang=lang,
            today_local=today_local,
        )
    elif intent == "due_today":
        reply, facts, cards, actions, active_pid = _handle_due_today(
            db, company=company, lang=lang, today_local=today_local
        )
    elif intent == "approvals_status":
        reply, facts, cards, actions, active_pid = _handle_approvals_status(
            db, company=company, lang=lang
        )
    elif intent == "exceptions_status":
        reply, facts, cards, actions, active_pid = _handle_exceptions_status(
            db, company=company, lang=lang
        )
    elif intent == "collection_plan":
        reply, facts, cards, actions, active_pid = _handle_collection_plan(
            db, company=company, user=user, lang=lang, today_local=today_local
        )
    elif intent == "who_owes_what":
        reply, facts, cards, actions, active_pid = _handle_who_owes_what(
            db, company=company, lang=lang, today_local=today_local
        )
    else:
        reply, facts, cards, actions, active_pid = _handle_portfolio_summary(
            db, company=company, user=user, lang=lang
        )

    return ChatbotQueryResponse(
        intent=intent,
        language=lang,
        reply=reply,
        facts_used=facts,
        cards=cards,
        recommended_actions=actions,
        quick_prompts=_default_quick_prompts(lang),
        active_party_id=active_pid,
        grounded=True,
        generated_at=datetime.now(UTC),
    )


def execute_chatbot_action(
    db: Session,
    *,
    user: User,
    payload: ChatbotActionRequest,
) -> ChatbotActionResponse:
    """Execute a confirmed Copilot action strictly respecting RBAC, policy, and audit."""
    now = datetime.now(UTC)
    lang = payload.language

    if payload.action_id == "resume_and_run_queue":
        if not (
            _user_has_perm(user, Permission.SETTINGS_MANAGE)
            and _user_has_perm(user, Permission.NOTIFICATIONS_TRIGGER)
        ):
            raise PermissionError("Insufficient permission to resume and dispatch notifications")

        setting = db.execute(
            select(SystemSetting).where(SystemSetting.company_id == user.company_id)
        ).scalar_one_or_none()
        if setting and setting.queue_paused:
            set_queue_paused(
                db,
                company_id=user.company_id,
                paused=False,
                actor_user_id=user.id,
                actor_role=user.role.value,
            )
        enq = enqueue_notifications_from_policy(
            db,
            company_id=user.company_id,
            as_of_utc=now,
            actor_user_id=user.id,
            actor_role=user.role.value,
        )
        proc = process_company_queue(
            db,
            company_id=user.company_id,
            worker_id=f"copilot-user-{user.id}",
            batch_size=50,
            now_utc=now,
        )
        AuditService.record_event(
            db,
            company_id=user.company_id,
            actor_user_id=user.id,
            actor_role=user.role.value,
            action="copilot.resume_and_run_queue",
            entity_type="notification_queue",
            entity_id=user.company_id,
            after={
                "evaluated": enq.evaluated_count,
                "queued": enq.enqueued_queued_count,
                "approval": enq.enqueued_approval_count,
                "sent": proc.sent_count,
            },
        )
        db.commit()
        summary = (
            f"Queue सक्रिय गरियो: {enq.evaluated_count} खाता जाँच, "
            f"{enq.enqueued_queued_count} queued, "
            f"{enq.enqueued_approval_count} approval मा, "
            f"{proc.sent_count} पठाइयो/रेकर्ड गरियो।"
            if lang == LanguageCode.NE
            else f"Queue resumed: evaluated {enq.evaluated_count} account(s), "
            f"queued {enq.enqueued_queued_count}, "
            f"routed {enq.enqueued_approval_count} to approvals, "
            f"and dispatched {proc.sent_count}."
        )
        return ChatbotActionResponse(
            action_id=payload.action_id,
            ok=True,
            summary=summary,
            details={
                "enqueue": enq.model_dump(mode="json"),
                "process": proc.model_dump(mode="json"),
            },
            executed_at=now,
        )

    if payload.action_id == "queue_party_reminder":
        if not _user_has_perm(user, Permission.NOTIFICATIONS_TRIGGER):
            raise PermissionError("Insufficient permission to queue notifications")
        if payload.party_id is None:
            raise ValueError("party_id is required for queue_party_reminder")

        party = db.execute(
            select(Party).where(Party.id == payload.party_id, Party.company_id == user.company_id)
        ).scalar_one_or_none()
        if party is None:
            raise ValueError("Party not found in your company")

        enq = enqueue_notifications_from_policy(
            db,
            company_id=user.company_id,
            as_of_utc=now,
            actor_user_id=user.id,
            actor_role=user.role.value,
            party_id_filter=party.id,
        )
        proc = process_company_queue(
            db,
            company_id=user.company_id,
            worker_id=f"copilot-party-{user.id}",
            batch_size=10,
            now_utc=now,
        )
        summary = (
            f"{party.display_name} का लागि जाँच: queued={enq.enqueued_queued_count}, "
            f"approval={enq.enqueued_approval_count}, पठाइएको={proc.sent_count}।"
            if lang == LanguageCode.NE
            else f"{party.display_name}: queued={enq.enqueued_queued_count}, "
            f"awaiting_approval={enq.enqueued_approval_count}, dispatched={proc.sent_count}."
        )
        return ChatbotActionResponse(
            action_id=payload.action_id,
            ok=True,
            summary=summary,
            details={
                "enqueue": enq.model_dump(mode="json"),
                "process": proc.model_dump(mode="json"),
            },
            executed_at=now,
        )

    raise ValueError(f"Unsupported action_id: {payload.action_id}")
