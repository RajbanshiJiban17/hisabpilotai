"""Unit tests for password hashing, tokens, CSRF, Fernet, RBAC, Decimal, phone, and audit."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from shared.db.models.core import Company
from shared.db.models.enums import UserRole
from shared.schemas.common import normalize_nepal_phone, quantize_money
from shared.security.audit import AuditService
from shared.security.csrf import generate_csrf_token, verify_csrf_token
from shared.security.encryption import (
    decrypt_secret,
    encrypt_secret,
    sign_agent_request,
    verify_agent_signature,
)
from shared.security.logging import redact_dict
from shared.security.passwords import (
    hash_password,
    validate_password_strength,
    verify_password,
)
from shared.security.rbac import Permission, role_has_permission
from shared.security.tokens import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)

pytestmark = pytest.mark.unit


def test_argon2id_hashing_and_password_policy() -> None:
    assert validate_password_strength("short")
    assert not validate_password_strength("Owner@Hisab2026!")

    hashed = hash_password("Owner@Hisab2026!")
    assert hashed.startswith("$argon2id$")
    assert verify_password("Owner@Hisab2026!", hashed)
    assert not verify_password("Wrong@Pass2026!", hashed)


def test_jwt_and_refresh_tokens() -> None:
    token = create_access_token(user_id=7, company_id=2, role="owner_admin", token_version=3)
    claims = decode_access_token(token)
    assert claims is not None
    assert claims.user_id == 7
    assert claims.company_id == 2
    assert claims.role == "owner_admin"
    assert claims.token_version == 3

    assert decode_access_token(token + "tamper") is None

    raw = generate_refresh_token()
    assert len(raw) >= 32
    assert len(hash_refresh_token(raw)) == 64


def test_csrf_double_submit() -> None:
    tok = generate_csrf_token()
    assert verify_csrf_token(tok, tok)
    assert not verify_csrf_token(tok, tok + "x")
    assert not verify_csrf_token(None, tok)
    assert not verify_csrf_token("bad.sig", "bad.sig")


def test_fernet_and_agent_hmac() -> None:
    cipher = encrypt_secret("super-secret-whatsapp-token")
    assert cipher != "super-secret-whatsapp-token"
    assert decrypt_secret(cipher) == "super-secret-whatsapp-token"

    ts = str(int(time.time()))
    body = b'{"file":"outstanding.csv"}'
    sig = sign_agent_request(
        secret="agent-hmac-secret",
        method="POST",
        path="/api/v1/imports/upload",
        timestamp=ts,
        body_bytes=body,
    )
    assert verify_agent_signature(
        secret="agent-hmac-secret",
        method="POST",
        path="/api/v1/imports/upload",
        timestamp=ts,
        body_bytes=body,
        provided_signature=sig,
    )
    assert not verify_agent_signature(
        secret="agent-hmac-secret",
        method="POST",
        path="/api/v1/imports/upload",
        timestamp=str(int(time.time()) - 900),
        body_bytes=body,
        provided_signature=sig,
    )


def test_money_decimal_and_nepal_phone_normalization() -> None:
    assert quantize_money("123456.789") == Decimal("123456.79")
    with pytest.raises(TypeError):
        quantize_money(123.45)  # type: ignore[arg-type]

    assert normalize_nepal_phone("9841234567") == ("+9779841234567", True, False)
    assert normalize_nepal_phone("+977-9761234567") == ("+9779761234567", True, False)
    assert normalize_nepal_phone("01-4412345") == ("+97714412345", False, True)
    assert normalize_nepal_phone("12345") == (None, False, False)


def test_log_redaction() -> None:
    redacted = redact_dict(
        {
            "password": "secret",
            "access_token": "jwt123",
            "note": "Call +9779841234567 or email owner@himalayan.example.com",
        }
    )
    assert redacted["password"] == "[REDACTED]"
    assert redacted["access_token"] == "[REDACTED]"
    assert "+9779841234567" not in redacted["note"]
    assert "owner@himalayan.example.com" not in redacted["note"]


def test_rbac_permission_matrix_defaults() -> None:
    assert role_has_permission(UserRole.OWNER_ADMIN, Permission.USERS_MANAGE)
    assert not role_has_permission(UserRole.ACCOUNTS_MANAGER, Permission.USERS_MANAGE)
    assert not role_has_permission(UserRole.ACCOUNTS_STAFF, Permission.APPROVALS_DECIDE)
    assert role_has_permission(UserRole.SUPERVISOR_APPROVER, Permission.APPROVALS_DECIDE)
    assert not role_has_permission(UserRole.READONLY_VIEWER, Permission.IMPORTS_MANAGE)


def test_audit_chain_integrity_and_tamper_detection(db_session: Session) -> None:
    company = Company(name="Test Co", slug="test-co")
    db_session.add(company)
    db_session.flush()

    AuditService.record_event(
        db_session,
        company_id=company.id,
        actor_user_id=None,
        actor_role="system",
        action="test.first",
        entity_type="company",
        entity_id=company.id,
        after={"ok": True},
    )
    AuditService.record_event(
        db_session,
        company_id=company.id,
        actor_user_id=None,
        actor_role="system",
        action="test.second",
        entity_type="company",
        entity_id=company.id,
        after={"step": 2},
    )
    db_session.commit()

    valid_res = AuditService.verify_chain(db_session, company_id=company.id)
    assert valid_res.valid is True
    assert valid_res.checked_count == 2

    # Simulate direct DB tampering on seq=1
    db_session.execute(
        text(
            "UPDATE audit_events SET action = 'tampered.action' "
            "WHERE seq = 1 AND company_id = :cid"
        ),
        {"cid": company.id},
    )
    db_session.commit()

    broken_res = AuditService.verify_chain(db_session, company_id=company.id)
    assert broken_res.valid is False
    assert broken_res.broken_seq == 1
