"""Approval Centre endpoints: list, assign, approve/edit/reject/defer, and escalate."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.approvals.service import (
    assign_approval_task,
    decide_approval_task,
    escalate_overdue_approvals,
    list_approval_tasks,
)
from shared.db.models.core import User
from shared.db.models.enums import ApprovalDecision
from shared.db.session import get_db
from shared.schemas.day6 import (
    ApprovalAssignRequest,
    ApprovalDecisionRequest,
    ApprovalEscalateResponse,
    ApprovalTaskOut,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalTaskOut])
def get_approval_tasks(
    current_user: Annotated[User, Depends(require_permission(Permission.APPROVALS_READ))],
    db: Annotated[Session, Depends(get_db)],
    decision: ApprovalDecision | None = None,
    assigned_to_user_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[ApprovalTaskOut]:
    return list_approval_tasks(
        db,
        company_id=current_user.company_id,
        decision=decision,
        assigned_to_user_id=assigned_to_user_id,
        limit=limit,
    )


@router.post(
    "/{task_id}/assign",
    response_model=ApprovalTaskOut,
    dependencies=[Depends(require_csrf)],
)
def assign_task_endpoint(
    task_id: int,
    payload: ApprovalAssignRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.APPROVALS_DECIDE))],
    db: Annotated[Session, Depends(get_db)],
) -> ApprovalTaskOut:
    try:
        return assign_approval_task(
            db,
            company_id=current_user.company_id,
            task_id=task_id,
            assigned_to_user_id=payload.assigned_to_user_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err


@router.post(
    "/{task_id}/decide",
    response_model=ApprovalTaskOut,
    dependencies=[Depends(require_csrf)],
)
def decide_task_endpoint(
    task_id: int,
    payload: ApprovalDecisionRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.APPROVALS_DECIDE))],
    db: Annotated[Session, Depends(get_db)],
) -> ApprovalTaskOut:
    try:
        return decide_approval_task(
            db,
            company_id=current_user.company_id,
            task_id=task_id,
            action=payload.action,
            edited_content=payload.edited_content,
            comments=payload.comments,
            deferred_until=payload.deferred_until,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err


@router.post(
    "/escalate",
    response_model=ApprovalEscalateResponse,
    dependencies=[Depends(require_csrf)],
)
def escalate_approvals_endpoint(
    current_user: Annotated[User, Depends(require_permission(Permission.APPROVALS_DECIDE))],
    db: Annotated[Session, Depends(get_db)],
) -> ApprovalEscalateResponse:
    count = escalate_overdue_approvals(db, company_id=current_user.company_id)
    return ApprovalEscalateResponse(company_id=current_user.company_id, escalated_count=count)
