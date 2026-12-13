"""FastAPI dependencies for authentication, CSRF verification, and server-side RBAC."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.db.models.core import Company, SystemSetting, User
from shared.db.session import get_db
from shared.security.audit import AuditService
from shared.security.csrf import verify_csrf_token
from shared.security.encryption import decrypt_secret, verify_agent_signature
from shared.security.rbac import Permission, role_has_permission
from shared.security.tokens import AccessTokenClaims, decode_access_token

ACCESS_COOKIE_NAME = "hp_access"
REFRESH_COOKIE_NAME = "hp_refresh"
CSRF_COOKIE_NAME = "hp_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"


def get_current_claims(request: Request) -> AccessTokenClaims:
    raw_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    claims = decode_access_token(raw_token)
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )
    return claims


def get_current_user(
    claims: Annotated[AccessTokenClaims, Depends(get_current_claims)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    user = db.execute(
        select(User).where(
            User.id == claims.user_id,
            User.company_id == claims.company_id,
        )
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or missing",
        )

    if user.token_version != claims.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated; please log in again",
        )

    company = db.execute(select(Company).where(Company.id == user.company_id)).scalar_one_or_none()
    if company is None or company.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Company account is not active",
        )
    return user


def require_csrf(request: Request) -> None:
    """Enforce Origin allowlist (when present) and double-submit CSRF verification."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if origin:
        allowed = {o.rstrip("/").lower() for o in get_settings().cors_origin_list}
        if origin.rstrip("/").lower() not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin state-changing request rejected",
            )
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    if not verify_csrf_token(cookie_token, header_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing CSRF token",
        )


def require_permission(permission: Permission) -> Callable[..., User]:
    """Dependency factory enforcing server-side RBAC and auditing denied attempts."""

    def _dependency(
        request: Request,
        current_user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> User:
        if not role_has_permission(current_user.role, permission):
            AuditService.record_event(
                db,
                company_id=current_user.company_id,
                actor_user_id=current_user.id,
                actor_role=current_user.role.value,
                action="security.access_denied",
                entity_type="endpoint",
                entity_id=f"{request.method} {request.url.path}",
                after={"required_permission": permission.value},
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{permission.value}' required",
            )
        return current_user

    return _dependency


async def verify_sync_agent(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> SystemSetting:
    """Authenticate local sync agent via per-installation key ID + HMAC-SHA256 signature."""
    key_id = request.headers.get("X-Agent-Key-Id")
    timestamp = request.headers.get("X-Agent-Timestamp")
    signature = request.headers.get("X-Agent-Signature")
    if not key_id or not timestamp or not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing sync agent authentication headers",
        )

    setting = db.execute(
        select(SystemSetting).where(SystemSetting.sync_agent_key_id == key_id)
    ).scalar_one_or_none()
    if setting is None or not setting.sync_agent_hmac_secret_enc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unknown sync agent key",
        )

    secret = decrypt_secret(setting.sync_agent_hmac_secret_enc)
    body_bytes = await request.body()
    if not verify_agent_signature(
        secret=secret,
        method=request.method,
        path=request.url.path,
        timestamp=timestamp,
        body_bytes=body_bytes,
        provided_signature=signature,
    ):
        AuditService.record_event(
            db,
            company_id=setting.company_id,
            actor_user_id=None,
            actor_role="sync_agent",
            action="security.agent_signature_invalid",
            entity_type="system_setting",
            entity_id=setting.id,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired sync agent signature",
        )

    return setting
