"""Company profile and safety mode endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import SendMode
from shared.db.session import get_db
from shared.schemas.company import (
    CompanyOut,
    SystemSettingOut,
    SystemSettingUpdateRequest,
)
from shared.security.audit import AuditService
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/companies", tags=["companies"])


@router.get("/current", response_model=CompanyOut)
def get_current_company(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> CompanyOut:
    company = db.execute(
        select(Company).where(Company.id == current_user.company_id)
    ).scalar_one()
    return CompanyOut.model_validate(company)


@router.get("/current/settings", response_model=SystemSettingOut)
def get_company_settings(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> SystemSettingOut:
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == current_user.company_id)
    ).scalar_one_or_none()
    if setting is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="System settings not initialized",
        )
    return SystemSettingOut.model_validate(setting)


@router.patch(
    "/current/settings",
    response_model=SystemSettingOut,
    dependencies=[Depends(require_csrf)],
)
def update_company_settings(
    payload: SystemSettingUpdateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> SystemSettingOut:
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == current_user.company_id)
    ).scalar_one_or_none()
    if setting is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="System settings not initialized",
        )

    before = {
        "data_mode": setting.data_mode.value,
        "send_mode": setting.send_mode.value,
        "go_live_approved": setting.go_live_approved,
    }

    if payload.send_mode == SendMode.LIVE and not setting.go_live_approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot set SEND_MODE=live before Owner approves the go-live checklist",
        )

    if payload.data_mode is not None:
        setting.data_mode = payload.data_mode
    if payload.send_mode is not None:
        setting.send_mode = payload.send_mode
    if payload.pilot_allowlist_json is not None:
        setting.pilot_allowlist_json = payload.pilot_allowlist_json

    after = {
        "data_mode": setting.data_mode.value,
        "send_mode": setting.send_mode.value,
        "go_live_approved": setting.go_live_approved,
    }
    AuditService.record_event(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="settings.updated",
        entity_type="system_setting",
        entity_id=setting.id,
        before=before,
        after=after,
    )
    db.commit()
    db.refresh(setting)
    return SystemSettingOut.model_validate(setting)
