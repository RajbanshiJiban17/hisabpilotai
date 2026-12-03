"""Company and safety mode settings schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from shared.db.models.enums import DataMode, SendMode
from shared.schemas.common import APIModel


class CompanyOut(APIModel):
    id: int
    name: str
    slug: str
    timezone: str
    currency: str
    weekly_off_day: str
    status: str


class SystemSettingOut(APIModel):
    company_id: int
    data_mode: DataMode
    send_mode: SendMode
    go_live_approved: bool
    go_live_checklist_json: dict[str, Any]
    go_live_approved_by: int | None
    go_live_approved_at: datetime | None
    pilot_allowlist_json: list[str]


class SystemSettingUpdateRequest(APIModel):
    data_mode: DataMode | None = None
    send_mode: SendMode | None = None
    pilot_allowlist_json: list[str] | None = Field(default=None, max_length=200)
