"""Exception Centre service with assignment, comments, escalation, and resolution."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from shared.db.models.core import User
from shared.db.models.enums import ExceptionSeverity, ExceptionStatus, ExceptionType
from shared.db.models.notifications import ExceptionComment, ExceptionRecord
from shared.security.audit import AuditService


def _get_exception(db: Session, *, company_id: int, exception_id: int) -> ExceptionRecord:
    exc = db.execute(
        select(ExceptionRecord)
        .options(selectinload(ExceptionRecord.comments))
        .where(ExceptionRecord.company_id == company_id, ExceptionRecord.id == exception_id)
    ).scalar_one_or_none()
    if exc is None:
        raise ValueError("Exception record not found")
    return exc


def list_exceptions(
    db: Session,
    *,
    company_id: int,
    status: ExceptionStatus | None = None,
    exception_type: ExceptionType | None = None,
    severity: ExceptionSeverity | None = None,
    owner_user_id: int | None = None,
) -> list[ExceptionRecord]:
    stmt = (
        select(ExceptionRecord)
        .options(selectinload(ExceptionRecord.comments))
        .where(ExceptionRecord.company_id == company_id)
    )
    if status is not None:
        stmt = stmt.where(ExceptionRecord.status == status)
    if exception_type is not None:
        stmt = stmt.where(ExceptionRecord.exception_type == exception_type)
    if severity is not None:
        stmt = stmt.where(ExceptionRecord.severity == severity)
    if owner_user_id is not None:
        stmt = stmt.where(ExceptionRecord.owner_user_id == owner_user_id)
    stmt = stmt.order_by(ExceptionRecord.id.desc())
    return list(db.execute(stmt).scalars().all())


def get_exception_detail(
    db: Session, *, company_id: int, exception_id: int
) -> ExceptionRecord:
    return _get_exception(db, company_id=company_id, exception_id=exception_id)


def assign_exception_owner(
    db: Session,
    *,
    company_id: int,
    exception_id: int,
    owner_user_id: int | None,
    actor_user_id: int,
    actor_role: str,
) -> ExceptionRecord:
    exc = _get_exception(db, company_id=company_id, exception_id=exception_id)
    if owner_user_id is not None:
        owner = db.execute(
            select(User).where(User.company_id == company_id, User.id == owner_user_id)
        ).scalar_one_or_none()
        if owner is None:
            raise ValueError("Assignee user not found in this company")
        owner_label = owner.full_name
    else:
        owner_label = "Unassigned"

    prev_owner = exc.owner_user_id
    exc.owner_user_id = owner_user_id
    if exc.status == ExceptionStatus.OPEN and owner_user_id is not None:
        exc.status = ExceptionStatus.IN_PROGRESS

    db.add(
        ExceptionComment(
            company_id=company_id,
            exception_id=exc.id,
            author_user_id=actor_user_id,
            event_type="assigned",
            body=f"Assigned owner to {owner_label}",
        )
    )
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="exception.assigned",
        entity_type="exception",
        entity_id=exc.id,
        before={"owner_user_id": prev_owner},
        after={"owner_user_id": owner_user_id, "status": exc.status.value},
    )
    db.commit()
    return _get_exception(db, company_id=company_id, exception_id=exception_id)


def add_exception_comment(
    db: Session,
    *,
    company_id: int,
    exception_id: int,
    body: str,
    actor_user_id: int,
    actor_role: str,
) -> ExceptionRecord:
    exc = _get_exception(db, company_id=company_id, exception_id=exception_id)
    clean_body = body.strip()
    if not clean_body:
        raise ValueError("Comment body cannot be empty")

    db.add(
        ExceptionComment(
            company_id=company_id,
            exception_id=exc.id,
            author_user_id=actor_user_id,
            event_type="comment",
            body=clean_body,
        )
    )
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="exception.commented",
        entity_type="exception",
        entity_id=exc.id,
        after={"body": clean_body[:200]},
    )
    db.commit()
    return _get_exception(db, company_id=company_id, exception_id=exception_id)


def escalate_exception(
    db: Session,
    *,
    company_id: int,
    exception_id: int,
    reason: str,
    actor_user_id: int,
    actor_role: str,
) -> ExceptionRecord:
    exc = _get_exception(db, company_id=company_id, exception_id=exception_id)
    clean_reason = reason.strip()
    if not clean_reason:
        raise ValueError("Escalation reason is required")

    prev_severity = exc.severity.value
    exc.escalated = True
    exc.escalated_at = datetime.now(UTC)
    if exc.severity in {ExceptionSeverity.LOW, ExceptionSeverity.MEDIUM}:
        exc.severity = ExceptionSeverity.HIGH
    elif exc.severity == ExceptionSeverity.HIGH:
        exc.severity = ExceptionSeverity.CRITICAL

    db.add(
        ExceptionComment(
            company_id=company_id,
            exception_id=exc.id,
            author_user_id=actor_user_id,
            event_type="escalated",
            body=f"Escalated ({prev_severity} -> {exc.severity.value}): {clean_reason}",
        )
    )
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="exception.escalated",
        entity_type="exception",
        entity_id=exc.id,
        before={"severity": prev_severity},
        after={"severity": exc.severity.value, "reason": clean_reason},
    )
    db.commit()
    return _get_exception(db, company_id=company_id, exception_id=exception_id)


def resolve_exception(
    db: Session,
    *,
    company_id: int,
    exception_id: int,
    status: ExceptionStatus,
    resolution_reason: str,
    resolution_notes: str | None,
    actor_user_id: int,
    actor_role: str,
) -> ExceptionRecord:
    if status not in {
        ExceptionStatus.RESOLVED,
        ExceptionStatus.DISMISSED,
        ExceptionStatus.OPEN,
        ExceptionStatus.IN_PROGRESS,
    }:
        raise ValueError("Invalid target exception status")

    exc = _get_exception(db, company_id=company_id, exception_id=exception_id)
    reason_clean = resolution_reason.strip()
    if status in {ExceptionStatus.RESOLVED, ExceptionStatus.DISMISSED} and not reason_clean:
        raise ValueError("Resolution reason is required when closing an exception")

    prev_status = exc.status.value
    exc.status = status
    if status in {ExceptionStatus.RESOLVED, ExceptionStatus.DISMISSED}:
        exc.resolution_reason = reason_clean
        exc.resolution_notes = resolution_notes.strip() if resolution_notes else None
        exc.resolved_by_user_id = actor_user_id
        exc.resolved_at = datetime.now(UTC)
        event_type = "resolved"
        body = f"{status.value.title()} ({reason_clean})" + (
            f": {exc.resolution_notes}" if exc.resolution_notes else ""
        )
    else:
        exc.resolved_at = None
        exc.resolved_by_user_id = None
        event_type = "status_changed"
        body = f"Status updated from {prev_status} to {status.value}" + (
            f": {reason_clean}" if reason_clean else ""
        )

    db.add(
        ExceptionComment(
            company_id=company_id,
            exception_id=exc.id,
            author_user_id=actor_user_id,
            event_type=event_type,
            body=body,
        )
    )
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="exception.status_updated",
        entity_type="exception",
        entity_id=exc.id,
        before={"status": prev_status},
        after={
            "status": exc.status.value,
            "resolution_reason": exc.resolution_reason,
            "resolution_notes": exc.resolution_notes,
        },
    )
    db.commit()
    return _get_exception(db, company_id=company_id, exception_id=exception_id)
