"""Idempotent seed script creating a demo company, 5 RBAC users, and safe defaults."""

from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models.core import Company, Holiday, SystemSetting, User
from shared.db.models.enums import (
    ChannelType,
    DataMode,
    DatasetType,
    LanguageCode,
    ReminderStage,
    SendMode,
    UserRole,
)
from shared.db.models.notifications import MessageTemplate, Policy
from shared.db.models.receivables import ColumnMapping
from shared.db.session import get_session_factory
from shared.security.audit import AuditService
from shared.security.encryption import encrypt_secret
from shared.security.passwords import hash_password

DEMO_USERS: list[tuple[str, str, UserRole, str]] = [
    (
        "owner@himalayan.example.com",
        "Aarav Shrestha (Owner)",
        UserRole.OWNER_ADMIN,
        "Owner@Hisab2026!",
    ),
    (
        "manager@himalayan.example.com",
        "Sita Adhikari (Accounts Manager)",
        UserRole.ACCOUNTS_MANAGER,
        "Manager@Hisab2026!",
    ),
    (
        "staff@himalayan.example.com",
        "Ramesh Thapa (Accounts Staff)",
        UserRole.ACCOUNTS_STAFF,
        "Staff@Hisab2026!",
    ),
    (
        "approver@himalayan.example.com",
        "Bikash Karki (Supervisor)",
        UserRole.SUPERVISOR_APPROVER,
        "Approver@Hisab2026!",
    ),
    (
        "viewer@himalayan.example.com",
        "Nisha Gurung (Viewer)",
        UserRole.READONLY_VIEWER,
        "Viewer@Hisab2026!",
    ),
]

# All default mappings are explicitly marked ASSUMED until verified against real BUSY exports.
ASSUMED_MAPPINGS: dict[DatasetType, dict[str, str]] = {
    DatasetType.PARTY: {
        "busy_party_code": "Party Code",
        "display_name": "Party Name",
        "credit_limit": "Credit Limit",
        "status": "Status",
    },
    DatasetType.INVOICE: {
        "busy_party_code": "Party Code",
        "party_name": "Party Name",
        "busy_voucher_key": "Voucher Key",
        "invoice_number": "Vch No.",
        "invoice_date": "Date",
        "due_date": "Due Date",
        "invoice_amount": "Bill Amount",
        "outstanding_amount": "Pending Amount",
        "reference_number": "Ref No.",
    },
    DatasetType.RECEIPT: {
        "busy_party_code": "Party Code",
        "party_name": "Party Name",
        "busy_receipt_key": "Receipt Key",
        "payment_date": "Date",
        "amount": "Amount",
        "reference": "Ref / Invoice No.",
    },
    DatasetType.ADJUSTMENT: {
        "busy_party_code": "Party Code",
        "source_reference": "Note No.",
        "adjustment_type": "Type",
        "adjustment_date": "Date",
        "amount": "Amount",
        "linked_invoice_number": "Against Invoice",
    },
    DatasetType.CONTACT: {
        "busy_party_code": "Party Code",
        "contact_name": "Contact Person",
        "phone": "Mobile",
        "email": "Email",
        "preferred_channel": "Preferred Channel",
        "preferred_language": "Language",
        "consent_status": "Consent",
        "opted_out": "Opt Out",
    },
}


