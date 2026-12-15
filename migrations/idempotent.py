"""Idempotent DDL helpers for Alembic migrations across fresh and legacy MySQL 8 schemas."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


def has_table(table_name: str) -> bool:
    insp = inspect(op.get_bind())
    return bool(insp.has_table(table_name))


def has_column(table_name: str, col_name: str) -> bool:
    insp = inspect(op.get_bind())
    if not insp.has_table(table_name):
        return False
    return any(col["name"] == col_name for col in insp.get_columns(table_name))


def has_index(table_name: str, index_name: str) -> bool:
    insp = inspect(op.get_bind())
    if not insp.has_table(table_name):
        return False
    return any(idx.get("name") == index_name for idx in insp.get_indexes(table_name))


def find_fk_name(
    table_name: str,
    constrained_cols: list[str],
    preferred_name: str | None = None,
) -> str | None:
    insp = inspect(op.get_bind())
    if not insp.has_table(table_name):
        return None
    for fk in insp.get_foreign_keys(table_name):
        if preferred_name and fk.get("name") == preferred_name:
            return preferred_name
        if list(fk.get("constrained_columns") or []) == constrained_cols:
            name = fk.get("name")
            return str(name) if name else None
    return None


def add_column_if_missing(table_name: str, column: sa.Column[Any]) -> None:
    if column.name and not has_column(table_name, column.name):
        op.add_column(table_name, column)


def drop_column_if_exists(table_name: str, col_name: str) -> None:
    if has_column(table_name, col_name):
        op.drop_column(table_name, col_name)


def create_table_if_missing(table_name: str, *columns: Any, **kw: Any) -> None:
    if not has_table(table_name):
        op.create_table(table_name, *columns, **kw)


def drop_table_if_exists(table_name: str) -> None:
    if has_table(table_name):
        op.drop_table(table_name)


def create_index_if_missing(index_name: str, table_name: str, columns: list[str]) -> None:
    if has_table(table_name) and not has_index(table_name, index_name):
        op.create_index(index_name, table_name, columns)


def drop_index_if_exists(index_name: str, table_name: str) -> None:
    if has_index(table_name, index_name):
        op.drop_index(index_name, table_name=table_name)


def create_fk_if_missing(
    constraint_name: str,
    source_table: str,
    referent_table: str,
    local_cols: list[str],
    remote_cols: list[str],
    *,
    ondelete: str | None = None,
) -> None:
    if find_fk_name(source_table, local_cols, preferred_name=constraint_name) is None:
        op.create_foreign_key(
            constraint_name,
            source_table,
            referent_table,
            local_cols,
            remote_cols,
            ondelete=ondelete,
        )


def drop_fk_if_exists(
    table_name: str,
    local_cols: list[str],
    preferred_name: str | None = None,
) -> None:
    fk_name = find_fk_name(table_name, local_cols, preferred_name=preferred_name)
    if fk_name:
        op.drop_constraint(fk_name, table_name, type_="foreignkey")
