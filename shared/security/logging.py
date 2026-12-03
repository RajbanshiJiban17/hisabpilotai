"""Structured JSON logging with request-ID correlation and automatic secret/PII redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any

import structlog

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="system")

SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "current_password",
        "new_password",
        "token",
        "access_token",
        "refresh_token",
        "csrf_token",
        "secret",
        "api_key",
        "hmac_secret",
        "totp_secret",
        "authorization",
        "cookie",
        "set-cookie",
        "phone",
        "phone_e164",
        "email",
    }
)

PHONE_RE = re.compile(r"(\+977|9[678]\d)\d{5,8}")
EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def mask_string(value: str) -> str:
    value = PHONE_RE.sub("[REDACTED_PHONE]", value)
    value = EMAIL_RE.sub(r"\1***@\2", value)
    return value


def redact_dict(data: Any) -> Any:
    """Recursively redact sensitive keys and PII patterns from log/audit payloads."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if any(s in key_lower for s in SENSITIVE_KEYS):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = redact_dict(v)
        return sanitized
    if isinstance(data, list):
        return [redact_dict(item) for item in data]
    if isinstance(data, str):
        return mask_string(data)
    return data


def _add_request_id(
    _logger: Any, _method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    event_dict.setdefault("request_id", request_id_ctx.get())
    return event_dict


def _redact_processor(
    _logger: Any, _method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    result: dict[str, Any] = redact_dict(dict(event_dict))
    return result


def configure_logging(log_level: str = "INFO") -> None:
    """Configure structlog to emit redacted JSON logs."""
    logging.basicConfig(
        format="%(message)s",
        level=getattr(logging, log_level.upper(), logging.INFO),
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _add_request_id,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            _redact_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
