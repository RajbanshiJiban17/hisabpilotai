"""User management schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import EmailStr, Field, field_validator

from shared.db.models.enums import UserRole
from shared.schemas.common import APIModel
from shared.security.passwords import validate_password_strength


class UserCreateRequest(APIModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    role: UserRole
    password: str = Field(min_length=12, max_length=256)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        errs = validate_password_strength(value)
        if errs:
            raise ValueError("; ".join(errs))
        return value


class UserUpdateRequest(APIModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    role: UserRole | None = None
    is_active: bool | None = None


class UserOut(APIModel):
    id: int
    company_id: int
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    failed_login_attempts: int
    locked_until: datetime | None
    last_login_at: datetime | None
    totp_enabled: bool
    created_at: datetime
    updated_at: datetime
