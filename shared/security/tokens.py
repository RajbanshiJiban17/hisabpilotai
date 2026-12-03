"""JWT access token and opaque rotating refresh token helpers."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt import InvalidTokenError

from shared.config import get_settings


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: int
    company_id: int
    role: str
    token_version: int
    jti: str
    exp: datetime


def create_access_token(
    *,
    user_id: int,
    company_id: int,
    role: str,
    token_version: int,
    expires_minutes: int | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=expires_minutes or settings.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "cid": company_id,
        "role": role,
        "tv": token_version,
        "jti": secrets.token_hex(16),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "typ": "access",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> AccessTokenClaims | None:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "cid", "role", "tv", "jti", "exp", "typ"]},
        )
        if payload.get("typ") != "access":
            return None
        return AccessTokenClaims(
            user_id=int(payload["sub"]),
            company_id=int(payload["cid"]),
            role=str(payload["role"]),
            token_version=int(payload["tv"]),
            jti=str(payload["jti"]),
            exp=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
        )
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        return None


def generate_refresh_token() -> str:
    """Return a high-entropy 256-bit URL-safe opaque refresh token."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Hash a refresh token with SHA-256 before database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
