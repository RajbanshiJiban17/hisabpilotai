"""Company-scoped user management routes with strict RBAC and forced-logout enforcement."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from shared.db.models.core import RefreshToken, User
from shared.db.session import get_db
from shared.schemas.users import UserCreateRequest, UserOut, UserUpdateRequest
from shared.security.audit import AuditService
from shared.security.passwords import hash_password
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.get("", response_model=list[UserOut])
def list_users(
    current_user: Annotated[User, Depends(require_permission(Permission.USERS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> list[UserOut]:
    users = (
        db.execute(
            select(User)
            .where(User.company_id == current_user.company_id)
            .order_by(User.id.asc())
        )
        .scalars()
        .all()
    )
    return [UserOut.model_validate(u) for u in users]


@router.post(
    "",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_user(
    payload: UserCreateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.USERS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> UserOut:
    existing = db.execute(
        select(User).where(
            User.company_id == current_user.company_id,
            User.email == payload.email.lower(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists in this company",
        )

    new_user = User(
        company_id=current_user.company_id,
        email=payload.email.lower(),
        full_name=payload.full_name,
        role=payload.role,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(new_user)
    db.flush()

    AuditService.record_event(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="user.created",
        entity_type="user",
        entity_id=new_user.id,
        after={"role": new_user.role.value, "is_active": new_user.is_active},
    )
    db.commit()
    db.refresh(new_user)
    return UserOut.model_validate(new_user)


@router.patch(
    "/{user_id}",
    response_model=UserOut,
    dependencies=[Depends(require_csrf)],
)
def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.USERS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> UserOut:
    target = db.execute(
        select(User).where(
            User.id == user_id,
            User.company_id == current_user.company_id,
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    before = {
        "full_name": target.full_name,
        "role": target.role.value,
        "is_active": target.is_active,
    }

    force_logout = False
    if payload.full_name is not None:
        target.full_name = payload.full_name
    if payload.role is not None and payload.role != target.role:
        target.role = payload.role
        force_logout = True
    if payload.is_active is not None and payload.is_active != target.is_active:
        if target.id == current_user.id and not payload.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot deactivate your own account",
            )
        target.is_active = payload.is_active
        if not payload.is_active:
            force_logout = True

    if force_logout:
        target.token_version += 1
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.company_id == current_user.company_id,
                RefreshToken.user_id == target.id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )

    after = {
        "full_name": target.full_name,
        "role": target.role.value,
        "is_active": target.is_active,
        "force_logout": force_logout,
    }
    AuditService.record_event(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="user.updated",
        entity_type="user",
        entity_id=target.id,
        before=before,
        after=after,
    )
    db.commit()
    db.refresh(target)
    return UserOut.model_validate(target)


@router.post(
    "/{user_id}/unlock",
    response_model=UserOut,
    dependencies=[Depends(require_csrf)],
)
def unlock_user(
    user_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.USERS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> UserOut:
    target = db.execute(
        select(User).where(
            User.id == user_id,
            User.company_id == current_user.company_id,
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    target.failed_login_attempts = 0
    target.locked_until = None
    AuditService.record_event(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="user.unlocked",
        entity_type="user",
        entity_id=target.id,
    )
    db.commit()
    db.refresh(target)
    return UserOut.model_validate(target)
