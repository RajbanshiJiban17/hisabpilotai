"""Exception Centre API endpoints (assign, comment, escalate, resolve/dismiss)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.exceptions.service import (
    add_exception_comment,
    assign_exception_owner,
    escalate_exception,
    get_exception_detail,
    list_exceptions,
    resolve_exception,
)
from shared.db.models.core import User
from shared.db.models.enums import ExceptionSeverity, ExceptionStatus, ExceptionType
from shared.db.models.notifications import ExceptionRecord
from shared.db.session import get_db
from shared.schemas.receivables import (
    ExceptionAssignRequest,
    ExceptionCommentOut,
    ExceptionCommentRequest,
    ExceptionEscalateRequest,
    ExceptionOut,
    ExceptionResolveRequest,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/exceptions", tags=["exceptions"])


def _user_names_map(db: Session, company_id: int) -> dict[int, str]:
    users = db.execute(select(User).where(User.company_id == company_id)).scalars().all()
    return {u.id: u.full_name for u in users}


def _to_exception_out(exc: ExceptionRecord, names: dict[int, str]) -> ExceptionOut:
    return ExceptionOut(
        id=exc.id,
        company_id=exc.company_id,
        exception_type=exc.exception_type,
        linked_entity_type=exc.linked_entity_type,
        linked_entity_id=exc.linked_entity_id,
        severity=exc.severity,
        owner_user_id=exc.owner_user_id,
        owner_name=names.get(exc.owner_user_id) if exc.owner_user_id else None,
        status=exc.status,
        details=exc.details,
        resolution_reason=exc.resolution_reason,
        resolution_notes=exc.resolution_notes,
        escalated=exc.escalated,
        escalated_at=exc.escalated_at,
        resolved_by_user_id=exc.resolved_by_user_id,
        resolved_at=exc.resolved_at,
        created_at=exc.created_at,
        updated_at=exc.updated_at,
        comments=[
            ExceptionCommentOut(
                id=c.id,
                exception_id=c.exception_id,
                author_user_id=c.author_user_id,
                author_name=names.get(c.author_user_id) if c.author_user_id else None,
                event_type=c.event_type,
                body=c.body,
                created_at=c.created_at,
            )
            for c in exc.comments
        ],
    )


@router.get("", response_model=list[ExceptionOut])
def list_exceptions_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.EXCEPTIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[ExceptionStatus | None, Query(alias="status")] = None,
    exception_type: ExceptionType | None = None,
    severity: ExceptionSeverity | None = None,
    owner_user_id: int | None = None,
) -> list[ExceptionOut]:
    rows = list_exceptions(
        db,
        company_id=current_user.company_id,
        status=status_filter,
        exception_type=exception_type,
        severity=severity,
        owner_user_id=owner_user_id,
    )
    names = _user_names_map(db, current_user.company_id)
    return [_to_exception_out(exc, names) for exc in rows]


@router.get("/{exception_id}", response_model=ExceptionOut)
def get_exception_endpoint(
    exception_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.EXCEPTIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ExceptionOut:
    try:
        exc = get_exception_detail(
            db, company_id=current_user.company_id, exception_id=exception_id
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    return _to_exception_out(exc, _user_names_map(db, current_user.company_id))


@router.post(
    "/{exception_id}/assign",
    response_model=ExceptionOut,
    dependencies=[Depends(require_csrf)],
)
def assign_exception_endpoint(
    exception_id: int,
    payload: ExceptionAssignRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.EXCEPTIONS_RESOLVE))],
    db: Annotated[Session, Depends(get_db)],
) -> ExceptionOut:
    try:
        exc = assign_exception_owner(
            db,
            company_id=current_user.company_id,
            exception_id=exception_id,
            owner_user_id=payload.owner_user_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    return _to_exception_out(exc, _user_names_map(db, current_user.company_id))


@router.post(
    "/{exception_id}/comments",
    response_model=ExceptionOut,
    dependencies=[Depends(require_csrf)],
)
def add_exception_comment_endpoint(
    exception_id: int,
    payload: ExceptionCommentRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.EXCEPTIONS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ExceptionOut:
    try:
        exc = add_exception_comment(
            db,
            company_id=current_user.company_id,
            exception_id=exception_id,
            body=payload.body,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    return _to_exception_out(exc, _user_names_map(db, current_user.company_id))


@router.post(
    "/{exception_id}/escalate",
    response_model=ExceptionOut,
    dependencies=[Depends(require_csrf)],
)
def escalate_exception_endpoint(
    exception_id: int,
    payload: ExceptionEscalateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.EXCEPTIONS_RESOLVE))],
    db: Annotated[Session, Depends(get_db)],
) -> ExceptionOut:
    try:
        exc = escalate_exception(
            db,
            company_id=current_user.company_id,
            exception_id=exception_id,
            reason=payload.reason,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    return _to_exception_out(exc, _user_names_map(db, current_user.company_id))


@router.post(
    "/{exception_id}/resolve",
    response_model=ExceptionOut,
    dependencies=[Depends(require_csrf)],
)
def resolve_exception_endpoint(
    exception_id: int,
    payload: ExceptionResolveRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.EXCEPTIONS_RESOLVE))],
    db: Annotated[Session, Depends(get_db)],
) -> ExceptionOut:
    try:
        exc = resolve_exception(
            db,
            company_id=current_user.company_id,
            exception_id=exception_id,
            status=payload.status,
            resolution_reason=payload.resolution_reason,
            resolution_notes=payload.resolution_notes,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    return _to_exception_out(exc, _user_names_map(db, current_user.company_id))
