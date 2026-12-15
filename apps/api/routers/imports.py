"""Import pipeline, mapping manager, freshness check, and HMAC sync-agent endpoints."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from apps.api.deps import require_csrf, require_permission, verify_sync_agent
from services.imports.freshness import refresh_company_freshness
from services.imports.mappings import (
    ASSUMED_DEFAULT_MAPPINGS,
    activate_mapping_version,
    create_mapping_version,
    get_active_mapping,
    preview_mapping_validation,
)
from services.imports.processor import process_import_job, register_import_upload
from services.imports.security import (
    MAX_IMPORT_BYTES,
    ImportSecurityError,
    validate_and_store_upload,
)
from shared.db.models.core import SystemSetting, User
from shared.db.models.enums import DatasetType
from shared.db.models.receivables import ColumnMapping, ImportJob
from shared.db.session import get_db
from shared.schemas.imports import (
    AgentHeartbeatRequest,
    AgentHeartbeatResponse,
    ColumnMappingCreateRequest,
    ColumnMappingOut,
    FreshnessStatusOut,
    ImportJobDetailOut,
    ImportJobOut,
    ImportUploadResponse,
    MappingPreviewIssueOut,
    MappingPreviewOut,
)
from shared.security.audit import AuditService
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/imports", tags=["imports"])


def _upload_dir() -> Path:
    return Path(os.environ.get("IMPORT_UPLOAD_DIR", "./exports/incoming"))


async def _read_upload_bounded(file: UploadFile, max_bytes: int = MAX_IMPORT_BYTES) -> bytes:
    """Stream UploadFile in 1 MiB chunks so oversized payloads abort before OOM."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Uploaded file exceeds {max_bytes // (1024 * 1024)} MB limit",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/freshness", response_model=FreshnessStatusOut)
