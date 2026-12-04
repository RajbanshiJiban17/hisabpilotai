"""Versioned BUSY column mapping management and dry-run sample validation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from services.imports.parsers import (
    RowParseError,
    parse_busy_date,
    parse_decimal_amount,
    read_tabular_rows,
    validate_invoice_number,
)
from shared.db.models.enums import DatasetType
from shared.db.models.receivables import ColumnMapping
from shared.security.audit import AuditService

REQUIRED_FIELDS: dict[DatasetType, tuple[str, ...]] = {
    DatasetType.PARTY: ("busy_party_code", "display_name"),
    DatasetType.INVOICE: (
        "busy_party_code",
        "busy_voucher_key",
        "invoice_number",
        "invoice_date",
        "invoice_amount",
        "outstanding_amount",
    ),
    DatasetType.RECEIPT: ("busy_party_code", "busy_receipt_key", "payment_date", "amount"),
    DatasetType.ADJUSTMENT: ("busy_party_code", "source_reference", "adjustment_date", "amount"),
    DatasetType.CONTACT: ("busy_party_code",),
}

# Shipped defaults marked ASSUMED until verified against real BUSY exports.
ASSUMED_DEFAULT_MAPPINGS: dict[DatasetType, dict[str, str]] = {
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


@dataclass(frozen=True)
class MappingPreviewIssue:
    row_number: int
    issue_code: str
    details: str


@dataclass(frozen=True)
class MappingPreviewResult:
    valid: bool
    detected_headers: list[str]
    missing_columns: list[str]
    sample_rows_checked: int
    sample_valid_count: int
    sample_issues: list[MappingPreviewIssue]


def get_active_mapping(
    db: Session,
    *,
    company_id: int,
    dataset_type: DatasetType,
) -> ColumnMapping:
    """Return active ColumnMapping for company/dataset, seeding ASSUMED default if absent."""
    mapping = db.execute(
        select(ColumnMapping).where(
            ColumnMapping.company_id == company_id,
            ColumnMapping.dataset_type == dataset_type,
            ColumnMapping.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if mapping is not None:
        return mapping

    latest_ver = (
        db.execute(
            select(func.coalesce(func.max(ColumnMapping.version), 0)).where(
                ColumnMapping.company_id == company_id,
                ColumnMapping.dataset_type == dataset_type,
            )
        ).scalar_one()
        or 0
    )
    mapping = ColumnMapping(
        company_id=company_id,
        dataset_type=dataset_type,
        version=int(latest_ver) + 1,
        is_active=True,
        is_assumed_default=True,
        notes="ASSUMED - verify with real export",
        mapping_json=dict(ASSUMED_DEFAULT_MAPPINGS[dataset_type]),
    )
    db.add(mapping)
    db.flush()
    return mapping


def create_mapping_version(
    db: Session,
    *,
    company_id: int,
    dataset_type: DatasetType,
    mapping_json: dict[str, str],
    notes: str | None,
    activate: bool,
    actor_user_id: int | None,
    actor_role: str,
) -> ColumnMapping:
    for req_field in REQUIRED_FIELDS[dataset_type]:
        if not mapping_json.get(req_field, "").strip():
            raise ValueError(f"Mapping is missing required field '{req_field}'")

    latest_ver = (
        db.execute(
            select(func.coalesce(func.max(ColumnMapping.version), 0)).where(
                ColumnMapping.company_id == company_id,
                ColumnMapping.dataset_type == dataset_type,
            )
        ).scalar_one()
        or 0
    )
    if activate:
        db.execute(
            update(ColumnMapping)
            .where(
                ColumnMapping.company_id == company_id,
                ColumnMapping.dataset_type == dataset_type,
                ColumnMapping.is_active.is_(True),
            )
            .values(is_active=False)
        )

    new_mapping = ColumnMapping(
        company_id=company_id,
        dataset_type=dataset_type,
        version=int(latest_ver) + 1,
        is_active=activate,
        is_assumed_default=False,
        notes=notes,
        mapping_json=mapping_json,
        created_by=actor_user_id,
    )
    db.add(new_mapping)
    db.flush()

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="mapping.created",
        entity_type="column_mapping",
        entity_id=new_mapping.id,
        after={
            "dataset_type": dataset_type.value,
            "version": new_mapping.version,
            "is_active": activate,
        },
    )
    db.commit()
    db.refresh(new_mapping)
    return new_mapping


def activate_mapping_version(
    db: Session,
    *,
    company_id: int,
    mapping_id: int,
    actor_user_id: int | None,
    actor_role: str,
) -> ColumnMapping | None:
    target = db.execute(
        select(ColumnMapping).where(
            ColumnMapping.id == mapping_id,
            ColumnMapping.company_id == company_id,
        )
    ).scalar_one_or_none()
    if target is None:
        return None

    db.execute(
        update(ColumnMapping)
        .where(
            ColumnMapping.company_id == company_id,
            ColumnMapping.dataset_type == target.dataset_type,
            ColumnMapping.is_active.is_(True),
        )
        .values(is_active=False)
    )
    target.is_active = True

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="mapping.activated",
        entity_type="column_mapping",
        entity_id=target.id,
        after={"dataset_type": target.dataset_type.value, "version": target.version},
    )
    db.commit()
    db.refresh(target)
    return target


def preview_mapping_validation(
    *,
    file_path: Path,
    dataset_type: DatasetType,
    mapping_json: dict[str, str],
    sample_limit: int = 20,
) -> MappingPreviewResult:
    """Validate headers and dry-run parse up to `sample_limit` rows without DB writes."""
    expected_cols = {v for v in mapping_json.values() if v.strip()}
    try:
        headers, rows = read_tabular_rows(file_path, expected_columns=expected_cols)
    except RowParseError as exc:
        return MappingPreviewResult(
            valid=False,
            detected_headers=[],
            missing_columns=[],
            sample_rows_checked=0,
            sample_valid_count=0,
            sample_issues=[
                MappingPreviewIssue(row_number=0, issue_code=exc.issue_code, details=str(exc))
            ],
        )

    header_set = set(headers)
    missing: list[str] = []
    for req_field in REQUIRED_FIELDS[dataset_type]:
        col_name = mapping_json.get(req_field, "")
        if not col_name or col_name not in header_set:
            missing.append(col_name or req_field)

    if missing:
        return MappingPreviewResult(
            valid=False,
            detected_headers=headers,
            missing_columns=missing,
            sample_rows_checked=0,
            sample_valid_count=0,
            sample_issues=[
                MappingPreviewIssue(
                    row_number=1,
                    issue_code="MISSING_REQUIRED_COLUMNS",
                    details=f"Missing mapped columns: {', '.join(missing)}",
                )
            ],
        )

    sample = rows[:sample_limit]
    issues: list[MappingPreviewIssue] = []
    valid_count = 0

    for row_no, raw_row in sample:
        try:
            _validate_sample_row(dataset_type, mapping_json, raw_row)
            valid_count += 1
        except RowParseError as exc:
            issues.append(
                MappingPreviewIssue(row_number=row_no, issue_code=exc.issue_code, details=str(exc))
            )

    return MappingPreviewResult(
        valid=len(issues) == 0 and valid_count > 0,
        detected_headers=headers,
        missing_columns=[],
        sample_rows_checked=len(sample),
        sample_valid_count=valid_count,
        sample_issues=issues,
    )


def _cell(row: dict[str, str], mapping: dict[str, str], field: str) -> str:
    col = mapping.get(field, "")
    return row.get(col, "").strip() if col else ""


def _validate_sample_row(
    dataset_type: DatasetType,
    mapping: dict[str, str],
    row: dict[str, str],
) -> None:
    party_code = _cell(row, mapping, "busy_party_code")
    if not party_code:
        raise RowParseError("MISSING_PARTY_CODE", "Party code is required")

    if dataset_type == DatasetType.PARTY:
        if not _cell(row, mapping, "display_name"):
            raise RowParseError("MISSING_PARTY_NAME", "Party name is required")
        limit_raw = _cell(row, mapping, "credit_limit")
        if limit_raw:
            parse_decimal_amount(limit_raw, allow_zero=True, allow_negative=False)
    elif dataset_type == DatasetType.INVOICE:
        if not _cell(row, mapping, "busy_voucher_key"):
            raise RowParseError("MISSING_VOUCHER_KEY", "Voucher key is required")
        validate_invoice_number(_cell(row, mapping, "invoice_number"))
        parse_busy_date(_cell(row, mapping, "invoice_date"), allow_empty=False)
        parse_busy_date(_cell(row, mapping, "due_date"), allow_empty=True)
        parse_decimal_amount(_cell(row, mapping, "invoice_amount"), allow_zero=False)
        parse_decimal_amount(_cell(row, mapping, "outstanding_amount"), allow_zero=True)
    elif dataset_type == DatasetType.RECEIPT:
        if not _cell(row, mapping, "busy_receipt_key"):
            raise RowParseError("MISSING_RECEIPT_KEY", "Receipt key is required")
        parse_busy_date(_cell(row, mapping, "payment_date"), allow_empty=False)
        parse_decimal_amount(_cell(row, mapping, "amount"), allow_zero=False)
    elif dataset_type == DatasetType.ADJUSTMENT:
        if not _cell(row, mapping, "source_reference"):
            raise RowParseError("MISSING_SOURCE_REF", "Adjustment reference is required")
        parse_busy_date(_cell(row, mapping, "adjustment_date"), allow_empty=False)
        parse_decimal_amount(_cell(row, mapping, "amount"), allow_zero=False)
    elif dataset_type == DatasetType.CONTACT:
        # Contact rows allow partial contact details (flagged at import time if missing/invalid)
        pass


def get_mapping_summary(mapping: ColumnMapping) -> dict[str, Any]:
    return {
        "id": mapping.id,
        "dataset_type": mapping.dataset_type.value,
        "version": mapping.version,
        "is_active": mapping.is_active,
        "is_assumed_default": mapping.is_assumed_default,
        "notes": mapping.notes,
        "mapping_json": mapping.mapping_json,
    }
