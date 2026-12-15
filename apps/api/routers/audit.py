"""Audit log inspection and hash-chain integrity verification routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import require_permission
from shared.db.models.core import AuditEvent, User
from shared.db.session import get_db
from shared.schemas.audit import AuditEventOut, AuditVerifyOut
from shared.security.audit import AuditService
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


@router.get("/events", response_model=list[AuditEventOut])
def list_audit_events(
    current_user: Annotated[User, Depends(require_permission(Permission.AUDIT_READ))],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10_000_000),
) -> list[AuditEventOut]:
    rows = (
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.company_id == current_user.company_id)
            .order_by(AuditEvent.seq.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return [AuditEventOut.model_validate(r) for r in rows]


@router.get("/verify", response_model=AuditVerifyOut)
def verify_audit_chain(
    current_user: Annotated[User, Depends(require_permission(Permission.AUDIT_VERIFY))],
    db: Annotated[Session, Depends(get_db)],
) -> AuditVerifyOut:
    result = AuditService.verify_chain(db, company_id=current_user.company_id)
    return AuditVerifyOut(
        company_id=current_user.company_id,
        valid=result.valid,
        checked_count=result.checked_count,
        broken_seq=result.broken_seq,
        reason=result.reason,
    )
