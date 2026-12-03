"""Fernet encryption for stored credentials and HMAC signature verification for sync agent."""

from __future__ import annotations

import hashlib
import hmac
import time

from cryptography.fernet import Fernet, InvalidToken

from shared.config import get_settings


def _get_fernet() -> Fernet:
    key = get_settings().credential_encryption_key.encode("utf-8")
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret string using Fernet (AES-128-CBC + HMAC-SHA256)."""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a Fernet-encrypted secret string."""
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt credential with configured key") from exc


def sign_agent_request(
    *,
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    body_bytes: bytes,
) -> str:
    """Compute HMAC-SHA256 signature for sync agent requests."""
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    canonical = f"{method.upper()}\n{path}\n{timestamp}\n{body_hash}".encode()
    return hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def verify_agent_signature(
    *,
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    body_bytes: bytes,
    provided_signature: str,
    max_skew_seconds: int = 300,
) -> bool:
    """Verify sync agent HMAC-SHA256 signature within replay timestamp window."""
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > max_skew_seconds:
        return False
    expected = sign_agent_request(
        secret=secret,
        method=method,
        path=path,
        timestamp=timestamp,
        body_bytes=body_bytes,
    )
    return hmac.compare_digest(expected, provided_signature)
