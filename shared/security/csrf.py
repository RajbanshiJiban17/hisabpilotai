"""Signed double-submit CSRF token generation and verification."""

from __future__ import annotations

import hmac
import secrets
from hashlib import sha256

from shared.config import get_settings


def generate_csrf_token() -> str:
    """Generate `<nonce>.<hmac>` token for double-submit CSRF protection."""
    settings = get_settings()
    nonce = secrets.token_hex(16)
    sig = hmac.new(
        settings.csrf_secret_key.encode("utf-8"),
        nonce.encode("utf-8"),
        sha256,
    ).hexdigest()
    return f"{nonce}.{sig}"


def verify_csrf_token(cookie_token: str | None, header_token: str | None) -> bool:
    """Verify both cookie and header CSRF tokens match and carry valid HMAC signature."""
    if not cookie_token or not header_token:
        return False
    if not hmac.compare_digest(cookie_token, header_token):
        return False
    if "." not in cookie_token:
        return False
    nonce, provided_sig = cookie_token.split(".", 1)
    if not nonce or not provided_sig:
        return False
    settings = get_settings()
    expected_sig = hmac.new(
        settings.csrf_secret_key.encode("utf-8"),
        nonce.encode("utf-8"),
        sha256,
    ).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)
