"""Approval Centre service: assignment, approve/edit/reject/defer, history & escalation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.db.models.core import User
from shared.db.models.enums import (
    ApprovalDecision,
    ExceptionSeverity,
    ExceptionStatus,
    ExceptionType,
    NotificationStatus,
)
from shared.db.models.notifications import ApprovalTask, ExceptionRecord, Notification
from shared.db.models.receivables import Party
from shared.schemas.day6 import ApprovalTaskOut, PriorReminderHistoryItem
from shared.security.audit import AuditService
from shared.security.rbac import Permission, role_has_permission


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _serialize_approval_task(
    db: Session,
    *,
    task: ApprovalTask,
    notif: Notification,
    party: Party,
    user_names: dict[int, str],
    now_utc: datetime,
) -> ApprovalTaskOut:
    history_rows = list(
        db.execute(
            select(Notification)
            .where(
                Notification.company_id == task.company_id,
                Notification.party_id == party.id,
                Notification.id != notif.id,
            )
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(5)
        )
        .scalars()
        .all()
    )
    exp = _as_utc(task.expires_at)
    is_expired = task.decision == ApprovalDecision.PENDING and exp is not None and now_utc >= exp
    return ApprovalTaskOut(
        id=task.id,
        company_id=task.company_id,
        notification_id=task.notification_id,
        trigger_reason=task.trigger_reason,
        assigned_to_user_id=task.assigned_to_user_id,
        assigned_to_name=(
            user_names.get(task.assigned_to_user_id) if task.assigned_to_user_id else None
        ),
        decided_by_user_id=task.decided_by_user_id,
        decided_by_name=(
            user_names.get(task.decided_by_user_id) if task.decided_by_user_id else None
        ),
        decision=task.decision,
        edited_content=task.edited_content,
        comments=task.comments,
        deferred_until=task.deferred_until,
        decided_at=task.decided_at,
        expires_at=task.expires_at,
        escalated=task.escalated,
        escalated_at=task.escalated_at,
        is_expired=is_expired,
        created_at=task.created_at,
        party_id=party.id,
        party_name=party.display_name,
        party_code=party.busy_party_code,
        invoice_refs=list(notif.invoice_refs_json),
        amount_npr=notif.amount_npr_snapshot,
        due_date=notif.due_date_snapshot,
        channel=notif.channel,
        stage=notif.stage,
        language=notif.language,
        subject_snapshot=notif.subject_snapshot,
        proposed_content=task.edited_content or notif.content_snapshot,
        notification_status=notif.status,
        prior_history=[
            PriorReminderHistoryItem(
                notification_id=h.id,
                stage=h.stage,
                channel=h.channel,
                status=h.status,
                amount_npr=h.amount_npr_snapshot,
                sent_at=h.sent_at,
                created_at=h.created_at,
            )
            for h in history_rows
        ],
    )


def list_approval_tasks(
    db: Session,
    *,
    company_id: int,
    decision: ApprovalDecision | None = None,
    assigned_to_user_id: int | None = None,
    limit: int = 100,
) -> list[ApprovalTaskOut]:
    """List approval tasks with verified notification context and prior reminder history."""
    stmt = (
        select(ApprovalTask, Notification, Party)
        .join(Notification, Notification.id == ApprovalTask.notification_id)
        .join(Party, Party.id == Notification.party_id)
        .where(ApprovalTask.company_id == company_id)
    )
    if decision is not None:
        stmt = stmt.where(ApprovalTask.decision == decision)
    if assigned_to_user_id is not None:
        stmt = stmt.where(ApprovalTask.assigned_to_user_id == assigned_to_user_id)

    rows = db.execute(
        stmt.order_by(ApprovalTask.created_at.desc(), ApprovalTask.id.desc()).limit(limit)
    ).all()
    if not rows:
        return []

    users = list(db.execute(select(User).where(User.company_id == company_id)).scalars().all())
    user_names = {u.id: u.full_name for u in users}
    now = datetime.now(UTC)
    return [
        _serialize_approval_task(
            db,
            task=t,
            notif=n,
            party=p,
            user_names=user_names,
            now_utc=now,
        )
        for t, n, p in rows
    ]


def assign_approval_task(
    db: Session,
    *,
    company_id: int,
    task_id: int,
    assigned_to_user_id: int,
    actor_user_id: int,
    actor_role: str,
) -> ApprovalTaskOut:
    """Assign an approval task to an active user in the same company who can approve."""
    task = db.execute(
        select(ApprovalTask).where(
            ApprovalTask.id == task_id,
            ApprovalTask.company_id == company_id,
        )
    ).scalar_one_or_none()
    if task is None:
        raise ValueError("Approval task not found")

    assignee = db.execute(
        select(User).where(
            User.id == assigned_to_user_id,
            User.company_id == company_id,
            User.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if assignee is None or not role_has_permission(assignee.role, Permission.APPROVALS_DECIDE):
        raise ValueError("Assignee must be an active user authorized to decide approvals")

    before = {"assigned_to_user_id": task.assigned_to_user_id}
    task.assigned_to_user_id = assignee.id
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="approval.assigned",
        entity_type="approval_task",
        entity_id=task.id,
        before=before,
        after={"assigned_to_user_id": assignee.id},
    )
    db.commit()
    db.refresh(task)
    notif = db.execute(
        select(Notification).where(Notification.id == task.notification_id)
    ).scalar_one()
    party = db.execute(select(Party).where(Party.id == notif.party_id)).scalar_one()
    users = {
        u.id: u.full_name
        for u in db.execute(select(User).where(User.company_id == company_id)).scalars().all()
    }
    return _serialize_approval_task(
        db, task=task, notif=notif, party=party, user_names=users, now_utc=datetime.now(UTC)
    )


def decide_approval_task(
    db: Session,
    *,
    company_id: int,
    task_id: int,
    action: str,
    edited_content: str | None,
    comments: str | None,
    deferred_until: datetime | None,
    actor_user_id: int,
    actor_role: str,
    now_utc: datetime | None = None,
) -> ApprovalTaskOut:
    """Approve, edit+approve, reject, or defer an approval task with full audit trail."""
    now = _as_utc(now_utc) or datetime.now(UTC)
    task = db.execute(
        select(ApprovalTask).where(
            ApprovalTask.id == task_id,
            ApprovalTask.company_id == company_id,
        )
    ).scalar_one_or_none()
    if task is None:
        raise ValueError("Approval task not found")
    if task.decision not in {ApprovalDecision.PENDING, ApprovalDecision.DEFERRED}:
        raise ValueError(f"Approval task already finalized as '{task.decision.value}'")

    notif = db.execute(
        select(Notification).where(
            Notification.id == task.notification_id,
            Notification.company_id == company_id,
        )
    ).scalar_one()
    party = db.execute(select(Party).where(Party.id == notif.party_id)).scalar_one()

    before = {
        "decision": task.decision.value,
        "notification_status": notif.status.value,
        "content_snapshot": notif.content_snapshot,
    }
    clean_comment = comments.strip() if comments and comments.strip() else None

    if action == "approve":
        task.decision = ApprovalDecision.APPROVED
        notif.status = NotificationStatus.APPROVED
        if _as_utc(notif.scheduled_at) is None or (_as_utc(notif.scheduled_at) or now) > now:
            notif.scheduled_at = now
    elif action == "edit_approve":
        clean_edit = edited_content.strip() if edited_content else ""
        if len(clean_edit) < 15:
            raise ValueError("Edited reminder message must be at least 15 characters")
        task.decision = ApprovalDecision.EDITED_APPROVED
        task.edited_content = clean_edit
        notif.content_snapshot = clean_edit
        notif.status = NotificationStatus.APPROVED
        notif.scheduled_at = now
    elif action == "reject":
        if not clean_comment:
            raise ValueError("Rejection requires a comment/reason")
        task.decision = ApprovalDecision.REJECTED
        notif.status = NotificationStatus.CANCELLED
        notif.failure_reason = f"Approval rejected: {clean_comment}"[:480]
    elif action == "defer":
        defer_dt = _as_utc(deferred_until) or (now + timedelta(hours=24))
        if defer_dt <= now:
            raise ValueError("deferred_until must be in the future")
        task.decision = ApprovalDecision.DEFERRED
        task.deferred_until = defer_dt
        notif.status = NotificationStatus.APPROVED
        notif.scheduled_at = defer_dt
    else:
        raise ValueError(f"Unsupported approval action '{action}'")

    task.decided_by_user_id = actor_user_id
    task.decided_at = now
    task.comments = clean_comment

    # Resolve any escalation exception created for this overdue approval once finalized
    if action in {"approve", "edit_approve", "reject"}:
        open_exc = list(
            db.execute(
                select(ExceptionRecord).where(
                    ExceptionRecord.company_id == company_id,
                    ExceptionRecord.exception_type == ExceptionType.HIGH_VALUE_APPROVAL,
                    ExceptionRecord.linked_entity_type == "approval_task",
                    ExceptionRecord.linked_entity_id == str(task.id),
                    ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
                )
            )
            .scalars()
            .all()
        )
        for exc in open_exc:
            exc.status = ExceptionStatus.RESOLVED
            exc.resolution_reason = f"approval_{action}"
            exc.resolution_notes = clean_comment or f"Approval {action}"
            exc.resolved_by_user_id = actor_user_id
            exc.resolved_at = now

    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=f"approval.{action}",
        entity_type="approval_task",
        entity_id=task.id,
        before=before,
        after={
            "decision": task.decision.value,
            "notification_status": notif.status.value,
            "comments": clean_comment,
            "deferred_until": task.deferred_until.isoformat() if task.deferred_until else None,
            "edited": action == "edit_approve",
        },
    )
    db.commit()
    db.refresh(task)
    db.refresh(notif)
    users = {
        u.id: u.full_name
        for u in db.execute(select(User).where(User.company_id == company_id)).scalars().all()
    }
    return _serialize_approval_task(
        db, task=task, notif=notif, party=party, user_names=users, now_utc=now
    )


def escalate_overdue_approvals(
    db: Session,
    *,
    company_id: int,
    now_utc: datetime | None = None,
) -> int:
    """Flag & escalate pending approval tasks that exceeded their expiry deadline."""
    now = _as_utc(now_utc) or datetime.now(UTC)
    pending = list(
        db.execute(
            select(ApprovalTask).where(
                ApprovalTask.company_id == company_id,
                ApprovalTask.decision == ApprovalDecision.PENDING,
                ApprovalTask.escalated.is_(False),
                ApprovalTask.expires_at.is_not(None),
                ApprovalTask.expires_at <= now,
            )
        )
        .scalars()
        .all()
    )
    escalated_count = 0
    for task in pending:
        task.escalated = True
        task.escalated_at = now
        existing_exc = db.execute(
            select(ExceptionRecord).where(
                ExceptionRecord.company_id == company_id,
                ExceptionRecord.exception_type == ExceptionType.HIGH_VALUE_APPROVAL,
                ExceptionRecord.linked_entity_type == "approval_task",
                ExceptionRecord.linked_entity_id == str(task.id),
                ExceptionRecord.status.in_([ExceptionStatus.OPEN, ExceptionStatus.IN_PROGRESS]),
            )
        ).scalar_one_or_none()
        if existing_exc is None:
            db.add(
                ExceptionRecord(
                    company_id=company_id,
                    exception_type=ExceptionType.HIGH_VALUE_APPROVAL,
                    linked_entity_type="approval_task",
                    linked_entity_id=str(task.id),
                    severity=ExceptionSeverity.HIGH,
                    status=ExceptionStatus.OPEN,
                    details=(
                        f"Approval task #{task.id} expired without decision "
                        f"(reason: {task.trigger_reason})"
                    ),
                    escalated=True,
                    escalated_at=now,
                )
            )
        AuditService.record_event(
            db,
            company_id=company_id,
            actor_user_id=None,
            actor_role="system",
            action="approval.escalated",
            entity_type="approval_task",
            entity_id=task.id,
            after={"escalated": True, "trigger_reason": task.trigger_reason},
        )
        escalated_count += 1
    db.commit()
    return escalated_count
