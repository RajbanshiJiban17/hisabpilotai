"""Company profile and safety mode endpoints."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.messaging.adapters import summarize_provider_credentials
from shared.config import get_settings
from shared.db.models.core import Company, SystemJob, SystemSetting, User
from shared.db.models.enums import LanguageCode, SendMode
from shared.db.models.notifications import MessageTemplate, Policy
from shared.db.models.receivables import ImportJob, PartyContact
from shared.db.session import get_db
from shared.schemas.company import (
    CompanyOut,
    SystemSettingOut,
    SystemSettingUpdateRequest,
)
from shared.schemas.day6 import SystemJobOut
from shared.schemas.day8 import (
    AdminOverviewResponse,
    BackupFileOut,
    GoLiveChecklistItemOut,
    GoLiveDecisionRequest,
)
from shared.schemas.messaging import ProviderConfigOut
from shared.security.audit import AuditService
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/companies", tags=["companies"])


@router.get("/current", response_model=CompanyOut)
def get_current_company(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> CompanyOut:
    company = db.execute(select(Company).where(Company.id == current_user.company_id)).scalar_one()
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


def _mask_key_id(raw: str | None) -> str | None:
    if not raw:
        return None
    if len(raw) <= 6:
        return "****"
    return f"{raw[:3]}****{raw[-3:]}"


def _list_backups() -> tuple[str, list[BackupFileOut]]:
    backup_dir = Path(os.environ.get("BACKUP_DIR", "./backups"))
    files: list[BackupFileOut] = []
    if backup_dir.is_dir():
        for entry in sorted(
            backup_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            if entry.is_file() and not entry.name.startswith("."):
                st = entry.stat()
                files.append(
                    BackupFileOut(
                        filename=entry.name,
                        size_bytes=st.st_size,
                        modified_at=datetime.fromtimestamp(st.st_mtime, tz=UTC),
                    )
                )
                if len(files) >= 20:
                    break
    return str(backup_dir), files


def _build_go_live_checklist(
    db: Session,
    *,
    company_id: int,
    setting: SystemSetting,
) -> list[GoLiveChecklistItemOut]:
    import_cnt = db.execute(
        select(func.count(ImportJob.id)).where(ImportJob.company_id == company_id)
    ).scalar_one()
    policy_cnt = db.execute(
        select(func.count(Policy.id)).where(
            Policy.company_id == company_id, Policy.is_active.is_(True)
        )
    ).scalar_one()
    tpl_langs = set(
        db.execute(
            select(MessageTemplate.language).where(
                MessageTemplate.company_id == company_id,
                MessageTemplate.is_approved.is_(True),
            )
        )
        .scalars()
        .all()
    )
    contact_cnt = db.execute(
        select(func.count(PartyContact.id)).where(PartyContact.company_id == company_id)
    ).scalar_one()

    return [
        GoLiveChecklistItemOut(
            key="import_verified",
            label="At least one BUSY dataset imported & validated",
            passed=int(import_cnt) > 0,
            detail=f"{import_cnt} import job(s) recorded",
        ),
        GoLiveChecklistItemOut(
            key="policy_active",
            label="Active reminder policy configured with quiet hours",
            passed=int(policy_cnt) > 0,
            detail=f"{policy_cnt} active policy version(s)",
        ),
        GoLiveChecklistItemOut(
            key="templates_bilingual",
            label="Approved English & Nepali templates active",
            passed=LanguageCode.EN in tpl_langs and LanguageCode.NE in tpl_langs,
            detail="EN + NE templates verified"
            if (LanguageCode.EN in tpl_langs and LanguageCode.NE in tpl_langs)
            else "Missing EN or NE approved template",
        ),
        GoLiveChecklistItemOut(
            key="contacts_present",
            label="Customer contacts separated and validated",
            passed=int(contact_cnt) > 0,
            detail=f"{contact_cnt} contact record(s)",
        ),
        GoLiveChecklistItemOut(
            key="fresh_sync",
            label="Data freshness within configured stale window",
            passed=not setting.is_data_stale,
            detail=(
                "Data is fresh"
                if not setting.is_data_stale
                else "Stale-data guard currently active"
            ),
            required=False,
        ),
        GoLiveChecklistItemOut(
            key="owner_signoff",
            label="Owner explicit Go-Live sign-off recorded",
            passed=setting.go_live_approved,
            detail=f"Approved at {setting.go_live_approved_at.isoformat()}"
            if setting.go_live_approved and setting.go_live_approved_at
            else "Pending Owner approval",
        ),
    ]


@router.get("/current/admin-overview", response_model=AdminOverviewResponse)
def get_admin_overview(
    current_user: Annotated[User, Depends(require_permission(Permission.SETTINGS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> AdminOverviewResponse:
    """Return company modes, masked provider credentials, backup status, & Go-Live checklist."""
    cid = current_user.company_id
    company = db.execute(select(Company).where(Company.id == cid)).scalar_one()
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == cid)
    ).scalar_one_or_none()
    if setting is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="System settings not initialized"
        )

    app_cfg = get_settings()
    providers = summarize_provider_credentials(db, company_id=cid)
    jobs = (
        db.execute(
            select(SystemJob)
            .where(SystemJob.company_id == cid)
            .order_by(SystemJob.id.desc())
            .limit(15)
        )
        .scalars()
        .all()
    )
    backup_dir, backups = _list_backups()
    checklist = _build_go_live_checklist(db, company_id=cid, setting=setting)

    return AdminOverviewResponse(
        company=CompanyOut.model_validate(company),
        settings=SystemSettingOut.model_validate(setting),
        masked_providers=[ProviderConfigOut.model_validate(p) for p in providers],
        sync_agent_key_id=_mask_key_id(setting.sync_agent_key_id),
        sync_agent_secret_masked="****configured"
        if setting.sync_agent_hmac_secret_enc
        else "not_configured",
        ai_provider_configured=bool(app_cfg.ai_api_key),
        backup_dir=backup_dir,
        backups=backups,
        recent_jobs=[SystemJobOut.model_validate(j) for j in jobs],
        checklist=checklist,
    )


@router.post(
    "/current/go-live",
    response_model=SystemSettingOut,
    dependencies=[Depends(require_csrf)],
)
def decide_go_live_checklist(
    payload: GoLiveDecisionRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.GO_LIVE_APPROVE))],
    db: Annotated[Session, Depends(get_db)],
) -> SystemSettingOut:
    """Approve or revoke Owner Go-Live checklist sign-off with tamper-evident audit entry."""
    cid = current_user.company_id
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == cid)
    ).scalar_one_or_none()
    if setting is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="System settings not initialized"
        )

    checklist = _build_go_live_checklist(db, company_id=cid, setting=setting)
    missing_required = [
        c.label
        for c in checklist
        if c.required and c.key != "owner_signoff" and not c.passed
    ]
    if payload.approve and missing_required:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot approve Go-Live while required checks fail: "
                f"{', '.join(missing_required)}"
            ),
        )

    before = {
        "go_live_approved": setting.go_live_approved,
        "send_mode": setting.send_mode.value,
    }
    now = datetime.now(UTC)
    setting.go_live_approved = payload.approve
    setting.go_live_approved_by = current_user.id if payload.approve else None
    setting.go_live_approved_at = now if payload.approve else None
    setting.go_live_checklist_json = {
        "items": [{"key": c.key, "passed": c.passed, "detail": c.detail} for c in checklist],
        "notes": payload.notes,
        "decided_at": now.isoformat(),
    }
    if not payload.approve and setting.send_mode == SendMode.LIVE:
        setting.send_mode = SendMode.SANDBOX

    AuditService.record_event(
        db,
        company_id=cid,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="settings.go_live_approved" if payload.approve else "settings.go_live_revoked",
        entity_type="system_setting",
        entity_id=setting.id,
        before=before,
        after={
            "go_live_approved": setting.go_live_approved,
            "send_mode": setting.send_mode.value,
        },
    )
    db.commit()
    db.refresh(setting)
    return SystemSettingOut.model_validate(setting)