def seed_demo_data(db: Session) -> Company:
    company = db.execute(
        select(Company).where(Company.slug == "himalayan-wholesale")
    ).scalar_one_or_none()

    if company is None:
        company = Company(
            name="Himalayan Wholesale Traders Pvt. Ltd.",
            slug="himalayan-wholesale",
            timezone="Asia/Kathmandu",
            currency="NPR",
            weekly_off_day="SAT",
            status="active",
        )
        db.add(company)
        db.flush()

    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == company.id)
    ).scalar_one_or_none()
    if setting is None:
        setting = SystemSetting(
            company_id=company.id,
            data_mode=DataMode.DEMO,
            send_mode=SendMode.DRY_RUN,
            go_live_approved=False,
            go_live_checklist_json={
                "busy_mapping_signed_off": False,
                "totals_reconciled": False,
                "policy_and_templates_approved": False,
                "contacts_and_optout_verified": False,
                "approval_roles_assigned": False,
                "backup_restore_tested": False,
                "sandbox_tests_passed": False,
                "staff_trained": False,
            },
            pilot_allowlist_json=[],
            retention_policy_json={"exports_days": 365, "message_logs_days": 730},
            sync_agent_key_id="agent-himalayan-01",
            sync_agent_hmac_secret_enc=encrypt_secret(secrets.token_hex(32)),
        )
        db.add(setting)

    for email, full_name, role, password in DEMO_USERS:
        existing_user = db.execute(
            select(User).where(User.company_id == company.id, User.email == email)
        ).scalar_one_or_none()
        if existing_user is None:
            db.add(
                User(
                    company_id=company.id,
                    email=email,
                    full_name=full_name,
                    role=role,
                    password_hash=hash_password(password),
                    is_active=True,
                )
            )

    for dataset_type, mapping_dict in ASSUMED_MAPPINGS.items():
        existing_map = db.execute(
            select(ColumnMapping).where(
                ColumnMapping.company_id == company.id,
                ColumnMapping.dataset_type == dataset_type,
                ColumnMapping.version == 1,
            )
        ).scalar_one_or_none()
        if existing_map is None:
            db.add(
                ColumnMapping(
                    company_id=company.id,
                    dataset_type=dataset_type,
                    version=1,
                    is_active=True,
                    is_assumed_default=True,
                    notes="ASSUMED - verify with real export",
                    mapping_json=mapping_dict,
                )
            )

    existing_policy = db.execute(
        select(Policy).where(Policy.company_id == company.id, Policy.version == 1)
    ).scalar_one_or_none()
    if existing_policy is None:
        db.add(
            Policy(
                company_id=company.id,
                version=1,
                is_active=True,
                rule_config_json={
                    "pause_on_stale_data": True,
                    "stale_after_hours": 26,
                    "quiet_hours_start": "20:00",
                    "quiet_hours_end": "08:00",
                    "weekly_off_days": ["SAT"],
                    "min_outstanding_npr": "500.00",
                    "auto_send_max_amount_npr": "100000.00",
                    "cooldown_days": 3,
                    "max_reminders_per_30_days": 4,
                    "channel_priority": ["whatsapp", "sms", "email"],
                    "consolidate_per_party": True,
                    "ageing_buckets": ["1-7", "8-15", "16-30", "31-60", "60+"],
                },
            )
        )

    templates = [
        (
            ChannelType.WHATSAPP,
            LanguageCode.EN,
            ReminderStage.DUE_TODAY,
            "Payment due reminder",
            (
                "Dear {customer_name}, our records show an outstanding amount of NPR {amount} "
                "for invoice(s) {invoice_reference}, with due date {due_date}. "
                "Kindly review and arrange payment according to our agreed terms. "
                "If payment has already been made, please share the payment reference with "
                "{company_name} Accounts Team."
            ),
        ),
        (
            ChannelType.WHATSAPP,
            LanguageCode.NE,
            ReminderStage.DUE_TODAY,
            "भुक्तानी मिति स्मरणपत्र",
            (
                "आदरणीय {customer_name}, हाम्रो अभिलेख अनुसार बिल नं. {invoice_reference} "
                "(भुक्तानी मिति {due_date}) को जम्मा बाँकी रकम रु. {amount} रहेको छ। "
                "कृपया समयमै भुक्तानी व्यवस्था गरिदिनुहुन अनुरोध गर्दछौं। "
                "भुक्तानी गरिसक्नुभएको भए कृपया विवरण पठाइदिनुहोस् — {company_name} लेखा शाखा।"
            ),
        ),
    ]
    for channel, lang, stage, subject, body in templates:
        exists_tpl = db.execute(
            select(MessageTemplate).where(
                MessageTemplate.company_id == company.id,
                MessageTemplate.channel == channel,
                MessageTemplate.language == lang,
                MessageTemplate.stage == stage,
                MessageTemplate.version == 1,
            )
        ).scalar_one_or_none()
        if exists_tpl is None:
            db.add(
                MessageTemplate(
                    company_id=company.id,
                    channel=channel,
                    language=lang,
                    stage=stage,
                    version=1,
                    subject=subject,
                    approved_content=body,
                    is_approved=True,
                )
            )

    existing_holiday = db.execute(
        select(Holiday).where(Holiday.company_id == company.id)
    ).first()
    if existing_holiday is None:
        from datetime import date

        db.add(
            Holiday(
                company_id=company.id,
                holiday_date=date(2026, 4, 14),
                name="Nepali New Year (Baisakh 1)",
                is_recurring=True,
            )
        )

    AuditService.record_event(
        db,
        company_id=company.id,
        actor_user_id=None,
        actor_role="system",
        action="seed.demo_initialized",
        entity_type="company",
        entity_id=company.id,
        after={"company": company.slug, "users_seeded": len(DEMO_USERS)},
        request_id="seed-demo",
    )
    db.commit()
    return company


def main() -> None:
    factory = get_session_factory()
    with factory() as db:
        company = seed_demo_data(db)
        print(f"Seeded demo company '{company.name}' (id={company.id}) with 5 RBAC users.")


if __name__ == "__main__":
    main()
