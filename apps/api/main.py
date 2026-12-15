"""FastAPI application entrypoint for HisabPilot AI."""

from __future__ import annotations

from decimal import InvalidOperation

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from apps.api.middleware.security import RequestIDMiddleware, SecurityHeadersMiddleware
from apps.api.routers import (
    approvals,
    assistant,
    audit,
    auth,
    companies,
    exceptions,
    health,
    imports,
    invoices,
    notifications,
    parties,
    payments,
    policies,
    reports,
    users,
    webhooks,
)
from shared.config import get_settings
from shared.security.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="HisabPilot AI API",
        version="0.1.0",
        docs_url="/api/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(companies.router)
    app.include_router(audit.router)
    app.include_router(imports.router)
    app.include_router(parties.router)
    app.include_router(invoices.router)
    app.include_router(payments.router)
    app.include_router(exceptions.router)
    app.include_router(reports.router)
    app.include_router(policies.router)
    app.include_router(notifications.router)
    app.include_router(approvals.router)
    app.include_router(assistant.router)
    app.include_router(webhooks.router)

    @app.exception_handler(OverflowError)
    async def _overflow_error_handler(_request: Request, _exc: OverflowError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Numeric value out of valid 64-bit integer range"},
        )

    @app.exception_handler(InvalidOperation)
    async def _decimal_error_handler(_request: Request, _exc: InvalidOperation) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Decimal value precision out of supported range"},
        )

    @app.exception_handler(DataError)
    async def _db_data_error_handler(_request: Request, _exc: DataError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Input value exceeds supported database numeric/length bounds"},
        )

    return app


app = create_app()
