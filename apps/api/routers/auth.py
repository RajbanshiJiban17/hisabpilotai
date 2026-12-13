"""Authentication routes: login, refresh rotation, logout, and session info."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from apps.api.deps import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    get_current_claims,
    get_current_user,
    require_csrf,
)
from apps.api.rate_limit import RateLimiter, get_rate_limiter
from shared.config import get_settings
from shared.db.models.core import Company, RefreshToken, SystemSetting, User
from shared.db.models.enums import DataMode, SendMode
from shared.db.session import get_db
from shared.schemas.auth import AuthStatusOut, LoginRequest, UserSessionOut
from shared.security.audit import AuditService
from shared.security.csrf import generate_csrf_token
from shared.security.passwords import hash_password, needs_rehash, verify_password
from shared.security.tokens import (
    AccessTokenClaims,
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
_DUMMY_PASSWORD_HASH = hash_password("Dummy!TimingGuard2026#")


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
) -> None:
    settings = get_settings()
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expire_days * 86400,
        path="/api/v1/auth",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expire_days * 86400,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1/auth")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


def _build_session_out(db: Session, user: User) -> UserSessionOut:
    company = db.execute(select(Company).where(Company.id == user.company_id)).scalar_one()
    setting = db.execute(
        select(SystemSetting).where(SystemSetting.company_id == user.company_id)
    ).scalar_one_or_none()
    return UserSessionOut(
        id=user.id,
        company_id=user.company_id,
        company_name=company.name,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        totp_enabled=user.totp_enabled,
        data_mode=setting.data_mode if setting else DataMode.DEMO,
        send_mode=setting.send_mode if setting else SendMode.DRY_RUN,
        go_live_approved=setting.go_live_approved if setting else False,
        timezone=company.timezone,
        currency=company.currency,
    )


@router.post("/login", response_model=AuthStatusOut)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> AuthStatusOut:
    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"

    ip_limit = limiter.check(f"login:ip:{client_ip}", limit=settings.login_rate_limit_per_minute)
    email_limit = limiter.check(
        f"login:email:{payload.email.lower()}",
        limit=settings.login_rate_limit_per_minute,
    )
    if not ip_limit.allowed or not email_limit.allowed:
        retry = max(ip_limit.retry_after_seconds, email_limit.retry_after_seconds)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait and try again.",
            headers={"Retry-After": str(retry)},
        )

    stmt = (
        select(User)
        .join(Company, User.company_id == Company.id)
        .where(User.email == payload.email.lower())
    )
    if payload.company_slug:
        stmt = stmt.where(Company.slug == payload.company_slug)
    users = db.execute(stmt).scalars().all()
    if len(users) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Multiple companies match this email; please specify company_slug",
        )
    user = users[0] if users else None

    if user is None:
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    now = datetime.now(UTC)
    locked_until = _as_utc(user.locked_until)
    if locked_until is not None and locked_until > now:
        AuditService.record_event(
            db,
            company_id=user.company_id,
            actor_user_id=user.id,
            actor_role=user.role.value,
            action="auth.login_blocked_locked",
            entity_type="user",
            entity_id=user.id,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account temporarily locked due to repeated failed attempts",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    if not verify_password(payload.password, user.password_hash):
        user.failed_login_attempts += 1
        action = "auth.login_failed"
        if user.failed_login_attempts >= settings.login_lockout_threshold:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            action = "auth.account_locked"
        AuditService.record_event(
            db,
            company_id=user.company_id,
            actor_user_id=user.id,
            actor_role=user.role.value,
            action=action,
            entity_type="user",
            entity_id=user.id,
            after={"failed_login_attempts": user.failed_login_attempts},
        )
        db.commit()
        if action == "auth.account_locked":
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Account temporarily locked due to repeated failed attempts",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Optional TOTP hook check when MFA is enabled on the user
    if user.totp_enabled and not payload.totp_code:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="TOTP verification code required",
        )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now

    raw_refresh = generate_refresh_token()
    refresh_row = RefreshToken(
        company_id=user.company_id,
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        family_id=str(uuid.uuid4()),
        expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        user_agent=(request.headers.get("User-Agent") or "")[:255],
        ip_address=client_ip[:64],
    )
    db.add(refresh_row)

    access_token = create_access_token(
        user_id=user.id,
        company_id=user.company_id,
        role=user.role.value,
        token_version=user.token_version,
    )
    csrf_token = generate_csrf_token()

    AuditService.record_event(
        db,
        company_id=user.company_id,
        actor_user_id=user.id,
        actor_role=user.role.value,
        action="auth.login_success",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()

    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_refresh,
        csrf_token=csrf_token,
    )
    return AuthStatusOut(
        authenticated=True,
        user=_build_session_out(db, user),
        csrf_token=csrf_token,
        expires_at=now + timedelta(minutes=settings.access_token_expire_minutes),
    )


@router.post("/refresh", response_model=AuthStatusOut, dependencies=[Depends(require_csrf)])
def refresh(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
) -> AuthStatusOut:
    settings = get_settings()
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )

    token_hash = hash_refresh_token(raw_refresh)
    token_row = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    ).scalar_one_or_none()
    if token_row is None:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    now = datetime.now(UTC)
    if token_row.revoked_at is not None:
        # Refresh token reuse detected -> revoke entire token family immediately
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.company_id == token_row.company_id,
                RefreshToken.family_id == token_row.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        AuditService.record_event(
            db,
            company_id=token_row.company_id,
            actor_user_id=token_row.user_id,
            actor_role="system",
            action="security.refresh_reuse_detected",
            entity_type="refresh_token",
            entity_id=token_row.family_id,
        )
        db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected; session family revoked",
        )

    expires_at = _as_utc(token_row.expires_at)
    if expires_at is None or expires_at <= now:
        token_row.revoked_at = now
        db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token expired",
        )

    user = db.execute(
        select(User).where(
            User.id == token_row.user_id,
            User.company_id == token_row.company_id,
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account inactive",
        )

    new_raw_refresh = generate_refresh_token()
    new_row = RefreshToken(
        company_id=user.company_id,
        user_id=user.id,
        token_hash=hash_refresh_token(new_raw_refresh),
        family_id=token_row.family_id,
        expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        user_agent=(request.headers.get("User-Agent") or "")[:255],
        ip_address=(request.client.host if request.client else "unknown")[:64],
    )
    db.add(new_row)
    db.flush()

    token_row.revoked_at = now
    token_row.replaced_by_id = new_row.id

    access_token = create_access_token(
        user_id=user.id,
        company_id=user.company_id,
        role=user.role.value,
        token_version=user.token_version,
    )
    csrf_token = generate_csrf_token()

    AuditService.record_event(
        db,
        company_id=user.company_id,
        actor_user_id=user.id,
        actor_role=user.role.value,
        action="auth.token_refreshed",
        entity_type="refresh_token",
        entity_id=new_row.id,
    )
    db.commit()

    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=new_raw_refresh,
        csrf_token=csrf_token,
    )
    return AuthStatusOut(
        authenticated=True,
        user=_build_session_out(db, user),
        csrf_token=csrf_token,
        expires_at=now + timedelta(minutes=settings.access_token_expire_minutes),
    )


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout(
    request: Request,
    response: Response,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, bool]:
    now = datetime.now(UTC)
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    if raw_refresh:
        token_hash = hash_refresh_token(raw_refresh)
        row = db.execute(
            select(RefreshToken).where(
                RefreshToken.company_id == current_user.company_id,
                RefreshToken.token_hash == token_hash,
            )
        ).scalar_one_or_none()
        if row is not None:
            db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.company_id == current_user.company_id,
                    RefreshToken.family_id == row.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )

    AuditService.record_event(
        db,
        company_id=current_user.company_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="auth.logout",
        entity_type="user",
        entity_id=current_user.id,
    )
    db.commit()
    _clear_auth_cookies(response)
    return {"ok": True}


@router.get("/me", response_model=AuthStatusOut)
def me(
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    claims: Annotated[AccessTokenClaims, Depends(get_current_claims)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthStatusOut:
    csrf_token = request.cookies.get(CSRF_COOKIE_NAME) or generate_csrf_token()
    return AuthStatusOut(
        authenticated=True,
        user=_build_session_out(db, current_user),
        csrf_token=csrf_token,
        expires_at=claims.exp,
    )
