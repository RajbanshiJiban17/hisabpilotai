"""Pydantic v2 schemas for BUSY imports, mappings, freshness, and sync agent."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from shared.db.models.enums import DatasetType, ImportStatus, IssueResolutionStatus
from shared.schemas.common import APIModel


class ImportRowIssueOut(APIModel):
    id: int
    import_job_id: int
    row_number: int
    issue_code: str
    details: str
    raw_row_json: dict[str, Any] | None
    resolution_status: IssueResolutionStatus
    created_at: datetime


class ImportJobOut(APIModel):
    id: int
    company_id: int
    source_file: str
    file_checksum: str
    dataset_type: DatasetType
    mapping_version: int
    total_rows: int
    accepted_rows: int
    rejected_rows: int
    quarantined_rows: int
    status: ImportStatus
    error_summary: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ImportJobDetailOut(ImportJobOut):
    issues: list[ImportRowIssueOut]


class ImportUploadResponse(APIModel):
    job: ImportJobOut
    duplicate_detected: bool


class ColumnMappingOut(APIModel):
    id: int
    company_id: int
    dataset_type: DatasetType
    version: int
    is_active: bool
    is_assumed_default: bool
    notes: str | None
    mapping_json: dict[str, str]
    created_at: datetime


class ColumnMappingCreateRequest(APIModel):
    dataset_type: DatasetType
    mapping_json: dict[str, str] = Field(min_length=1)
    notes: str | None = Field(default=None, max_length=255)
    activate: bool = True


class MappingPreviewIssueOut(APIModel):
    row_number: int
    issue_code: str
    details: str


class MappingPreviewOut(APIModel):
    valid: bool
    detected_headers: list[str]
    missing_columns: list[str]
    sample_rows_checked: int
    sample_valid_count: int
    sample_issues: list[MappingPreviewIssueOut]


class FreshnessStatusOut(APIModel):
    company_id: int
    is_stale: bool
    reason: str
    timezone: str
    expected_sync_time: str
    stale_after_hours: int
    last_successful_import_at: datetime | None
    last_agent_heartbeat_at: datetime | None
    next_scheduled_sync_at: datetime
    hours_since_last_sync: float | None


class AgentHeartbeatRequest(APIModel):
    agent_version: str = Field(default="0.1.0", max_length=32)
    watched_dir_ok: bool = True
    pending_files_count: int = Field(default=0, ge=0)


class AgentHeartbeatResponse(APIModel):
    ok: bool
    company_id: int
    server_time_utc: datetime
    is_data_stale: bool
