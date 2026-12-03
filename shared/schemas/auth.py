"""Authentication request and response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import EmailStr, Field

from shared.db.models.enums import DataMode, SendMode, UserRole
from shared.schemas.common import APIModel


class LoginRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    company_slug: str | None = Field(default=None, max_length=100)
    totp_code: str | None = Field(default=None, min_length=6, max_length=8)


class UserSessionOut(APIModel):
    id: int
    company_id: int
    company_name: str
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    totp_enabled: bool
    data_mode: DataMode
    send_mode: SendMode
    go_live_approved: bool
    timezone: str
    currency: str


class AuthStatusOut(APIModel):
    authenticated: bool
    user: UserSessionOut
    csrf_token: str
    expires_at: datetime
