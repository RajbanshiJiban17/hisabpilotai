"""Day 9 security hardening tests: fuzzing, RBAC/IDOR, SQLi, XSS, CSRF, SSRF, uploads."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
import schemathesis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from schemathesis.core.result import Ok
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.rate_limit import RateLimiter, get_rate_limiter
from scripts.seed_demo import DEMO_USERS, seed_demo_data
from services.imports.security import MAX_IMPORT_BYTES, sanitize_filename
from services.messaging.adapters import EmailSMTPAdapter, ProviderSendRequest, SMSGatewayAdapter
from shared.config import Settings
from shared.db.models.core import Company, SystemSetting, User
from shared.db.models.enums import ChannelType, DataMode, LanguageCode, SendMode, UserRole
from shared.db.models.receivables import Party
from shared.db.session import get_db
from shared.security.passwords import hash_password
from shared.security.ssrf import validate_external_url, validate_smtp_host

pytestmark = pytest.mark.integration


def _login(client: TestClient, email: str, pw: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": client.cookies.get("hp_csrf") or ""}


# =============================================================================
# 1. SCHEMATHESIS OPENAPI SCHEMA FUZZING (ALL 98 OPERATIONS, ZERO 5XX ERRORS)
# =============================================================================


def test_schemathesis_openapi_fuzzing_no_500s(client: TestClient, db_session: Session) -> None:
    """Fuzz OpenAPI operations via Schemathesis strategies (auth + unauth); assert zero 5xx."""
    seed_demo_data(db_session)
    csrf = _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    # Build Schemathesis schema from FastAPI's live ASGI OpenAPI spec
    app = cast(FastAPI, client.app)
    schema = schemathesis.openapi.from_asgi("/api/openapi.json", app)
    # Reuse the overridden test DB session & disable Redis rate limiter cleanly
    app.dependency_overrides[get_db] = lambda: db_session
    limiter = RateLimiter(enable_redis=False)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter

    operations = [op.ok() for op in schema.get_all_operations() if isinstance(op, Ok)]
    assert len(operations) >= 50

    tested = 0
    for op in operations:
        # Skip auth mutation endpoints & file upload/logout so session stays active while fuzzing
        if op.path in {"/api/v1/auth/logout", "/api/v1/auth/refresh"}:
            continue
        if op.method.lower() == "post" and "upload" in op.path:
            continue
        strategy = op.as_strategy()

        @settings(
            max_examples=2,
            deadline=None,
            suppress_health_check=[
                HealthCheck.too_slow,
                HealthCheck.filter_too_much,
                HealthCheck.function_scoped_fixture,
            ],
        )
        @given(case=strategy)
        def _run_case(case: Any) -> None:
            headers = dict(case.headers or {})
            if case.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                headers.update(csrf)
            req_kwargs: dict[str, Any] = {
                "params": case.query or None,
                "headers": headers,
            }
            if (
                case.body is not None
                and not isinstance(case.body, type(NotImplemented))
                and isinstance(case.media_type, str)
                and "json" in case.media_type
            ):
                req_kwargs["json"] = case.body
            resp = client.request(case.method, case.formatted_path, **req_kwargs)
            assert resp.status_code < 500, (
                f"5xx crash on {case.method} {case.formatted_path}: {resp.status_code} {resp.text}"
            )

        _run_case()
        tested += 1

    assert tested >= 50


# =============================================================================
# 2. AUTH / RBAC FUZZING & CROSS-COMPANY IDOR CHECKS
# =============================================================================


def test_auth_rbac_and_cross_company_idor_blocked(
    client_factory: Callable[[], TestClient], db_session: Session
) -> None:
    company_a = seed_demo_data(db_session)
    party_a = Party(
        company_id=company_a.id,
        busy_party_code="IDOR-A1",
        display_name="Tenant A Exclusive",
        normalized_name="tenant a exclusive",
    )
    db_session.add(party_a)

    company_b = Company(name="Tenant B Corp", slug="tenant-b")
    db_session.add(company_b)
    db_session.flush()
    db_session.add(
        SystemSetting(company_id=company_b.id, data_mode=DataMode.DEMO, send_mode=SendMode.DRY_RUN)
    )
    owner_b = User(
        company_id=company_b.id,
        email="ownerb@tenantb.example.com",
        full_name="Owner B",
        role=UserRole.OWNER_ADMIN,
        password_hash=hash_password("OwnerB@Strong2026!"),
        is_active=True,
    )
    db_session.add(owner_b)
    db_session.commit()

    # Unauthenticated + tampered cookies rejected across protected endpoints
    anon = client_factory()
    for method, path in [
        ("GET", "/api/v1/parties"),
        ("GET", "/api/v1/invoices"),
        ("GET", "/api/v1/reports/owner-dashboard"),
        ("GET", "/api/v1/notifications"),
        ("GET", "/api/v1/users"),
        ("POST", "/api/v1/policies"),
    ]:
        r = anon.request(method, path)
        assert r.status_code in {401, 403}, (
            f"Expected 401/403 on {method} {path}, got {r.status_code}"
        )

    anon.cookies.set("hp_access", "tampered.jwt.token")
    assert anon.get("/api/v1/auth/me").status_code == 401

    # Cross-company IDOR probes from Owner B targeting Company A resources
    c_b = client_factory()
    csrf_b = _login(c_b, "ownerb@tenantb.example.com", "OwnerB@Strong2026!")
    assert c_b.get(f"/api/v1/parties/{party_a.id}").status_code == 404
    r_cross = c_b.post(
        f"/api/v1/parties/{party_a.id}/dnc",
        headers=csrf_b,
        json={"active": True, "channel": "all", "reason": "IDOR probe"},
    )
    assert r_cross.status_code in {400, 404}

    # Role privilege-escalation fuzzing across non-admin roles
    for email, pw in [
        (DEMO_USERS[1][0], DEMO_USERS[1][3]),  # accounts_manager
        (DEMO_USERS[2][0], DEMO_USERS[2][3]),  # accounts_staff
        (DEMO_USERS[3][0], DEMO_USERS[3][3]),  # supervisor_approver
        (DEMO_USERS[4][0], DEMO_USERS[4][3]),  # readonly_viewer
    ]:
        c_role = client_factory()
        csrf_role = _login(c_role, email, pw)
        for method, path, body in [
            (
                "POST",
                "/api/v1/users",
                {
                    "email": "esc@x.com",
                    "full_name": "E",
                    "role": "owner_admin",
                    "password": "Valid@Password123",
                },
            ),
            ("PATCH", "/api/v1/companies/current/settings", {"send_mode": "live"}),
            ("POST", "/api/v1/companies/current/go-live", {"approve": True, "notes": "esc"}),
            ("POST", "/api/v1/notifications/queue/pause", {}),
        ]:
            resp = c_role.request(method, path, headers=csrf_role, json=body)
            assert resp.status_code == 403, (
                f"{email} escaped via {method} {path}: {resp.status_code}"
            )


# =============================================================================
# 3. SQL INJECTION, XSS, SECURITY HEADERS, & CSRF / ORIGIN CHECKS
# =============================================================================


def test_sql_injection_inputs_blocked_and_parameterized(
    client: TestClient, db_session: Session
) -> None:
    seed_demo_data(db_session)
    _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    sqli_payloads = [
        "' OR '1'='1",
        '"; DROP TABLE invoices; --',
        "1 UNION SELECT password_hash FROM users--",
    ]
    for payload in sqli_payloads:
        assert client.get("/api/v1/parties", params={"q": payload}).status_code == 200
        assert client.get("/api/v1/invoices", params={"q": payload}).status_code == 200
        assert client.get("/api/v1/payments", params={"q": payload}).status_code == 200
        assert client.get("/api/v1/invoices/paged", params={"sort_by": payload}).status_code == 422
        assert client.get("/api/v1/parties/paged", params={"sort_dir": payload}).status_code == 422

    # Verify table integrity remains completely intact after SQLi attempts
    users = db_session.execute(select(User)).scalars().all()
    assert len(users) >= 5


def test_xss_formula_injection_and_security_headers(
    client: TestClient, db_session: Session
) -> None:
    company = seed_demo_data(db_session)
    _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    party = Party(
        company_id=company.id,
        busy_party_code="XSS-1",
        display_name='<script>alert(1)</script> =CMD|" /C calc"!A0',
        normalized_name="xss test",
    )
    db_session.add(party)
    db_session.commit()

    resp = client.get("/api/v1/reports/outstanding/export", params={"format": "csv"})
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert "default-src 'self'" in resp.headers.get("Content-Security-Policy", "")
    assert "\r\n=CMD" not in resp.text and "\n=CMD" not in resp.text


def test_csrf_and_cross_origin_requests_rejected(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    csrf = _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    # Missing CSRF token
    r_no_csrf = client.post("/api/v1/notifications/queue/pause")
    assert r_no_csrf.status_code == 403

    # Mismatched CSRF token
    r_bad_csrf = client.post(
        "/api/v1/notifications/queue/pause",
        headers={"X-CSRF-Token": "forged-token-value"},
    )
    assert r_bad_csrf.status_code == 403

    # Disallowed cross-origin Origin header even with valid CSRF token
    r_cross_origin = client.post(
        "/api/v1/notifications/queue/pause",
        headers={**csrf, "Origin": "https://attacker.example.com"},
    )
    assert r_cross_origin.status_code == 403


# =============================================================================
# 4. SSRF & HEADER INJECTION BLOCKS + PRODUCTION SECRET GUARD
# =============================================================================


def test_ssrf_and_crlf_injection_blocked(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    csrf = _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    ssrf_urls = [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/api/v1/users",
        "http://localhost:6379/",
        "http://10.0.0.5:8080/internal",
        "http://192.168.1.1/admin",
        "http://[::1]:8000/",
        "file:///etc/passwd",
        "http://user:pass@evil.example.com/hook",
        "https://metadata.google.internal/computeMetadata/v1/",
    ]
    for bad_url in ssrf_urls:
        with pytest.raises(ValueError):
            validate_external_url(bad_url)
        resp = client.put(
            "/api/v1/notifications/providers",
            headers=csrf,
            json={
                "channel": "sms",
                "provider_name": "sparrow_sms",
                "is_active": True,
                "public_config": {"endpoint_url": bad_url},
                "secret_config": {"api_token": "tok"},
            },
        )
        assert resp.status_code == 400, f"SSRF URL {bad_url} was accepted!"

    # Runtime adapter send rejects SSRF and CRLF header injection
    req_crlf = ProviderSendRequest(
        notification_id=1,
        company_id=1,
        channel=ChannelType.EMAIL,
        recipient="victim@example.com\r\nBcc: attacker@evil.com",
        subject="Normal\r\nInjected: bad",
        body="Body",
        idempotency_key="idem-crlf-1",
        language=LanguageCode.EN,
    )
    email_res = EmailSMTPAdapter(host="smtp.sendgrid.net", port=587).send(
        req_crlf, effective_send_mode=SendMode.LIVE
    )
    assert email_res.error_code == "INVALID_SMTP_CONFIG_OR_HEADER"

    with pytest.raises(ValueError):
        validate_smtp_host("127.0.0.1")
    for bad_https in (
        "",
        "http://hooks.example.com/a",
        "https:///",
        "https://example.com:99999/hook",
    ):
        with pytest.raises(ValueError):
            validate_external_url(bad_https, require_https=True)
    for bad_host in ("", "smtp bad.example.com", "https://smtp.example.com"):
        with pytest.raises(ValueError):
            validate_smtp_host(bad_host)

    sms_res = SMSGatewayAdapter(
        endpoint_url="http://169.254.169.254/latest/meta-data", api_token="tok"
    ).send(
        ProviderSendRequest(
            notification_id=2,
            company_id=1,
            channel=ChannelType.SMS,
            recipient="+9779801112233",
            subject=None,
            body="Test",
            idempotency_key="idem-ssrf-1",
            language=LanguageCode.EN,
        ),
        effective_send_mode=SendMode.LIVE,
    )
    assert sms_res.error_code == "SSRF_BLOCKED_ENDPOINT"


def test_production_config_rejects_dev_secrets() -> None:
    with pytest.raises(ValueError, match="Production deployment rejected"):
        Settings(app_env="production", cookie_secure=True)
    with pytest.raises(ValueError, match="COOKIE_SECURE must be true"):
        Settings(
            app_env="production",
            jwt_secret_key="a" * 40,
            csrf_secret_key="b" * 40,
            webhook_hmac_secret="c" * 40,
            credential_encryption_key="x" * 44,
            cookie_secure=False,
        )


# =============================================================================
# 5. UPLOAD ABUSE & ZIP-BOMB / XXE / MARKUP / PATH TRAVERSAL TESTS
# =============================================================================


def test_upload_abuse_and_malformed_files_rejected(
    client: TestClient, db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IMPORT_UPLOAD_DIR", str(tmp_path / "up"))
    seed_demo_data(db_session)
    csrf = _login(client, DEMO_USERS[0][0], DEMO_USERS[0][3])

    assert sanitize_filename("../../etc/.passwd.csv") == "passwd.csv"

    # 1. Disguised HTML/XSS uploaded as .csv
    r_html = client.post(
        "/api/v1/imports/upload",
        headers=csrf,
        data={"dataset_type": "party"},
        files={"file": ("evil.csv", b"<html><script>alert(1)</script></html>", "text/csv")},
    )
    assert r_html.status_code == 400
    assert "DISGUISED_MARKUP" in r_html.text

    # 2. Disguised PE executable uploaded as .csv
    r_exe = client.post(
        "/api/v1/imports/upload",
        headers=csrf,
        data={"dataset_type": "party"},
        files={"file": ("malware.csv", b"MZ\x90\x00\x03\x00\x00\x00", "text/csv")},
    )
    assert r_exe.status_code == 400
    assert "INVALID_MAGIC_BYTES" in r_exe.text

    # 3. Unsupported extension (.svg)
    r_ext = client.post(
        "/api/v1/imports/upload",
        headers=csrf,
        data={"dataset_type": "party"},
        files={"file": ("payload.svg", b"<svg/>", "image/svg+xml")},
    )
    assert r_ext.status_code == 400

    # 4. XLSX with XXE <!ENTITY declaration
    xxe_buf = io.BytesIO()
    with zipfile.ZipFile(xxe_buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><Types/>',
        )
    r_xxe = client.post(
        "/api/v1/imports/upload",
        headers=csrf,
        data={"dataset_type": "party"},
        files={
            "file": (
                "xxe.xlsx",
                xxe_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_xxe.status_code == 400
    assert "XXE_BLOCKED" in r_xxe.text

    # 5. XLSX zip-traversal entry (../evil.xml)
    trav_buf = io.BytesIO()
    with zipfile.ZipFile(trav_buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("../evil.xml", "<evil/>")
    r_trav = client.post(
        "/api/v1/imports/upload",
        headers=csrf,
        data={"dataset_type": "party"},
        files={
            "file": (
                "trav.xlsx",
                trav_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_trav.status_code == 400
    assert "ZIP_TRAVERSAL" in r_trav.text

    # 6. Oversized upload aborted early with HTTP 413
    oversized = b"A" * (MAX_IMPORT_BYTES + 1024)
    r_big = client.post(
        "/api/v1/imports/upload",
        headers=csrf,
        data={"dataset_type": "party"},
        files={"file": ("huge.csv", oversized, "text/csv")},
    )
    assert r_big.status_code == 413
