"""Security validation for uploaded BUSY Excel/CSV exports (ASVS L2)."""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

MAX_IMPORT_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_XLSX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB
MAX_ZIP_ENTRIES = 500
MAX_ZIP_RATIO = 100

ALLOWED_EXTENSIONS = frozenset({".csv", ".xlsx"})
FORBIDDEN_MAGIC_PREFIXES = (
    b"\x7fELF",  # ELF executable
    b"MZ",  # Windows PE/EXE
    b"%PDF",  # PDF disguised as CSV
)
_DISGUISED_MARKUP_SNIFFS = (b"<!doctype", b"<html", b"<script", b"<svg", b"<?php")
_XML_DANGEROUS_MARKERS = (b"<!entity", b"<!doctype")
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class ImportSecurityError(ValueError):
    """Raised when an uploaded file fails extension, size, magic-byte, or zip-bomb checks."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def sanitize_filename(filename: str) -> str:
    base = Path(filename).name.strip().lstrip(".")
    cleaned = SAFE_FILENAME_RE.sub("_", base).strip("._")
    return cleaned[:120] or "upload.csv"


def _check_xlsx_safety(content: bytes) -> None:
    if not content.startswith(b"PK\x03\x04"):
        raise ImportSecurityError(
            "INVALID_MAGIC_BYTES", "File does not have valid XLSX (ZIP) magic bytes"
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ImportSecurityError("ZIP_BOMB", "XLSX archive contains too many entries")
            total_uncompressed = 0
            names = set()
            for info in infos:
                names.add(info.filename)
                if ".." in Path(info.filename).parts or info.filename.startswith(("/", "\\")):
                    raise ImportSecurityError("ZIP_TRAVERSAL", "Unsafe path inside XLSX archive")
                total_uncompressed += info.file_size
                if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_ZIP_RATIO:
                    raise ImportSecurityError(
                        "ZIP_BOMB", "XLSX archive exceeds safe compression ratio"
                    )
                if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise ImportSecurityError(
                        "ZIP_BOMB", "XLSX uncompressed content exceeds 100 MB limit"
                    )
                if info.filename.lower().endswith((".xml", ".rels")):
                    xml_head = zf.read(info.filename)[:65536].lower()
                    if any(marker in xml_head for marker in _XML_DANGEROUS_MARKERS):
                        raise ImportSecurityError(
                            "XXE_BLOCKED",
                            "XLSX XML contains disallowed DOCTYPE or ENTITY declaration",
                        )
            if "[Content_Types].xml" not in names:
                raise ImportSecurityError("INVALID_XLSX", "Archive is missing [Content_Types].xml")
    except zipfile.BadZipFile as exc:
        raise ImportSecurityError("CORRUPT_XLSX", "Corrupt or unreadable XLSX archive") from exc


def _check_csv_safety(content: bytes) -> None:
    if content.startswith(b"PK\x03\x04") or any(
        content.startswith(prefix) for prefix in FORBIDDEN_MAGIC_PREFIXES
    ):
        raise ImportSecurityError(
            "INVALID_MAGIC_BYTES", "Binary file disguised with .csv extension"
        )
    if b"\x00" in content[:8192]:
        raise ImportSecurityError("INVALID_MAGIC_BYTES", "CSV contains binary NUL bytes")
    sniff = content[:2048].lstrip().lower()
    if any(sniff.startswith(tag) for tag in _DISGUISED_MARKUP_SNIFFS):
        raise ImportSecurityError(
            "DISGUISED_MARKUP", "HTML/script/SVG markup disguised with .csv extension"
        )
    try:
        content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportSecurityError("ENCODING_ERROR", "CSV file is not valid UTF-8 encoding") from exc


def validate_and_store_upload(
    *,
    company_id: int,
    filename: str,
    content: bytes,
    storage_dir: Path,
) -> tuple[str, str, Path]:
    """Validate file extension, size, magic bytes, zip-safety, and persist safely.

    Returns (sanitized_filename, sha256_hex, stored_path).
    """
    if not content:
        raise ImportSecurityError("EMPTY_FILE", "Uploaded file is empty")
    if len(content) > MAX_IMPORT_BYTES:
        raise ImportSecurityError("FILE_TOO_LARGE", "Uploaded file exceeds 25 MB limit")

    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ImportSecurityError(
            "UNSUPPORTED_EXTENSION", f"Unsupported file extension '{ext}'; use .csv or .xlsx"
        )

    if ext == ".xlsx":
        _check_xlsx_safety(content)
    else:
        _check_csv_safety(content)

    checksum = hashlib.sha256(content).hexdigest()
    storage_dir.mkdir(parents=True, exist_ok=True)
    target_path = storage_dir / f"co_{company_id}_{checksum[:16]}_{safe_name}"
    target_path.write_bytes(content)
    return safe_name, checksum, target_path
