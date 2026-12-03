"""Local BUSY Desktop export folder sync agent (Windows service / Linux systemd).

Reads BUSY Excel/CSV exports in strictly read-only mode, computes SHA-256 checksums,
and signs API requests with per-installation API key + HMAC-SHA256.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from shared.security.encryption import sign_agent_request
from shared.security.logging import configure_logging, get_logger

logger = get_logger("hisabpilot.sync_agent")


@dataclass(frozen=True)
class AgentConfig:
    api_base_url: str
    company_id: int
    key_id: str
    hmac_secret: str
    watch_dir: Path
    archive_dir: Path
    poll_seconds: int = 30

    @classmethod
    def from_env(cls) -> AgentConfig:
        return cls(
            api_base_url=os.environ.get("SYNC_AGENT_API_URL", "http://localhost:8000/api/v1"),
            company_id=int(os.environ.get("SYNC_AGENT_COMPANY_ID", "1")),
            key_id=os.environ["SYNC_AGENT_KEY_ID"],
            hmac_secret=os.environ["SYNC_AGENT_HMAC_SECRET"],
            watch_dir=Path(os.environ.get("SYNC_AGENT_WATCH_DIR", "./exports/incoming")),
            archive_dir=Path(os.environ.get("SYNC_AGENT_ARCHIVE_DIR", "./exports/archive")),
            poll_seconds=int(os.environ.get("SYNC_AGENT_POLL_SECONDS", "30")),
        )


def compute_file_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_signed_headers(
    *,
    config: AgentConfig,
    method: str,
    path: str,
    body_bytes: bytes,
) -> dict[str, str]:
    timestamp = str(int(time.time()))
    signature = sign_agent_request(
        secret=config.hmac_secret,
        method=method,
        path=path,
        timestamp=timestamp,
        body_bytes=body_bytes,
    )
    return {
        "X-Agent-Key-Id": config.key_id,
        "X-Agent-Timestamp": timestamp,
        "X-Agent-Signature": signature,
    }


def check_api_health(config: AgentConfig) -> bool:
    base = config.api_base_url.removesuffix("/api/v1")
    try:
        resp = httpx.get(f"{base}/health", timeout=5.0)
        return resp.status_code == 200
    except httpx.HTTPError as exc:
        logger.warning("sync_agent_health_failed", error=str(exc))
        return False


def main() -> None:
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
    config = AgentConfig.from_env()
    config.watch_dir.mkdir(parents=True, exist_ok=True)
    config.archive_dir.mkdir(parents=True, exist_ok=True)
    logger.info("sync_agent_started", watch_dir=str(config.watch_dir))
    while True:
        check_api_health(config)
        time.sleep(config.poll_seconds)


if __name__ == "__main__":
    main()
