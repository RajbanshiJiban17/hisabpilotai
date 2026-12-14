"""Centralized application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "HisabPilot AI"
    app_version: str = "0.1.0"
    app_timezone: str = "Asia/Kathmandu"
    app_currency: str = "NPR"
    log_level: str = "INFO"
    ops_alert_webhook_url: str = ""

    # Safety operating modes (fail-closed defaults)
    data_mode: Literal["demo", "shadow", "live"] = "demo"
    send_mode: Literal["dry_run", "sandbox", "live"] = "dry_run"
    ai_enabled: bool = False

    # Messaging, AI, & Webhook settings (safe defaults; credentials optional)
    ai_provider: Literal["none", "openai_compatible", "gemini"] = "none"
    ai_model: str = "gpt-4o-mini"
    ai_api_key: str = ""
    ai_base_url: str = ""
    ai_timeout_seconds: float = 8.0

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_from_email: str = "no-reply@hisabpilot.local"

    webhook_hmac_secret: str = Field(
        default="dev-only-webhook-secret-change-me-32bytes",
        min_length=16,
    )
    sms_rate_per_minute: int = 60
    whatsapp_rate_per_minute: int = 30
    email_rate_per_minute: int = 120
    max_send_retries: int = 3
    lock_stale_after_seconds: int = 300

    # API & Security
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000,https://localhost"

    jwt_secret_key: str = Field(
        default="dev-only-jwt-secret-change-me-32bytes-min",
        min_length=32,
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    csrf_secret_key: str = Field(
        default="dev-only-csrf-secret-change-me-32bytes-min",
        min_length=32,
    )
    credential_encryption_key: str = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="

    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "strict"

    login_rate_limit_per_minute: int = 10
    login_lockout_threshold: int = 5
    login_lockout_minutes: int = 15

    # Database
    database_url: str = (
        "mysql+pymysql://hisabpilot_app:app_dev_password@mysql:3306/hisabpilot?charset=utf8mb4"
    )
    migration_database_url: str = (
        "mysql+pymysql://hisabpilot_migrator:migrator_dev_password"
        "@mysql:3306/hisabpilot?charset=utf8mb4"
    )

    # Redis & Celery
    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = "redis://redis:6379/0"
    celery_result_backend: str = "redis://redis:6379/1"

    @field_validator("cors_origins")
    @classmethod
    def validate_cors(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_production_secrets(self) -> Settings:
        if self.app_env == "production":
            insecure_markers = (
                "dev-only-",
                "CHANGE_ME",
                "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            )
            for field_name in (
                "jwt_secret_key",
                "csrf_secret_key",
                "webhook_hmac_secret",
                "credential_encryption_key",
            ):
                val = str(getattr(self, field_name))
                if any(marker in val for marker in insecure_markers):
                    raise ValueError(
                        f"Production deployment rejected insecure default for {field_name}"
                    )
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
