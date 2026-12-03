"""Shared pytest fixtures supporting both MySQL 8 (CI/Docker) and isolated SQLite."""

from __future__ import annotations

import os
from collections.abc import Callable, Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import shared.db.models  # noqa: F401
from apps.api.main import create_app
from apps.api.rate_limit import RateLimiter, get_rate_limiter
from shared.db.base import Base
from shared.db.session import get_db


def _build_test_engine(tmp_path: Path) -> Engine:
    test_db_url = os.environ.get("TEST_DATABASE_URL")
    if test_db_url:
        return create_engine(test_db_url, pool_pre_ping=True, future=True)

    db_file = tmp_path / "test_hisabpilot.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn: object, _record: object) -> None:
        cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    engine = _build_test_engine(tmp_path)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client_factory(db_session: Session) -> Generator[Callable[[], TestClient], None, None]:
    test_limiter = RateLimiter(enable_redis=False)
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_rate_limiter] = lambda: test_limiter
    created: list[TestClient] = []

    def _make_client() -> TestClient:
        c = TestClient(app)
        c.__enter__()
        created.append(c)
        return c

    try:
        yield _make_client
    finally:
        for c in created:
            c.__exit__(None, None, None)
        app.dependency_overrides.clear()


@pytest.fixture()
def client(client_factory: Callable[[], TestClient]) -> TestClient:
    return client_factory()
