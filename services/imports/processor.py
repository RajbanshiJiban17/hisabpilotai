"""Transactional, idempotent BUSY Excel/CSV import and upsert processor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.imports.freshness import refresh_company_freshness
from services.imports.mappings import REQUIRED_FIELDS, get_active_mapping
from services.imports.parsers import (
    RowParseError,
    are_party_names_similar,
    normalize_party_name,
    parse_busy_date,
    parse_decimal_amount,
    read_tabular_rows,
    validate_invoice_number,
)
from services.imports.security import ImportSecurityError, validate_and_store_upload
from services.receivables.parties import compute_name_similarity
from services.receivables.reconciliation import reconcile_company_payments
from shared.db.models.core import SystemSetting
from shared.db.models.enums import (
    AdjustmentStatus,
    AdjustmentType,
    ChannelType,
    ConsentStatus,
    DatasetType,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    ImportStatus,
    InvoiceStatus,
    LanguageCode,
    MergeReviewStatus,
    PartyStatus,
    PaymentStatus,
)
from shared.db.models.notifications import ExceptionRecord
from shared.db.models.receivables import (
    Adjustment,
    DoNotContact,
    ImportJob,
    ImportRowIssue,
    Invoice,
    Party,
    PartyContact,
    PartyMergeReview,
    Payment,
)
from shared.schemas.common import normalize_nepal_phone
from shared.security.audit import AuditService
from shared.security.logging import redact_dict

DEFAULT_UPLOAD_DIR = Path("./exports/incoming")


@dataclass(frozen=True)
class UploadRegistration:
    job: ImportJob
    duplicate_detected: bool


def _cell(row: dict[str, str], mapping: dict[str, str], field: str) -> str:
    col = mapping.get(field, "")
    return row.get(col, "").strip() if col else ""


def _record_issue(
    db: Session,
    *,
    company_id: int,
    import_job_id: int,
    row_number: int,
    issue_code: str,
    details: str,
    raw_row: dict[str, str] | None,
) -> None:
    safe_row: dict[str, Any] | None = redact_dict(raw_row) if raw_row is not None else None
    db.add(
        ImportRowIssue(
            company_id=company_id,
            import_job_id=import_job_id,
            row_number=row_number,
            issue_code=issue_code,
            details=details,
            raw_row_json=safe_row,
        )
    )


def _ensure_open_exception(
    db: Session,
    *,
    company_id: int,
    exception_type: ExceptionType,
    linked_entity_type: str,
    linked_entity_id: str,
    severity: ExceptionSeverity,
    details: str,
) -> None:
    existing = db.execute(
        select(ExceptionRecord).where(
            ExceptionRecord.company_id == company_id,
            ExceptionRecord.exception_type == exception_type,
            ExceptionRecord.linked_entity_type == linked_entity_type,
            ExceptionRecord.linked_entity_id == linked_entity_id,
            ExceptionRecord.status == ExceptionStatus.OPEN,
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            ExceptionRecord(
                company_id=company_id,
                exception_type=exception_type,
                linked_entity_type=linked_entity_type,
                linked_entity_id=linked_entity_id,
                severity=severity,
                status=ExceptionStatus.OPEN,
                details=details,
            )
        )


def register_import_upload(
    db: Session,
    *,
    company_id: int,
    filename: str,
    content: bytes,
    dataset_type: DatasetType,
    actor_user_id: int | None,
    actor_role: str,
    upload_dir: Path = DEFAULT_UPLOAD_DIR,
) -> UploadRegistration:
    """Validate uploaded file security, check SHA-256 duplicate, and register ImportJob."""
    safe_name, checksum, stored_path = validate_and_store_upload(
        company_id=company_id,
        filename=filename,
        content=content,
        storage_dir=upload_dir,
    )
    active_mapping = get_active_mapping(db, company_id=company_id, dataset_type=dataset_type)

    existing = db.execute(
        select(ImportJob).where(
            ImportJob.company_id == company_id,
            ImportJob.file_checksum == checksum,
            ImportJob.dataset_type == dataset_type,
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.status in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_ISSUES}:
            AuditService.record_event(
                db,
                company_id=company_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action="import.duplicate_file_skipped",
                entity_type="import_job",
                entity_id=existing.id,
                after={"checksum": checksum, "source_file": safe_name},
            )
            db.commit()
            return UploadRegistration(job=existing, duplicate_detected=True)

        # Retryable previous FAILED or PENDING upload with identical checksum
        existing.source_file = safe_name
        existing.stored_file_path = str(stored_path)
        existing.mapping_version = active_mapping.version
        existing.status = ImportStatus.PENDING
        existing.error_summary = None
        db.commit()
        db.refresh(existing)
        return UploadRegistration(job=existing, duplicate_detected=False)

    job = ImportJob(
        company_id=company_id,
        source_file=safe_name,
        file_checksum=checksum,
        dataset_type=dataset_type,
        mapping_version=active_mapping.version,
        status=ImportStatus.PENDING,
        stored_file_path=str(stored_path),
        created_by=actor_user_id,
    )
    db.add(job)
    db.flush()

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="import.uploaded",
        entity_type="import_job",
        entity_id=job.id,
        after={
            "source_file": safe_name,
            "dataset_type": dataset_type.value,
            "checksum": checksum,
        },
    )
    db.commit()
    db.refresh(job)
    return UploadRegistration(job=job, duplicate_detected=False)


def process_import_job(
    db: Session,
    *,
    company_id: int,
    job_id: int,
    actor_user_id: int | None,
    actor_role: str,
) -> ImportJob:
    """Validate, parse, quarantine bad rows, and upsert BUSY records transactionally."""
    job = db.execute(
        select(ImportJob).where(ImportJob.id == job_id, ImportJob.company_id == company_id)
    ).scalar_one_or_none()
    if job is None:
        raise ValueError("ImportJob not found")

    if job.status in {ImportStatus.COMPLETED, ImportStatus.COMPLETED_WITH_ISSUES}:
        return job

    if not job.stored_file_path or not Path(job.stored_file_path).exists():
        raise ImportSecurityError("MISSING_FILE", "Stored upload file cannot be found")

    mapping_obj = get_active_mapping(db, company_id=company_id, dataset_type=job.dataset_type)
    mapping = mapping_obj.mapping_json
    job.mapping_version = mapping_obj.version
    job.started_at = datetime.now(UTC)
    job.status = ImportStatus.PROCESSING
    job.total_rows = 0
    job.accepted_rows = 0
    job.rejected_rows = 0
    job.quarantined_rows = 0

    try:
        expected_cols = {v for v in mapping.values() if v.strip()}
        headers, rows = read_tabular_rows(
            Path(job.stored_file_path), expected_columns=expected_cols
        )
        header_set = set(headers)
        missing_cols = [
            mapping.get(req, req)
            for req in REQUIRED_FIELDS[job.dataset_type]
            if not mapping.get(req) or mapping[req] not in header_set
        ]
        if missing_cols:
            raise RowParseError(
                "MISSING_REQUIRED_COLUMNS",
                f"Missing required mapped columns: {', '.join(missing_cols)}",
            )

        with db.begin_nested():
            seen_keys: set[str] = set()
            for row_no, raw_row in rows:
                job.total_rows += 1
                try:
                    _process_single_row(
                        db,
                        company_id=company_id,
                        job=job,
                        row_no=row_no,
                        raw_row=raw_row,
                        mapping=mapping,
                        seen_keys=seen_keys,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                    )
                    job.accepted_rows += 1
                except RowParseError as row_err:
                    job.quarantined_rows += 1
                    job.rejected_rows += 1
                    _record_issue(
                        db,
                        company_id=company_id,
                        import_job_id=job.id,
                        row_number=row_no,
                        issue_code=row_err.issue_code,
                        details=str(row_err),
                        raw_row=raw_row,
                    )

        job.finished_at = datetime.now(UTC)
        job.status = (
            ImportStatus.COMPLETED_WITH_ISSUES
            if job.quarantined_rows > 0
            else ImportStatus.COMPLETED
        )

        if job.dataset_type in {
            DatasetType.INVOICE,
            DatasetType.RECEIPT,
            DatasetType.ADJUSTMENT,
        }:
            reconcile_company_payments(
                db,
                company_id=company_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
            )

        setting = db.execute(
            select(SystemSetting).where(SystemSetting.company_id == company_id)
        ).scalar_one_or_none()
        if setting is not None:
            setting.last_successful_import_at = job.finished_at
            refresh_company_freshness(db, company_id=company_id, now_utc=job.finished_at)

        AuditService.record_event(
            db,
            company_id=company_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="import.processed",
            entity_type="import_job",
            entity_id=job.id,
            after={
                "status": job.status.value,
                "total_rows": job.total_rows,
                "accepted_rows": job.accepted_rows,
                "quarantined_rows": job.quarantined_rows,
            },
        )
        db.commit()
        db.refresh(job)
        return job

    except (RowParseError, ImportSecurityError) as fatal_err:
        err_code = fatal_err.issue_code if isinstance(fatal_err, RowParseError) else fatal_err.code
        error_summary = f"{err_code}: {fatal_err}"
        job.status = ImportStatus.FAILED
        job.error_summary = error_summary
        job.finished_at = datetime.now(UTC)
        _ensure_open_exception(
            db,
            company_id=company_id,
            exception_type=ExceptionType.IMPORT_ERROR,
            linked_entity_type="import_job",
            linked_entity_id=str(job.id),
            severity=ExceptionSeverity.HIGH,
            details=error_summary,
        )
        AuditService.record_event(
            db,
            company_id=company_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            action="import.failed",
            entity_type="import_job",
            entity_id=job.id,
            after={"error": job.error_summary},
        )
        db.commit()
        db.refresh(job)
        return job


def _process_single_row(
    db: Session,
    *,
    company_id: int,
    job: ImportJob,
    row_no: int,
    raw_row: dict[str, str],
    mapping: dict[str, str],
    seen_keys: set[str],
    actor_user_id: int | None,
    actor_role: str,
) -> None:
    if job.dataset_type == DatasetType.PARTY:
        _upsert_party_row(
            db,
            company_id=company_id,
            raw_row=raw_row,
            mapping=mapping,
            seen_keys=seen_keys,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif job.dataset_type == DatasetType.CONTACT:
        _upsert_contact_row(
            db,
            company_id=company_id,
            job=job,
            row_no=row_no,
            raw_row=raw_row,
            mapping=mapping,
            seen_keys=seen_keys,
            actor_user_id=actor_user_id,
        )
    elif job.dataset_type == DatasetType.INVOICE:
        _upsert_invoice_row(
            db,
            company_id=company_id,
            job=job,
            row_no=row_no,
            raw_row=raw_row,
            mapping=mapping,
            seen_keys=seen_keys,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
        )
    elif job.dataset_type == DatasetType.RECEIPT:
        _upsert_receipt_row(
            db,
            company_id=company_id,
            job=job,
            raw_row=raw_row,
            mapping=mapping,
            seen_keys=seen_keys,
        )
    elif job.dataset_type == DatasetType.ADJUSTMENT:
        _upsert_adjustment_row(
            db,
            company_id=company_id,
            raw_row=raw_row,
            mapping=mapping,
            seen_keys=seen_keys,
        )


def _upsert_party_row(
    db: Session,
    *,
    company_id: int,
    raw_row: dict[str, str],
    mapping: dict[str, str],
    seen_keys: set[str],
    actor_user_id: int | None,
    actor_role: str,
) -> None:
    code = _cell(raw_row, mapping, "busy_party_code")
    name = _cell(raw_row, mapping, "display_name")
    if not code:
        raise RowParseError("MISSING_PARTY_CODE", "Party code is required")
    if not name:
        raise RowParseError("MISSING_PARTY_NAME", "Party name is required")
    if code in seen_keys:
        raise RowParseError("DUPLICATE_ROW", f"Duplicate party code '{code}' in file")
    seen_keys.add(code)

    limit_raw = _cell(raw_row, mapping, "credit_limit")
    credit_limit = parse_decimal_amount(limit_raw) if limit_raw else Decimal("0.00")

    status_raw = _cell(raw_row, mapping, "status").lower()
    if status_raw == "inactive":
        status_val = PartyStatus.INACTIVE
    elif status_raw == "blocked":
        status_val = PartyStatus.BLOCKED
    else:
        status_val = PartyStatus.ACTIVE

    norm_name = normalize_party_name(name)
    party = db.execute(
        select(Party).where(Party.company_id == company_id, Party.busy_party_code == code)
    ).scalar_one_or_none()

    if party is None:
        # Check for similar names against existing parties without auto-merging
        existing_parties = (
            db.execute(select(Party).where(Party.company_id == company_id)).scalars().all()
        )
        party = Party(
            company_id=company_id,
            busy_party_code=code,
            display_name=name,
            normalized_name=norm_name,
            credit_limit=credit_limit,
            status=status_val,
        )
        db.add(party)
        db.flush()

        for other in existing_parties:
            if are_party_names_similar(name, other.display_name):
                p_low, p_high = (
                    (other.id, party.id) if other.id < party.id else (party.id, other.id)
                )
                existing_pair = db.execute(
                    select(PartyMergeReview).where(
                        PartyMergeReview.company_id == company_id,
                        PartyMergeReview.primary_party_id == p_low,
                        PartyMergeReview.candidate_party_id == p_high,
                    )
                ).scalar_one_or_none()
                if existing_pair is None:
                    db.add(
                        PartyMergeReview(
                            company_id=company_id,
                            primary_party_id=p_low,
                            candidate_party_id=p_high,
                            similarity_score=compute_name_similarity(other.display_name, name),
                            status=MergeReviewStatus.PENDING,
                        )
                    )
                _ensure_open_exception(
                    db,
                    company_id=company_id,
                    exception_type=ExceptionType.AMBIGUOUS_PARTY,
                    linked_entity_type="party",
                    linked_entity_id=str(party.id),
                    severity=ExceptionSeverity.MEDIUM,
                    details=(
                        f"Party '{name}' ({code}) has a similar name to "
                        f"'{other.display_name}' ({other.busy_party_code})"
                    ),
                )
                break
    else:
        changed: dict[str, Any] = {}
        if party.display_name != name:
            changed["display_name"] = {"from": party.display_name, "to": name}
            party.display_name = name
            party.normalized_name = norm_name
        if party.credit_limit != credit_limit:
            changed["credit_limit"] = {"from": str(party.credit_limit), "to": str(credit_limit)}
            party.credit_limit = credit_limit
        if party.status != status_val:
            changed["status"] = {"from": party.status.value, "to": status_val.value}
            party.status = status_val

        if changed:
            AuditService.record_event(
                db,
                company_id=company_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action="party.updated_on_import",
                entity_type="party",
                entity_id=party.id,
                after=changed,
            )


def _upsert_contact_row(
    db: Session,
    *,
    company_id: int,
    job: ImportJob,
    row_no: int,
    raw_row: dict[str, str],
    mapping: dict[str, str],
    seen_keys: set[str],
    actor_user_id: int | None,
) -> None:
    code = _cell(raw_row, mapping, "busy_party_code")
    if not code:
        raise RowParseError("MISSING_PARTY_CODE", "Party code is required")
    if code in seen_keys:
        raise RowParseError("DUPLICATE_ROW", f"Duplicate contact row for party '{code}'")
    seen_keys.add(code)

    party = db.execute(
        select(Party).where(Party.company_id == company_id, Party.busy_party_code == code)
    ).scalar_one_or_none()
    if party is None:
        raise RowParseError("UNKNOWN_PARTY", f"Party '{code}' not found in party master")

    raw_phone = _cell(raw_row, mapping, "phone")
    phone_e164, is_mobile, is_landline = (
        normalize_nepal_phone(raw_phone) if raw_phone else (None, False, False)
    )
    email_raw = _cell(raw_row, mapping, "email")
    email_valid = email_raw if ("@" in email_raw and "." in email_raw.split("@")[-1]) else None

    ch_raw = _cell(raw_row, mapping, "preferred_channel").lower()
    if ch_raw == "sms":
        channel = ChannelType.SMS
    elif ch_raw == "email":
        channel = ChannelType.EMAIL
    elif ch_raw == "none":
        channel = ChannelType.NONE
    else:
        channel = ChannelType.WHATSAPP

    lang = (
        LanguageCode.NE
        if _cell(raw_row, mapping, "preferred_language").lower() == "ne"
        else LanguageCode.EN
    )

    consent_raw = _cell(raw_row, mapping, "consent_status").lower()
    if consent_raw == "granted":
        consent = ConsentStatus.GRANTED
    elif consent_raw == "revoked":
        consent = ConsentStatus.REVOKED
    else:
        consent = ConsentStatus.PENDING

    opted_out = _cell(raw_row, mapping, "opted_out").lower() in {"yes", "true", "1", "y"}

    contact = db.execute(
        select(PartyContact).where(
            PartyContact.company_id == company_id,
            PartyContact.party_id == party.id,
            PartyContact.is_primary.is_(True),
        )
    ).scalar_one_or_none()

    contact_name = _cell(raw_row, mapping, "contact_name") or None
    if contact is None:
        contact = PartyContact(
            company_id=company_id,
            party_id=party.id,
            contact_name=contact_name,
            phone_e164=phone_e164,
            is_mobile_valid=is_mobile,
            is_landline=is_landline,
            email=email_valid,
            preferred_channel=channel,
            preferred_language=lang,
            consent_status=consent,
            opted_out=opted_out,
            is_primary=True,
        )
        db.add(contact)
        db.flush()
    else:
        contact.contact_name = contact_name
        contact.phone_e164 = phone_e164
        contact.is_mobile_valid = is_mobile
        contact.is_landline = is_landline
        contact.email = email_valid
        contact.preferred_channel = channel
        contact.preferred_language = lang
        contact.consent_status = consent
        contact.opted_out = opted_out

    if opted_out or consent == ConsentStatus.REVOKED:
        existing_dnc = db.execute(
            select(DoNotContact).where(
                DoNotContact.company_id == company_id,
                DoNotContact.party_id == party.id,
                DoNotContact.active.is_(True),
            )
        ).scalar_one_or_none()
        if existing_dnc is None:
            db.add(
                DoNotContact(
                    company_id=company_id,
                    party_id=party.id,
                    contact_id=contact.id,
                    channel="all",
                    reason="Imported opt-out / revoked consent",
                    active=True,
                    created_by=actor_user_id,
                )
            )

    if (
        (not is_mobile and not email_valid)
        or (raw_phone and not is_mobile)
        or (email_raw and not email_valid)
    ):
        _record_issue(
            db,
            company_id=company_id,
            import_job_id=job.id,
            row_number=row_no,
            issue_code="INVALID_CONTACT_DATA",
            details="Missing or non-mobile Nepal phone / invalid email",
            raw_row=raw_row,
        )
        _ensure_open_exception(
            db,
            company_id=company_id,
            exception_type=ExceptionType.MISSING_CONTACT,
            linked_entity_type="party",
            linked_entity_id=str(party.id),
            severity=ExceptionSeverity.LOW,
            details=f"Party {party.busy_party_code} has invalid/landline/missing contact details",
        )


def _upsert_invoice_row(
    db: Session,
    *,
    company_id: int,
    job: ImportJob,
    row_no: int,
    raw_row: dict[str, str],
    mapping: dict[str, str],
    seen_keys: set[str],
    actor_user_id: int | None,
    actor_role: str,
) -> None:
    party_code = _cell(raw_row, mapping, "busy_party_code")
    vkey = _cell(raw_row, mapping, "busy_voucher_key")
    if not party_code:
        raise RowParseError("MISSING_PARTY_CODE", "Party code is required")
    if not vkey:
        raise RowParseError("MISSING_VOUCHER_KEY", "BUSY voucher key is required")
    if vkey in seen_keys:
        raise RowParseError("DUPLICATE_ROW", f"Duplicate voucher key '{vkey}' in file")
    seen_keys.add(vkey)

    party = db.execute(
        select(Party).where(Party.company_id == company_id, Party.busy_party_code == party_code)
    ).scalar_one_or_none()
    if party is None:
        raise RowParseError("UNKNOWN_PARTY", f"Party '{party_code}' not found")

    inv_no = validate_invoice_number(_cell(raw_row, mapping, "invoice_number"))
    inv_date = parse_busy_date(_cell(raw_row, mapping, "invoice_date"), allow_empty=False)
    assert inv_date is not None
    due_date = parse_busy_date(_cell(raw_row, mapping, "due_date"), allow_empty=True)
    due_missing = due_date is None

    inv_amt = parse_decimal_amount(
        _cell(raw_row, mapping, "invoice_amount"), allow_zero=False, allow_negative=False
    )
    out_amt = parse_decimal_amount(
        _cell(raw_row, mapping, "outstanding_amount"), allow_zero=True, allow_negative=False
    )
    ref = _cell(raw_row, mapping, "reference_number") or None
    is_disputed = bool(ref and "DISPUTED" in ref.upper())

    if is_disputed:
        inv_status = InvoiceStatus.DISPUTED
    elif out_amt == Decimal("0.00"):
        inv_status = InvoiceStatus.PAID
    elif out_amt < inv_amt:
        inv_status = InvoiceStatus.PARTIAL
    else:
        inv_status = InvoiceStatus.OPEN

    invoice = db.execute(
        select(Invoice).where(Invoice.company_id == company_id, Invoice.busy_voucher_key == vkey)
    ).scalar_one_or_none()

    if invoice is None:
        invoice = Invoice(
            company_id=company_id,
            party_id=party.id,
            busy_voucher_key=vkey,
            invoice_number=inv_no,
            invoice_date=inv_date,
            due_date=due_date,
            due_date_missing=due_missing,
            invoice_amount=inv_amt,
            busy_pending_amount=out_amt,
            outstanding_amount=out_amt,
            reference_number=ref,
            is_disputed=is_disputed,
            dispute_reason="Imported with DISPUTED reference" if is_disputed else None,
            disputed_at=datetime.now(UTC) if is_disputed else None,
            status=inv_status,
            last_import_job_id=job.id,
        )
        db.add(invoice)
        db.flush()
    else:
        changed: dict[str, Any] = {}
        if invoice.outstanding_amount != out_amt:
            changed["outstanding_amount"] = {
                "from": str(invoice.outstanding_amount),
                "to": str(out_amt),
            }
            invoice.outstanding_amount = out_amt
        invoice.busy_pending_amount = out_amt
        if invoice.due_date != due_date:
            changed["due_date"] = {
                "from": str(invoice.due_date),
                "to": str(due_date),
            }
            invoice.due_date = due_date
            invoice.due_date_missing = due_missing
        if invoice.status != inv_status:
            changed["status"] = {"from": invoice.status.value, "to": inv_status.value}
            invoice.status = inv_status
        invoice.is_disputed = is_disputed
        if is_disputed and not invoice.dispute_reason:
            invoice.dispute_reason = "Imported with DISPUTED reference"
            invoice.disputed_at = datetime.now(UTC)
        invoice.reference_number = ref
        invoice.last_import_job_id = job.id

        if changed:
            AuditService.record_event(
                db,
                company_id=company_id,
                actor_user_id=actor_user_id,
                actor_role=actor_role,
                action="invoice.updated_on_import",
                entity_type="invoice",
                entity_id=invoice.id,
                after=changed,
            )

    if is_disputed:
        _ensure_open_exception(
            db,
            company_id=company_id,
            exception_type=ExceptionType.DISPUTED_BALANCE,
            linked_entity_type="invoice",
            linked_entity_id=str(invoice.id),
            severity=ExceptionSeverity.HIGH,
            details=f"Invoice {inv_no} marked disputed ({ref})",
        )

    if due_missing:
        _record_issue(
            db,
            company_id=company_id,
            import_job_id=job.id,
            row_number=row_no,
            issue_code="DUE_DATE_MISSING",
            details=f"Invoice {inv_no} has no due date; marked due_date_missing without guessing",
            raw_row=raw_row,
        )


def _upsert_receipt_row(
    db: Session,
    *,
    company_id: int,
    job: ImportJob,
    raw_row: dict[str, str],
    mapping: dict[str, str],
    seen_keys: set[str],
) -> None:
    party_code = _cell(raw_row, mapping, "busy_party_code")
    rkey = _cell(raw_row, mapping, "busy_receipt_key")
    if not rkey:
        raise RowParseError("MISSING_RECEIPT_KEY", "BUSY receipt key is required")
    if rkey in seen_keys:
        raise RowParseError("DUPLICATE_ROW", f"Duplicate receipt key '{rkey}' in file")
    seen_keys.add(rkey)

    pay_date = parse_busy_date(_cell(raw_row, mapping, "payment_date"), allow_empty=False)
    assert pay_date is not None
    amt = parse_decimal_amount(
        _cell(raw_row, mapping, "amount"), allow_zero=False, allow_negative=False
    )
    ref = _cell(raw_row, mapping, "reference") or None

    party = (
        db.execute(
            select(Party).where(Party.company_id == company_id, Party.busy_party_code == party_code)
        ).scalar_one_or_none()
        if party_code
        else None
    )

    payment = db.execute(
        select(Payment).where(Payment.company_id == company_id, Payment.busy_receipt_key == rkey)
    ).scalar_one_or_none()

    if payment is None:
        payment = Payment(
            company_id=company_id,
            party_id=party.id if party else None,
            busy_receipt_key=rkey,
            payment_date=pay_date,
            amount=amt,
            unallocated_amount=amt,
            reference=ref,
            status=PaymentStatus.UNMATCHED,
            last_import_job_id=job.id,
        )
        db.add(payment)
        db.flush()
    else:
        payment.amount = amt
        payment.payment_date = pay_date
        payment.reference = ref
        payment.last_import_job_id = job.id


def _upsert_adjustment_row(
    db: Session,
    *,
    company_id: int,
    raw_row: dict[str, str],
    mapping: dict[str, str],
    seen_keys: set[str],
) -> None:
    party_code = _cell(raw_row, mapping, "busy_party_code")
    src_ref = _cell(raw_row, mapping, "source_reference")
    if not party_code:
        raise RowParseError("MISSING_PARTY_CODE", "Party code is required")
    if not src_ref:
        raise RowParseError("MISSING_SOURCE_REF", "Adjustment reference is required")
    if src_ref in seen_keys:
        raise RowParseError("DUPLICATE_ROW", f"Duplicate adjustment '{src_ref}' in file")
    seen_keys.add(src_ref)

    party = db.execute(
        select(Party).where(Party.company_id == company_id, Party.busy_party_code == party_code)
    ).scalar_one_or_none()
    if party is None:
        raise RowParseError("UNKNOWN_PARTY", f"Party '{party_code}' not found")

    adj_date = parse_busy_date(_cell(raw_row, mapping, "adjustment_date"), allow_empty=False)
    assert adj_date is not None
    amt = parse_decimal_amount(
        _cell(raw_row, mapping, "amount"), allow_zero=False, allow_negative=False
    )
    linked_inv_no = _cell(raw_row, mapping, "linked_invoice_number")

    linked_inv = (
        db.execute(
            select(Invoice).where(
                Invoice.company_id == company_id,
                Invoice.party_id == party.id,
                Invoice.invoice_number == linked_inv_no,
            )
        ).scalar_one_or_none()
        if linked_inv_no
        else None
    )

    adj_type_raw = _cell(raw_row, mapping, "adjustment_type").lower()
    if adj_type_raw == "debit_note":
        adj_type = AdjustmentType.DEBIT_NOTE
    elif adj_type_raw == "discount":
        adj_type = AdjustmentType.DISCOUNT
    elif adj_type_raw == "writeoff":
        adj_type = AdjustmentType.WRITEOFF
    else:
        adj_type = AdjustmentType.CREDIT_NOTE

    adj = db.execute(
        select(Adjustment).where(
            Adjustment.company_id == company_id, Adjustment.source_reference == src_ref
        )
    ).scalar_one_or_none()

    status_val = AdjustmentStatus.APPLIED if linked_inv is not None else AdjustmentStatus.UNLINKED
    if adj is None:
        adj = Adjustment(
            company_id=company_id,
            party_id=party.id,
            invoice_id=linked_inv.id if linked_inv else None,
            adjustment_type=adj_type,
            amount=amt,
            adjustment_date=adj_date,
            source_reference=src_ref,
            status=status_val,
        )
        db.add(adj)
        db.flush()
    else:
        adj.invoice_id = linked_inv.id if linked_inv else None
        adj.amount = amt
        adj.adjustment_date = adj_date
        adj.status = status_val
