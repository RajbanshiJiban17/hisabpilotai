"""Local BUSY Desktop export folder sync agent (Windows service / Linux systemd).

Reads BUSY Excel/CSV exports in strictly read-only mode, detects changes via
watchdog + daily 02:00 Asia/Kathmandu schedule with missed-run recovery,
computes SHA-256 checksums, retries with exponential backoff, and signs API
requests using a per-installation API key + HMAC-SHA256 signature.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from datetime import time as dt_time
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from shared.security.encryption import sign_agent_request
from shared.security.logging import configure_logging, get_logger

logger = get_logger("hisabpilot.sync_agent")

DATASET_PRIORITY: dict[str, int] = {
    "party": 1,
    "contact": 2,
    "invoice": 3,
    "receipt": 4,
    "adjustment": 5,
}


@dataclass(frozen=True)
class AgentConfig:
    api_base_url: str
    company_id: int
    key_id: str
    hmac_secret: str
    watch_dir: Path
    archive_dir: Path
    state_file: Path = Path("./exports/.sync_agent_state.json")
    schedule_time: str = "02:00"
    timezone: str = "Asia/Kathmandu"
    poll_seconds: int = 30
    max_retries: int = 3
    retry_base_seconds: float = 1.0

    @classmethod
    def from_env(cls) -> AgentConfig:
        return cls(
            api_base_url=os.environ.get("SYNC_AGENT_API_URL", "http://localhost:8000/api/v1"),
            company_id=int(os.environ.get("SYNC_AGENT_COMPANY_ID", "1")),
            key_id=os.environ["SYNC_AGENT_KEY_ID"],
            hmac_secret=os.environ["SYNC_AGENT_HMAC_SECRET"],
            watch_dir=Path(os.environ.get("SYNC_AGENT_WATCH_DIR", "./exports/incoming")),
            archive_dir=Path(os.environ.get("SYNC_AGENT_ARCHIVE_DIR", "./exports/archive")),
            state_file=Path(
                os.environ.get("SYNC_AGENT_STATE_FILE", "./exports/.sync_agent_state.json")
            ),
            schedule_time=os.environ.get("SYNC_AGENT_SCHEDULE_TIME", "02:00"),
            timezone=os.environ.get("APP_TIMEZONE", "Asia/Kathmandu"),
            poll_seconds=int(os.environ.get("SYNC_AGENT_POLL_SECONDS", "30")),
            max_retries=int(os.environ.get("SYNC_AGENT_MAX_RETRIES", "3")),
            retry_base_seconds=float(os.environ.get("SYNC_AGENT_RETRY_BASE_SECONDS", "1.0")),
        )


@dataclass
class AgentState:
    last_scheduled_run_date: str | None = None
    last_heartbeat_utc: str | None = None
    uploaded_checksums: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> AgentState:
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                last_scheduled_run_date=raw.get("last_scheduled_run_date"),
                last_heartbeat_utc=raw.get("last_heartbeat_utc"),
                uploaded_checksums=dict(raw.get("uploaded_checksums") or {}),
            )
        except (OSError, json.JSONDecodeError):
            return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        payload = {
            "last_scheduled_run_date": self.last_scheduled_run_date,
            "last_heartbeat_utc": self.last_heartbeat_utc,
            "uploaded_checksums": self.uploaded_checksums,
        }
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)


def compute_file_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def infer_dataset_type(file_path: Path) -> str | None:
    name = file_path.name.lower()
    if name.startswith("~$") or file_path.suffix.lower() not in {".csv", ".xlsx"}:
        return None
    if "party" in name or "ledger" in name:
        return "party"
    if "contact" in name:
        return "contact"
    if "invoice" in name or "outstanding" in name or "sales" in name:
        return "invoice"
    if "receipt" in name or "payment" in name:
        return "receipt"
    if "credit" in name or "adjustment" in name or "debit" in name:
        return "adjustment"
    return None


def is_scheduled_run_due(
    *,
    now_utc: datetime,
    schedule_time: str,
    timezone_name: str,
    state: AgentState,
) -> bool:
    """Return True if today's scheduled run passed and hasn't completed yet (missed-run safe)."""
    tz = ZoneInfo(timezone_name)
    now_local = now_utc.astimezone(tz)
    hour_s, min_s = schedule_time.split(":", 1)
    sched_dt = datetime.combine(now_local.date(), dt_time(int(hour_s), int(min_s)), tzinfo=tz)
    today_key = now_local.date().isoformat()
    return now_local >= sched_dt and state.last_scheduled_run_date != today_key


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


def _send_signed_request(
    *,
    client: httpx.Client,
    config: AgentConfig,
    method: str,
    url: str,
    json_body: dict[str, object] | None = None,
    data: dict[str, str] | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
) -> httpx.Response:
    req = client.build_request(method, url, json=json_body, data=data, files=files)
    raw_body = req.content
    parsed_path = urlparse(str(req.url)).path
    headers = build_signed_headers(
        config=config,
        method=method,
        path=parsed_path,
        body_bytes=raw_body,
    )
    for k, v in headers.items():
        req.headers[k] = v
    return client.send(req)


def send_heartbeat(
    *,
    config: AgentConfig,
    pending_files_count: int,
    client: httpx.Client | None = None,
) -> bool:
    url = f"{config.api_base_url.rstrip('/')}/imports/agent/heartbeat"
    own_client = client is None
    active_client = client or httpx.Client(timeout=10.0)
    try:
        resp = _send_signed_request(
            client=active_client,
            config=config,
            method="POST",
            url=url,
            json_body={
                "agent_version": "0.2.0",
                "watched_dir_ok": config.watch_dir.exists(),
                "pending_files_count": pending_files_count,
            },
        )
        return resp.status_code == 200
    except httpx.HTTPError as exc:
        logger.warning("sync_agent_heartbeat_failed", error=str(exc))
        return False
    finally:
        if own_client:
            active_client.close()


def upload_file_with_retry(
    *,
    config: AgentConfig,
    file_path: Path,
    dataset_type: str,
    client: httpx.Client | None = None,
) -> dict[str, object] | None:
    url = f"{config.api_base_url.rstrip('/')}/imports/agent/upload"
    file_bytes = file_path.read_bytes()
    mime = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if file_path.suffix.lower() == ".xlsx"
        else "text/csv"
    )
    own_client = client is None
    active_client = client or httpx.Client(timeout=30.0)

    try:
        for attempt in range(config.max_retries):
            try:
                resp = _send_signed_request(
                    client=active_client,
                    config=config,
                    method="POST",
                    url=url,
                    data={"dataset_type": dataset_type},
                    files={"file": (file_path.name, file_bytes, mime)},
                )
                if resp.status_code in {200, 201}:
                    result: dict[str, object] = resp.json()
                    return result
                if 400 <= resp.status_code < 500:
                    logger.error(
                        "sync_agent_upload_rejected",
                        filename=file_path.name,
                        status_code=resp.status_code,
                    )
                    return None
            except httpx.HTTPError as exc:
                logger.warning(
                    "sync_agent_upload_retry",
                    filename=file_path.name,
                    attempt=attempt + 1,
                    error=str(exc),
                )
            if attempt + 1 < config.max_retries:
                time.sleep(config.retry_base_seconds * (2**attempt))
        return None
    finally:
        if own_client:
            active_client.close()


def scan_and_sync_once(
    *,
    config: AgentConfig,
    state: AgentState,
    client: httpx.Client | None = None,
    now_utc: datetime | None = None,
) -> list[str]:
    """Scan watched folder, upload unseen/changed exports in dependency order, persist state."""
    now = now_utc or datetime.now(UTC)
    config.watch_dir.mkdir(parents=True, exist_ok=True)
    config.archive_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[tuple[int, Path, str, str]] = []
    for path in sorted(config.watch_dir.iterdir()):
        if not path.is_file():
            continue
        dataset_type = infer_dataset_type(path)
        if dataset_type is None:
            continue
        checksum = compute_file_sha256(path)
        if state.uploaded_checksums.get(path.name) == checksum:
            continue
        candidates.append((DATASET_PRIORITY.get(dataset_type, 99), path, dataset_type, checksum))

    candidates.sort(key=lambda item: (item[0], item[1].name))
    uploaded_files: list[str] = []

    for _, path, dataset_type, checksum in candidates:
        res = upload_file_with_retry(
            config=config,
            file_path=path,
            dataset_type=dataset_type,
            client=client,
        )
        if res is not None:
            state.uploaded_checksums[path.name] = checksum
            uploaded_files.append(path.name)
            state.save(config.state_file)

    if is_scheduled_run_due(
        now_utc=now,
        schedule_time=config.schedule_time,
        timezone_name=config.timezone,
        state=state,
    ):
        tz = ZoneInfo(config.timezone)
        state.last_scheduled_run_date = now.astimezone(tz).date().isoformat()
        state.save(config.state_file)

    if send_heartbeat(
        config=config,
        pending_files_count=max(0, len(candidates) - len(uploaded_files)),
        client=client,
    ):
        state.last_heartbeat_utc = now.isoformat()
        state.save(config.state_file)

    return uploaded_files


class _ExportFolderHandler(FileSystemEventHandler):
    def __init__(self, wake_event: threading.Event) -> None:
        self._wake_event = wake_event

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._wake_event.set()

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._wake_event.set()


def main() -> None:
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
    config = AgentConfig.from_env()
    config.watch_dir.mkdir(parents=True, exist_ok=True)
    config.archive_dir.mkdir(parents=True, exist_ok=True)
    state = AgentState.load(config.state_file)

    wake_event = threading.Event()
    observer = Observer()
    observer.schedule(_ExportFolderHandler(wake_event), str(config.watch_dir), recursive=False)
    observer.start()
    logger.info("sync_agent_started", watch_dir=str(config.watch_dir))

    try:
        while True:
            now = datetime.now(UTC)
            if wake_event.is_set() or is_scheduled_run_due(
                now_utc=now,
                schedule_time=config.schedule_time,
                timezone_name=config.timezone,
                state=state,
            ):
                wake_event.clear()
                scan_and_sync_once(config=config, state=state, now_utc=now)
            else:
                send_heartbeat(config=config, pending_files_count=0)
            wake_event.wait(timeout=float(config.poll_seconds))
    finally:
        observer.stop()
        observer.join()


if __name__ == "__main__":
    main()
