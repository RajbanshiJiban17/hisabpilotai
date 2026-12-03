"""Apply least-privilege per-table MySQL 8 grants for the runtime application user.

Must be executed using a privileged/migration MySQL connection after Alembic
migrations create the tables. Ensures `hisabpilot_app` has SELECT/INSERT only
on `audit_events` (no UPDATE/DELETE/DROP/ALTER) and CRUD without DDL on
operational tables.
"""

from __future__ import annotations

import os
import re

from sqlalchemy import create_engine, text

from shared.config import get_settings

SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def apply_least_privilege_grants(
    migration_db_url: str,
    db_name: str,
    app_user: str,
) -> None:
    if not SAFE_IDENT_RE.match(db_name) or not SAFE_IDENT_RE.match(app_user):
        raise ValueError("Invalid MySQL database or user identifier")

    engine = create_engine(migration_db_url, pool_pre_ping=True)
    with engine.begin() as conn:
        if conn.dialect.name != "mysql":
            return

        tables_rows = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = :schema AND table_type = 'BASE TABLE'"
            ),
            {"schema": db_name},
        ).fetchall()
        table_names = [str(r[0]) for r in tables_rows if SAFE_IDENT_RE.match(str(r[0]))]

        # Revoke broad DB-level grants so table-level append-only rules take effect
        revoke_sql = f"REVOKE ALL PRIVILEGES ON `{db_name}`.* FROM '{app_user}'@'%'"  # nosec B608
        conn.execute(text(revoke_sql))

        for tbl in table_names:
            if tbl == "audit_events":
                grant_sql = (
                    f"GRANT SELECT, INSERT ON `{db_name}`.`audit_events` "  # nosec B608
                    f"TO '{app_user}'@'%'"
                )
            elif tbl == "alembic_version":
                grant_sql = (
                    f"GRANT SELECT ON `{db_name}`.`alembic_version` "  # nosec B608
                    f"TO '{app_user}'@'%'"
                )
            else:
                grant_sql = (
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{db_name}`.`{tbl}` "  # nosec B608
                    f"TO '{app_user}'@'%'"
                )
            conn.execute(text(grant_sql))


def main() -> None:
    settings = get_settings()
    url = os.environ.get("MIGRATION_DATABASE_URL") or settings.migration_database_url
    db_name = os.environ.get("MYSQL_DATABASE", "hisabpilot")
    app_user = os.environ.get("MYSQL_APP_USER", "hisabpilot_app")
    apply_least_privilege_grants(url, db_name, app_user)
    print(f"Applied least-privilege MySQL grants for {app_user} on {db_name}.")


if __name__ == "__main__":
    main()
