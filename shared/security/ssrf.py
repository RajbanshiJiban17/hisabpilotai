"""SSRF and header-injection validation helpers for outbound provider/AI connections."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "mysql",
        "redis",
        "api",
        "dashboard",
    }
)


def sanitize_header_value(value: str, *, field_name: str = "header") -> str:
    """Reject CR/LF/NUL characters to prevent SMTP or HTTP header injection."""
    if any(ch in value for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Invalid control character in {field_name}")
    return value.strip()


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _check_host_not_internal(host: str) -> None:
    lower = host.strip().lower().rstrip(".")
    if not lower:
        raise ValueError("Host must not be empty")
    if lower in _BLOCKED_HOSTNAMES or lower.endswith((".localhost", ".local", ".internal")):
        raise ValueError(f"Blocked internal or metadata host: {host}")

    try:
        ip_obj = ipaddress.ip_address(lower)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_disallowed_ip(ip_obj):
            raise ValueError(f"Blocked private, loopback, or link-local IP: {host}")
        return

    # Best-effort DNS resolution guard: if host resolves in current environment, verify public IP.
    try:
        infos = socket.getaddrinfo(lower, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return

    for info in infos:
        addr_str = str(info[4][0]).split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if _is_disallowed_ip(resolved_ip):
            raise ValueError(f"Host '{host}' resolves to blocked internal IP '{addr_str}'")


def validate_external_url(raw_url: str, *, require_https: bool = False) -> str:
    """Validate outbound HTTP(S) URL against SSRF, credentials-in-URL, and unsafe schemes."""
    cleaned = sanitize_header_value(raw_url, field_name="endpoint_url")
    if not cleaned:
        raise ValueError("Endpoint URL must not be empty")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme '{scheme}'; only https/http allowed")
    if require_https and scheme != "https":
        raise ValueError("HTTPS is required for production outbound endpoints")
    if parsed.username or parsed.password:
        raise ValueError("Embedded credentials in URL are not allowed")
    if not parsed.hostname:
        raise ValueError("URL must include a valid hostname")
    if parsed.port is not None and not (1 <= parsed.port <= 65535):
        raise ValueError("URL port out of range")

    _check_host_not_internal(parsed.hostname)
    return cleaned


def validate_smtp_host(raw_host: str) -> str:
    """Validate SMTP server hostname against header injection and internal/metadata SSRF."""
    cleaned = sanitize_header_value(raw_host, field_name="smtp_host")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("SMTP host must not contain whitespace")
    if "://" in cleaned or "/" in cleaned:
        raise ValueError("SMTP host must be a bare hostname or IP, not a URL")
    _check_host_not_internal(cleaned)
    return cleaned
