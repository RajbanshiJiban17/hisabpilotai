"""Integration tests: auth, lockout, rate limits, RBAC matrix, audit chain, and isolation."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from scripts.seed_demo import DEMO_USERS, seed_demo_data
from shared.db.models.core import AuditEvent, Company, SystemSetting, User
from shared.db.models.enums import DataMode, SendMode, UserRole
from shared.security.passwords import hash_password

pytestmark = pytest.mark.integration


def _login(
    client: TestClient,
    email: str,
    password: str,
    company_slug: str | None = None,
) -> dict[str, object]:
    payload: dict[str, str] = {"email": email, "password": password}
    if company_slug:
        payload["company_slug"] = company_slug
    resp = client.post("/api/v1/auth/login", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _csrf_headers(client: TestClient) -> dict[str, str]:
    csrf = client.cookies.get("hp_csrf") or ""
    return {"X-CSRF-Token": csrf}


def test_seed_is_idempotent_and_creates_five_roles(db_session: Session) -> None:
    c1 = seed_demo_data(db_session)
    c2 = seed_demo_data(db_session)
    assert c1.id == c2.id
    users = db_session.execute(select(User).where(User.company_id == c1.id)).scalars().all()
    assert len(users) == 5
    assert {u.role for u in users} == set(UserRole)


def test_auth_login_refresh_rotation_reuse_detection_and_logout(
    client: TestClient, db_session: Session
) -> None:
    seed_demo_data(db_session)
    owner_email, _, _, owner_pw = DEMO_USERS[0]

    login_data = _login(client, owner_email, owner_pw)
    assert login_data["authenticated"] is True
    assert client.cookies.get("hp_access")
    first_refresh = client.cookies.get("hp_refresh")
    assert first_refresh

    # /me succeeds
    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["role"] == "owner_admin"

    # CSRF required on state-changing refresh/logout
    no_csrf = client.post("/api/v1/auth/refresh")
    assert no_csrf.status_code == 403

    # Rotate refresh token
    rot_resp = client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert rot_resp.status_code == 200
    second_refresh = client.cookies.get("hp_refresh")
    assert second_refresh and second_refresh != first_refresh

    # Reusing already-rotated first refresh token triggers family revocation (401)
    client.cookies.set("hp_refresh", first_refresh)
    reuse_resp = client.post("/api/v1/auth/refresh", headers=_csrf_headers(client))
    assert reuse_resp.status_code == 401
    assert "reuse detected" in reuse_resp.json()["detail"].lower()

    # Re-login and logout cleanly
    _login(client, owner_email, owner_pw)
    out_resp = client.post("/api/v1/auth/logout", headers=_csrf_headers(client))
    assert out_resp.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_brute_force_lockout_and_rate_limit(client: TestClient, db_session: Session) -> None:
    seed_demo_data(db_session)
    staff_email = "staff@himalayan.example.com"

    # 4 failed attempts -> 401, 5th -> 423 Locked
    for idx in range(5):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": staff_email, "password": f"WrongPass!{idx}123"},
        )
        if idx < 4:
            assert resp.status_code == 401
        else:
            assert resp.status_code == 423

    # Even right password fails while locked
    locked_resp = client.post(
        "/api/v1/auth/login",
        json={"email": staff_email, "password": "Staff@Hisab2026!"},
    )
    assert locked_resp.status_code == 423

    # Additional rapid attempts hit per-minute rate limit (429)
    hit_429 = False
    for _ in range(10):
        r = client.post(
            "/api/v1/auth/login",
            json={"email": staff_email, "password": "WrongPass!999"},
        )
        if r.status_code == 429:
            hit_429 = True
            break
    assert hit_429 is True


def test_rbac_matrix_and_security_audit_events(client: TestClient, db_session: Session) -> None:
    company = seed_demo_data(db_session)

    # Matrix of (role_email, password, allowed_endpoints, forbidden_endpoints)
    expectations: list[tuple[str, str, list[tuple[str, str]], list[tuple[str, str]]]] = [
        (
            "owner@himalayan.example.com",
            "Owner@Hisab2026!",
            [
                ("GET", "/api/v1/users"),
                ("GET", "/api/v1/audit/events"),
                ("GET", "/api/v1/audit/verify"),
                ("GET", "/api/v1/companies/current/settings"),
            ],
            [],
        ),
        (
            "manager@himalayan.example.com",
            "Manager@Hisab2026!",
            [
                ("GET", "/api/v1/companies/current"),
                ("GET", "/api/v1/companies/current/settings"),
            ],
            [
                ("PATCH", "/api/v1/companies/current/settings"),
                ("GET", "/api/v1/users"),
                ("POST", "/api/v1/users"),
                ("GET", "/api/v1/audit/events"),
                ("GET", "/api/v1/audit/verify"),
            ],
        ),
        (
            "staff@himalayan.example.com",
            "Staff@Hisab2026!",
            [("GET", "/api/v1/companies/current")],
            [
                ("GET", "/api/v1/users"),
                ("PATCH", "/api/v1/companies/current/settings"),
                ("GET", "/api/v1/audit/events"),
            ],
        ),
        (
            "approver@himalayan.example.com",
            "Approver@Hisab2026!",
            [("GET", "/api/v1/companies/current")],
            [
                ("GET", "/api/v1/users"),
                ("PATCH", "/api/v1/companies/current/settings"),
                ("GET", "/api/v1/audit/events"),
            ],
        ),
        (
            "viewer@himalayan.example.com",
            "Viewer@Hisab2026!",
            [("GET", "/api/v1/companies/current")],
            [
                ("GET", "/api/v1/users"),
                ("POST", "/api/v1/users"),
                ("PATCH", "/api/v1/companies/current/settings"),
                ("GET", "/api/v1/audit/events"),
            ],
        ),
    ]

    for email, pw, allowed, forbidden in expectations:
        client.cookies.clear()
        _login(client, email, pw)
        headers = _csrf_headers(client)

        for method, path in allowed:
            body = {"data_mode": "shadow"} if method == "PATCH" else None
            r = client.request(method, path, headers=headers, json=body)
            assert r.status_code == 200, f"{email} failed allowed {method} {path}: {r.text}"

        for method, path in forbidden:
            body = (
                {
                    "email": "x@y.com",
                    "full_name": "X Y",
                    "role": "readonly_viewer",
                    "password": "Valid@Password123",
                }
                if method == "POST"
                else ({"data_mode": "demo"} if method == "PATCH" else None)
            )
            r = client.request(method, path, headers=headers, json=body)
            assert r.status_code == 403, (
                f"{email} expected 403 for {method} {path}, got {r.status_code}"
            )

    # Verify denied actions were logged and audit hash chain remains valid
    client.cookies.clear()
    _login(client, "owner@himalayan.example.com", "Owner@Hisab2026!")
    verify_resp = client.get("/api/v1/audit/verify")
    assert verify_resp.status_code == 200
    assert verify_resp.json()["valid"] is True
    assert verify_resp.json()["checked_count"] > 5

    denied_events = (
        db_session.execute(
            select(AuditEvent).where(
                AuditEvent.company_id == company.id,
                AuditEvent.action == "security.access_denied",
            )
        )
        .scalars()
        .all()
    )
    assert len(denied_events) >= 10


def test_forced_logout_on_deactivation_and_cross_company_isolation(
    client: TestClient,
    client_factory: Callable[[], TestClient],
    db_session: Session,
) -> None:
    company_a = seed_demo_data(db_session)

    # Create isolated second company B + owner B
    company_b = Company(name="Kathmandu Distributors", slug="ktm-dist")
    db_session.add(company_b)
    db_session.flush()
    db_session.add(
        SystemSetting(company_id=company_b.id, data_mode=DataMode.DEMO, send_mode=SendMode.DRY_RUN)
    )
    owner_b = User(
        company_id=company_b.id,
        email="owner@ktmdist.example.com",
        full_name="Owner B",
        role=UserRole.OWNER_ADMIN,
        password_hash=hash_password("OwnerB@Hisab2026!"),
        is_active=True,
    )
    db_session.add(owner_b)
    db_session.commit()

    # Log in as Owner A
    _login(client, "owner@himalayan.example.com", "Owner@Hisab2026!")
    headers_a = _csrf_headers(client)

    # Owner A sees only Company A users (5), never Owner B
    users_a = client.get("/api/v1/users").json()
    assert len(users_a) == 5
    assert all(u["company_id"] == company_a.id for u in users_a)

    # Owner A cannot modify or unlock Owner B
    cross_patch = client.patch(
        f"/api/v1/users/{owner_b.id}",
        headers=headers_a,
        json={"is_active": False},
    )
    assert cross_patch.status_code == 404

    cross_unlock = client.post(f"/api/v1/users/{owner_b.id}/unlock", headers=headers_a)
    assert cross_unlock.status_code == 404

    # Deactivate Staff A while holding Staff A session cookie -> immediate forced logout
    staff_a = db_session.execute(
        select(User).where(
            User.company_id == company_a.id, User.email == "staff@himalayan.example.com"
        )
    ).scalar_one()

    staff_client = client_factory()
    _login(staff_client, "staff@himalayan.example.com", "Staff@Hisab2026!")
    assert staff_client.get("/api/v1/auth/me").status_code == 200

    deact = client.patch(
        f"/api/v1/users/{staff_a.id}",
        headers=headers_a,
        json={"is_active": False},
    )
    assert deact.status_code == 200
    assert staff_client.get("/api/v1/auth/me").status_code == 401
