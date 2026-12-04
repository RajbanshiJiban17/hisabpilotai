"""Decimal-safe, multi-format parsers and normalizers for BUSY Excel/CSV exports."""

from __future__ import annotations

import csv
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

from openpyxl import load_workbook

TWO_DP = Decimal("0.01")

DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%d-%b-%Y",
    "%d %b %Y",
)

_CURRENCY_PREFIX_RE = re.compile(r"^(?:NPR|RS\.?|रू\.?)\s*", re.IGNORECASE)
_CLEAN_DECIMAL_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:pvt|private|ltd|limited|co|company|inc|traders|enterprises)\b", re.IGNORECASE
)


class RowParseError(ValueError):
    """Structured parse error carrying machine-readable issue code."""

    def __init__(self, issue_code: str, message: str) -> None:
        super().__init__(message)
        self.issue_code = issue_code


def parse_decimal_amount(
    raw: Decimal | int | str,
    *,
    allow_zero: bool = True,
    allow_negative: bool = False,
) -> Decimal:
    """Parse money strictly into quantized Decimal(0.01); never accepts float."""
    if isinstance(raw, float):
        raise TypeError("float is prohibited for money parsing")

    if isinstance(raw, Decimal):
        dec = raw
    elif isinstance(raw, int):
        dec = Decimal(raw)
    else:
        text = raw.strip()
        if not text:
            raise RowParseError("MISSING_AMOUNT", "Amount value is empty")
        text = _CURRENCY_PREFIX_RE.sub("", text).strip()
        text = text.replace(",", "")
        if not _CLEAN_DECIMAL_RE.match(text):
            raise RowParseError("INVALID_AMOUNT", f"Invalid numeric amount '{raw}'")
        try:
            dec = Decimal(text)
        except InvalidOperation as exc:
            raise RowParseError("INVALID_AMOUNT", f"Invalid decimal '{raw}'") from exc

    if not dec.is_finite():
        raise RowParseError("INVALID_AMOUNT", "Non-finite amount is not allowed")

    quantized = dec.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    if not allow_negative and quantized < Decimal("0.00"):
        raise RowParseError("NEGATIVE_AMOUNT", f"Negative amount '{quantized}' is not allowed")
    if not allow_zero and quantized == Decimal("0.00"):
        raise RowParseError("ZERO_AMOUNT", "Amount must be greater than zero")
    return quantized


def parse_busy_date(raw: date | datetime | str | None, *, allow_empty: bool = False) -> date | None:
    """Parse BUSY export dates across ISO, slash, dash, and dot formats."""
    if raw is None:
        if allow_empty:
            return None
        raise RowParseError("MISSING_DATE", "Required date is empty")

    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw

    text = raw.strip()
    if not text:
        if allow_empty:
            return None
        raise RowParseError("MISSING_DATE", "Required date is empty")

    # Strip optional time component if present (e.g. '2026-11-20 00:00:00')
    date_part = text.split(" ")[0].strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    raise RowParseError("INVALID_DATE", f"Unrecognized or invalid date '{raw}'")


def normalize_party_name(name: str) -> str:
    """Normalize party display names for matching and duplicate/similarity checks."""
    cleaned = _PUNCT_RE.sub(" ", name.strip().lower())
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def are_party_names_similar(name_a: str, name_b: str, threshold: float = 0.86) -> bool:
    """Return True if two distinct party names are suspiciously similar."""
    norm_a = normalize_party_name(name_a)
    norm_b = normalize_party_name(name_b)
    if not norm_a or not norm_b or norm_a == norm_b:
        return False

    stem_a = _WHITESPACE_RE.sub(" ", _LEGAL_SUFFIX_RE.sub(" ", norm_a)).strip()
    stem_b = _WHITESPACE_RE.sub(" ", _LEGAL_SUFFIX_RE.sub(" ", norm_b)).strip()
    if stem_a and stem_a == stem_b:
        return True
    return SequenceMatcher(None, norm_a, norm_b).ratio() >= threshold


def validate_invoice_number(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > 128:
        raise RowParseError("INVALID_INVOICE_NO", "Invoice number is empty or too long")
    if any(ord(ch) < 32 for ch in cleaned):
        raise RowParseError("INVALID_INVOICE_NO", "Invoice number contains control characters")
    if not any(ch.isalnum() for ch in cleaned):
        raise RowParseError("INVALID_INVOICE_NO", f"Invalid invoice number '{raw}'")
    return cleaned


def _excel_cell_to_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        # Convert openpyxl numeric cell safely via str before Decimal parsing
        return str(Decimal(str(value)))
    return str(value).strip()


def read_tabular_rows(
    file_path: Path,
    *,
    expected_columns: set[str] | None = None,
) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """Read CSV or read-only XLSX rows, auto-detecting the header row safely."""
    ext = file_path.suffix.lower()
    raw_rows: list[tuple[int, list[str]]] = []

    if ext == ".csv":
        try:
            with file_path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.reader(fh)
                for idx, row in enumerate(reader, start=1):
                    cells = [c.strip() for c in row]
                    if any(cells):
                        raw_rows.append((idx, cells))
        except UnicodeDecodeError as exc:
            raise RowParseError("ENCODING_ERROR", "CSV file is not valid UTF-8") from exc
    elif ext == ".xlsx":
        wb = load_workbook(filename=file_path, read_only=True, data_only=True)
        try:
            ws = wb.active
            if ws is None:
                raise RowParseError("EMPTY_WORKBOOK", "XLSX file has no active sheet")
            for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = [_excel_cell_to_str(cell) for cell in row]
                if any(cells):
                    raw_rows.append((idx, cells))
        finally:
            wb.close()
    else:
        raise RowParseError("UNSUPPORTED_EXTENSION", f"Unsupported file extension '{ext}'")

    if not raw_rows:
        raise RowParseError("EMPTY_FILE", "File contains no non-empty rows")

    # Detect header row within first 5 non-empty rows (handles BUSY report title banners)
    header_idx = 0
    if expected_columns:
        expected_lower = {c.strip().lower() for c in expected_columns if c.strip()}
        best_hits = -1
        for pos, (_row_no, cells) in enumerate(raw_rows[:5]):
            cell_set = {c.strip().lower() for c in cells if c.strip()}
            hits = len(expected_lower & cell_set)
            if hits > best_hits:
                best_hits = hits
                header_idx = pos

    headers = [h.strip() for h in raw_rows[header_idx][1]]
    data_rows: list[tuple[int, dict[str, str]]] = []
    for row_no, cells in raw_rows[header_idx + 1 :]:
        row_dict: dict[str, str] = {}
        for col_idx, header in enumerate(headers):
            if not header:
                continue
            row_dict[header] = cells[col_idx] if col_idx < len(cells) else ""
        data_rows.append((row_no, row_dict))

    return headers, data_rows
