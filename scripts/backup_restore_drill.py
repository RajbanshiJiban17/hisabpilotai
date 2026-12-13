"""Live MySQL backup, Fernet encryption, restore drill, and checksum verification script."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from shared.config import get_settings

load_dotenv()

_SAFE_DB_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _validate_db_name(name: str) -> str:
    if not _SAFE_DB_RE.match(name):
        raise ValueError(f"Unsafe database identifier: {name!r}")
    return name


def run_backup_restore_drill(
    *,
    source_db_url: str | None = None,
    backup_dir: Path = Path("backups"),
    drill_db_name: str = "hisabpilot_drill_verify",
) -> dict[str, object]:
    """Execute end-to-end mysqldump -> compress/encrypt -> restore -> parity verify -> cleanup."""
    settings = get_settings()
    raw_url = source_db_url or os.environ.get("TEST_DATABASE_URL") or settings.database_url
    parsed = make_url(raw_url)
    if parsed.get_backend_name() != "mysql":
        raise RuntimeError(f"Backup drill requires MySQL URL, got {parsed.get_backend_name()}")

    source_db = _validate_db_name(parsed.database or "hisabpilot")
    drill_db = _validate_db_name(drill_db_name)
    host = parsed.host or "127.0.0.1"
    port = str(parsed.port or 3306)
    user = parsed.username or "root"
    password = parsed.password or ""

    # Use admin/root credentials when provided so CREATE/DROP DATABASE for drill DB succeeds
    admin_user = os.environ.get(
        "MYSQL_DRILL_ADMIN_USER", "root" if os.environ.get("MYSQL_ROOT_PASSWORD") else user
    )
    admin_password = os.environ.get("MYSQL_ROOT_PASSWORD") or password

    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    artifact_path = backup_dir / f"{source_db}_drill_{ts}.sql.gz.enc"

    env = os.environ.copy()
    if admin_password:
        env["MYSQL_PWD"] = admin_password

    mysqldump_bin = shutil.which("mysqldump") or "mysqldump"
    dump_cmd = [
        mysqldump_bin,
        f"-h{host}",
        f"-P{port}",
        f"-u{admin_user}",
        "--single-transaction",
        "--routines",
        "--triggers",
        "--default-character-set=utf8mb4",
        source_db,
    ]
    dump_proc = subprocess.run(dump_cmd, env=env, capture_output=True, check=False)  # noqa: S603
    if dump_proc.returncode != 0:
        err_msg = dump_proc.stderr.decode("utf-8", "ignore")
        raise RuntimeError(f"mysqldump failed ({dump_proc.returncode}): {err_msg}")

    sql_bytes = dump_proc.stdout
    sql_sha256 = hashlib.sha256(sql_bytes).hexdigest()
    gz_bytes = gzip.compress(sql_bytes)
    fernet = Fernet(settings.credential_encryption_key.encode("utf-8"))
    enc_bytes = fernet.encrypt(gz_bytes)
    artifact_path.write_bytes(enc_bytes)

    # Decrypt + decompress + verify integrity hash before restoring
    restored_gz = fernet.decrypt(artifact_path.read_bytes())
    restored_sql = gzip.decompress(restored_gz)
    restored_sha256 = hashlib.sha256(restored_sql).hexdigest()
    if restored_sha256 != sql_sha256:
        raise AssertionError("Backup checksum mismatch after decryption")

    base_admin_url = parsed.set(username=admin_user, password=admin_password, database=None)
    admin_engine = create_engine(base_admin_url, pool_pre_ping=True, future=True)

    try:
        with admin_engine.begin() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS `{drill_db}`"))
            conn.execute(
                text(
                    f"CREATE DATABASE `{drill_db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )

        with tempfile.NamedTemporaryFile(suffix=".sql", delete=False) as tf:
            tf.write(restored_sql)
            temp_sql_path = Path(tf.name)

        try:
            mysql_bin = shutil.which("mysql") or "mysql"
            with temp_sql_path.open("rb") as sql_fh:
                restore_proc = subprocess.run(  # noqa: S603
                    [
                        mysql_bin,
                        f"-h{host}",
                        f"-P{port}",
                        f"-u{admin_user}",
                        "--default-character-set=utf8mb4",
                        drill_db,
                    ],
                    stdin=sql_fh,
                    env=env,
                    capture_output=True,
                    check=False,
                )
            if restore_proc.returncode != 0:
                raise RuntimeError(
                    f"mysql restore failed ({restore_proc.returncode}): "
                    f"{restore_proc.stderr.decode('utf-8', 'ignore')}"
                )
        finally:
            temp_sql_path.unlink(missing_ok=True)

        # Verify table counts and financial sums match between source DB and restored drill DB
        with admin_engine.connect() as conn:
            src_tables = [
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :s AND table_type = 'BASE TABLE' ORDER BY table_name"
                    ),
                    {"s": source_db},
                ).all()
            ]
            dst_tables = [
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :s AND table_type = 'BASE TABLE' ORDER BY table_name"
                    ),
                    {"s": drill_db},
                ).all()
            ]
            if src_tables != dst_tables:
                raise AssertionError(f"Table list mismatch: {src_tables} != {dst_tables}")

            row_diffs: dict[str, tuple[int, int]] = {}
            for tbl in src_tables:
                safe_t = _validate_db_name(tbl)
                c_src = int(
                    conn.execute(
                        text(f"SELECT COUNT(*) FROM `{source_db}`.`{safe_t}`")  # noqa: S608
                    ).scalar_one()
                )
                c_dst = int(
                    conn.execute(
                        text(f"SELECT COUNT(*) FROM `{drill_db}`.`{safe_t}`")  # noqa: S608
                    ).scalar_one()
                )
                if c_src != c_dst:
                    row_diffs[tbl] = (c_src, c_dst)
            if row_diffs:
                raise AssertionError(f"Row count mismatch after restore: {row_diffs}")

            financial_match = True
            if "invoices" in src_tables:
                src_sum_sql = (
                    f"SELECT COALESCE(SUM(invoice_amount),0), "  # noqa: S608
                    f"COALESCE(SUM(outstanding_amount),0) "
                    f"FROM `{source_db}`.`invoices`"
                )
                dst_sum_sql = (
                    f"SELECT COALESCE(SUM(invoice_amount),0), "  # noqa: S608
                    f"COALESCE(SUM(outstanding_amount),0) "
                    f"FROM `{drill_db}`.`invoices`"
                )
                s_inv = conn.execute(text(src_sum_sql)).one()
                d_inv = conn.execute(text(dst_sum_sql)).one()
                financial_match = tuple(s_inv) == tuple(d_inv)
                if not financial_match:
                    raise AssertionError(f"Financial totals mismatch: {s_inv} != {d_inv}")

        return {
            "status": "passed",
            "source_db": source_db,
            "drill_db": drill_db,
            "artifact_path": str(artifact_path),
            "sql_bytes": len(sql_bytes),
            "encrypted_bytes": len(enc_bytes),
            "sha256_verified": sql_sha256,
            "tables_verified": len(src_tables),
            "financial_parity": financial_match,
        }
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS `{drill_db}`"))
        admin_engine.dispose()


if __name__ == "__main__":
    try:
        result = run_backup_restore_drill()
        print(json.dumps(result, indent=2))
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2), file=sys.stderr)
        sys.exit(1)