def get_import_freshness(
    current_user: Annotated[User, Depends(require_permission(Permission.IMPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> FreshnessStatusOut:
    status_obj = refresh_company_freshness(db, company_id=current_user.company_id)
    db.commit()
    return FreshnessStatusOut(
        company_id=status_obj.company_id,
        is_stale=status_obj.is_stale,
        reason=status_obj.reason,
        timezone=status_obj.timezone,
        expected_sync_time=status_obj.expected_sync_time,
        stale_after_hours=status_obj.stale_after_hours,
        last_successful_import_at=status_obj.last_successful_import_at,
        last_agent_heartbeat_at=status_obj.last_agent_heartbeat_at,
        next_scheduled_sync_at=status_obj.next_scheduled_sync_at,
        hours_since_last_sync=status_obj.hours_since_last_sync,
    )


@router.get("/mappings", response_model=list[ColumnMappingOut])
def list_column_mappings(
    current_user: Annotated[User, Depends(require_permission(Permission.IMPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    dataset_type: DatasetType | None = None,
) -> list[ColumnMappingOut]:
    # Ensure defaults exist for every dataset if company has none yet
    for dt in DatasetType:
        get_active_mapping(db, company_id=current_user.company_id, dataset_type=dt)
    db.commit()

    stmt = select(ColumnMapping).where(ColumnMapping.company_id == current_user.company_id)
    if dataset_type is not None:
        stmt = stmt.where(ColumnMapping.dataset_type == dataset_type)
    stmt = stmt.order_by(ColumnMapping.dataset_type.asc(), ColumnMapping.version.desc())
    rows = db.execute(stmt).scalars().all()
    return [ColumnMappingOut.model_validate(r) for r in rows]


@router.post(
    "/mappings",
    response_model=ColumnMappingOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_column_mapping(
    payload: ColumnMappingCreateRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.MAPPINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> ColumnMappingOut:
    try:
        created = create_mapping_version(
            db,
            company_id=current_user.company_id,
            dataset_type=payload.dataset_type,
            mapping_json=payload.mapping_json,
            notes=payload.notes,
            activate=payload.activate,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ColumnMappingOut.model_validate(created)


@router.post(
    "/mappings/{mapping_id}/activate",
    response_model=ColumnMappingOut,
    dependencies=[Depends(require_csrf)],
)
def activate_column_mapping(
    mapping_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.MAPPINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> ColumnMappingOut:
    activated = activate_mapping_version(
        db,
        company_id=current_user.company_id,
        mapping_id=mapping_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
    )
    if activated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")
    return ColumnMappingOut.model_validate(activated)


@router.post(
    "/mappings/preview",
    response_model=MappingPreviewOut,
    dependencies=[Depends(require_csrf)],
)
async def preview_column_mapping(
    current_user: Annotated[User, Depends(require_permission(Permission.MAPPINGS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
    dataset_type: Annotated[DatasetType, Form()],
    file: Annotated[UploadFile, File()],
    mapping_json: Annotated[str | None, Form()] = None,
) -> MappingPreviewOut:
    content = await _read_upload_bounded(file)
    filename = file.filename or "preview.csv"

    if mapping_json:
        try:
            parsed_map = json.loads(mapping_json)
            if not isinstance(parsed_map, dict):
                raise ValueError("mapping_json must be a JSON object")
            mapping_dict = {str(k): str(v) for k, v in parsed_map.items()}
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid mapping_json: {exc}"
            ) from exc
    else:
        active = get_active_mapping(
            db, company_id=current_user.company_id, dataset_type=dataset_type
        )
        mapping_dict = active.mapping_json or dict(ASSUMED_DEFAULT_MAPPINGS[dataset_type])

    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            _, _, stored = validate_and_store_upload(
                company_id=current_user.company_id,
                filename=filename,
                content=content,
                storage_dir=Path(tmp_dir),
            )
        except ImportSecurityError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        preview = preview_mapping_validation(
            file_path=stored,
            dataset_type=dataset_type,
            mapping_json=mapping_dict,
        )

    return MappingPreviewOut(
        valid=preview.valid,
        detected_headers=preview.detected_headers,
        missing_columns=preview.missing_columns,
        sample_rows_checked=preview.sample_rows_checked,
        sample_valid_count=preview.sample_valid_count,
        sample_issues=[
            MappingPreviewIssueOut(
                row_number=iss.row_number,
                issue_code=iss.issue_code,
                details=iss.details,
            )
            for iss in preview.sample_issues
        ],
    )


@router.get("", response_model=list[ImportJobOut])
def list_import_jobs(
    current_user: Annotated[User, Depends(require_permission(Permission.IMPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10_000_000),
) -> list[ImportJobOut]:
    jobs = (
        db.execute(
            select(ImportJob)
            .where(ImportJob.company_id == current_user.company_id)
            .order_by(ImportJob.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return [ImportJobOut.model_validate(j) for j in jobs]


@router.post(
    "/upload",
    response_model=ImportUploadResponse,
    dependencies=[Depends(require_csrf)],
)
async def upload_import_file(
    current_user: Annotated[User, Depends(require_permission(Permission.IMPORTS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
    dataset_type: Annotated[DatasetType, Form()],
    file: Annotated[UploadFile, File()],
    auto_process: Annotated[bool, Form()] = True,
) -> ImportUploadResponse:
    content = await _read_upload_bounded(file)
    filename = file.filename or "export.csv"
    try:
        reg = register_import_upload(
            db,
            company_id=current_user.company_id,
            filename=filename,
            content=content,
            dataset_type=dataset_type,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
            upload_dir=_upload_dir(),
        )
    except ImportSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{exc.code}: {exc}",
        ) from exc

    job = reg.job
    if auto_process and not reg.duplicate_detected:
        job = process_import_job(
            db,
            company_id=current_user.company_id,
            job_id=job.id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )

    return ImportUploadResponse(
        job=ImportJobOut.model_validate(job),
        duplicate_detected=reg.duplicate_detected,
    )


@router.post(
    "/{job_id}/process",
    response_model=ImportJobOut,
    dependencies=[Depends(require_csrf)],
)
def trigger_process_import(
    job_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.IMPORTS_MANAGE))],
    db: Annotated[Session, Depends(get_db)],
) -> ImportJobOut:
    try:
        job = process_import_job(
            db,
            company_id=current_user.company_id,
            job_id=job_id,
            actor_user_id=current_user.id,
            actor_role=current_user.role.value,
        )
    except ImportSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ImportJobOut.model_validate(job)


@router.get("/{job_id}", response_model=ImportJobDetailOut)
def get_import_job_detail(
    job_id: int,
    current_user: Annotated[User, Depends(require_permission(Permission.IMPORTS_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ImportJobDetailOut:
    job = db.execute(
        select(ImportJob)
        .options(selectinload(ImportJob.issues))
        .where(ImportJob.id == job_id, ImportJob.company_id == current_user.company_id)
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import job not found")
    return ImportJobDetailOut.model_validate(job)


@router.post("/agent/heartbeat", response_model=AgentHeartbeatResponse)
def agent_heartbeat(
    payload: AgentHeartbeatRequest,
    agent_setting: Annotated[SystemSetting, Depends(verify_sync_agent)],
    db: Annotated[Session, Depends(get_db)],
) -> AgentHeartbeatResponse:
    now = datetime.now(UTC)
    agent_setting.last_agent_heartbeat_at = now
    freshness = refresh_company_freshness(db, company_id=agent_setting.company_id, now_utc=now)
    AuditService.record_event(
        db,
        company_id=agent_setting.company_id,
        actor_user_id=None,
        actor_role="sync_agent",
        action="agent.heartbeat",
        entity_type="system_setting",
        entity_id=agent_setting.id,
        after={
            "agent_version": payload.agent_version,
            "watched_dir_ok": payload.watched_dir_ok,
            "pending_files_count": payload.pending_files_count,
        },
    )
    db.commit()
    return AgentHeartbeatResponse(
        ok=True,
        company_id=agent_setting.company_id,
        server_time_utc=now,
        is_data_stale=freshness.is_stale,
    )


@router.post("/agent/upload", response_model=ImportUploadResponse)
async def agent_upload_export(
    agent_setting: Annotated[SystemSetting, Depends(verify_sync_agent)],
    db: Annotated[Session, Depends(get_db)],
    dataset_type: Annotated[DatasetType, Form()],
    file: Annotated[UploadFile, File()],
) -> ImportUploadResponse:
    content = await _read_upload_bounded(file)
    filename = file.filename or "agent_export.csv"
    try:
        reg = register_import_upload(
            db,
            company_id=agent_setting.company_id,
            filename=filename,
            content=content,
            dataset_type=dataset_type,
            actor_user_id=None,
            actor_role="sync_agent",
            upload_dir=_upload_dir(),
        )
    except ImportSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"{exc.code}: {exc}"
        ) from exc

    job = reg.job
    if not reg.duplicate_detected:
        job = process_import_job(
            db,
            company_id=agent_setting.company_id,
            job_id=job.id,
            actor_user_id=None,
            actor_role="sync_agent",
        )

    return ImportUploadResponse(
        job=ImportJobOut.model_validate(job),
        duplicate_detected=reg.duplicate_detected,
    )
