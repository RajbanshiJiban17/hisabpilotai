"""Audit log and integrity verification schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from shared.schemas.common import APIModel


class AuditEventOut(APIModel):
    id: int
    company_id: int
    seq: int
    actor_user_id: int | None
    actor_role: str
    request_id: str
    action: str
    entity_type: str
    entity_id: str
    before_json: dict[str, Any] | None
    after_json: dict[str, Any] | None
    prev_hash: str
    row_hash: str
    created_at: datetime


class AuditVerifyOut(APIModel):
    company_id: int
    valid: bool
    checked_count: int
    broken_seq: int | None = None
    reason: str | None = None
