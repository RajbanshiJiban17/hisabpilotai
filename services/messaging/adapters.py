"""Channel adapters (Mock sandbox, SMTP/SES Email, SMS, WhatsApp) & webhook verification."""

from __future__ import annotations

import hashlib
import hmac
import json
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.db.models.core import ProviderCredential
from shared.db.models.enums import ChannelType, DeliveryEventStatus, LanguageCode, SendMode
from shared.security.audit import AuditService
from shared.security.encryption import decrypt_secret, encrypt_secret
from shared.security.ssrf import sanitize_header_value, validate_external_url, validate_smtp_host


@dataclass(frozen=True)
class ProviderSendRequest:
    notification_id: int
    company_id: int
    channel: ChannelType
    recipient: str
    subject: str | None
    body: str
    idempotency_key: str
    language: LanguageCode


@dataclass(frozen=True)
class ProviderSendResult:
    provider_name: str
    provider_reference: str | None
    delivery_status: DeliveryEventStatus
    raw_summary: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False


class ChannelAdapter(Protocol):
    """Unified channel provider interface across mock, email, SMS, and WhatsApp."""

    provider_name: str

    def send(
        self,
        request: ProviderSendRequest,
        *,
        effective_send_mode: SendMode,
    ) -> ProviderSendResult:
        """Dispatch a reminder or record a sandbox/dry-run event without leaking secrets."""
        ...


def sign_webhook_payload(secret: str, body_bytes: bytes) -> str:
    """Compute HMAC-SHA256 webhook signature header (`sha256=<hex>`)."""
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(
    *,
    secret: str,
    body_bytes: bytes,
    provided_signature: str | None,
) -> bool:
    """Verify HMAC-SHA256 webhook signature supporting raw hex or `sha256=<hex>` format."""
    if not provided_signature:
        return False
    sig = provided_signature.strip()
    if sig.lower().startswith("sha256="):
        sig = sig.split("=", 1)[1].strip()
    expected = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig.lower())


def normalize_provider_status(raw_status: str) -> DeliveryEventStatus:
    """Map provider callback statuses safely; unknown/ambiguous NEVER becomes DELIVERED."""
    val = raw_status.strip().lower()
    if val in {"delivered", "read", "completed", "success"}:
        return DeliveryEventStatus.DELIVERED
    if val in {"sent", "dispatched", "submitted"}:
        return DeliveryEventStatus.SENT
    if val in {"accepted", "queued", "enqueued"}:
        return DeliveryEventStatus.ACCEPTED
    if val in {"failed", "bounced", "undeliverable", "rejected", "error", "expired"}:
        return DeliveryEventStatus.FAILED
    return DeliveryEventStatus.UNKNOWN


def _build_sandbox_summary(
    request: ProviderSendRequest,
    *,
    mode_label: str,
    provider_reference: str,
) -> dict[str, Any]:
    return {
        "mode": mode_label,
        "sandbox_inbox": True,
        "channel": request.channel.value,
        "recipient": request.recipient,
        "subject": request.subject,
        "body": request.body,
        "language": request.language.value,
        "idempotency_key": request.idempotency_key,
        "provider_reference": provider_reference,
    }


class DryRunNoopAdapter:
    """Zero-egress dry-run adapter logging rendered snapshot cleanly."""

    provider_name = "dry_run_simulator"

    def send(
        self,
        request: ProviderSendRequest,
        *,
        effective_send_mode: SendMode,
    ) -> ProviderSendResult:
        ref = f"dryrun-{request.channel.value}-{request.idempotency_key[:12]}"
        return ProviderSendResult(
            provider_name=self.provider_name,
            provider_reference=ref,
            delivery_status=DeliveryEventStatus.ACCEPTED,
            raw_summary=_build_sandbox_summary(
                request, mode_label=effective_send_mode.value, provider_reference=ref
            ),
        )


class MockProviderAdapter:
    """Zero-egress Sandbox Inbox adapter supporting deterministic test hooks."""

    provider_name = "mock_sandbox"

    def send(
        self,
        request: ProviderSendRequest,
        *,
        effective_send_mode: SendMode,
    ) -> ProviderSendResult:
        ref = f"mock-{request.channel.value}-{request.idempotency_key[:12]}"
        return ProviderSendResult(
            provider_name=self.provider_name,
            provider_reference=ref,
            delivery_status=DeliveryEventStatus.SENT,
            raw_summary=_build_sandbox_summary(
                request, mode_label=effective_send_mode.value, provider_reference=ref
            ),
        )


class EmailSMTPAdapter:
    """Real SMTP / Amazon SES SMTP-compatible adapter with strict sandbox/dry-run isolation."""

    provider_name = "smtp_email"

    def __init__(
        self,
        *,
        host: str = "",
        port: int = 587,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        from_email: str = "no-reply@hisabpilot.local",
    ) -> None:
        settings = get_settings()
        self.host = host or settings.smtp_host
        self.port = port or settings.smtp_port
        self.username = username or settings.smtp_username
        self.password = password or settings.smtp_password
        self.use_tls = use_tls
        self.from_email = from_email or settings.smtp_from_email

    def send(
        self,
        request: ProviderSendRequest,
        *,
        effective_send_mode: SendMode,
    ) -> ProviderSendResult:
        if effective_send_mode != SendMode.LIVE:
            return MockProviderAdapter().send(request, effective_send_mode=effective_send_mode)

        if not self.host:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.FAILED,
                error_code="SMTP_NOT_CONFIGURED",
                error_message="SMTP host is not configured for live email delivery",
                retryable=False,
            )

        try:
            clean_host = validate_smtp_host(self.host)
            clean_recipient = sanitize_header_value(request.recipient, field_name="recipient")
            clean_subject = sanitize_header_value(
                request.subject or "Payment Reminder", field_name="subject"
            )
            clean_from = sanitize_header_value(self.from_email, field_name="from_email")
        except ValueError as err:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.FAILED,
                error_code="INVALID_SMTP_CONFIG_OR_HEADER",
                error_message=str(err)[:300],
                retryable=False,
            )

        msg = EmailMessage()
        msg["From"] = clean_from
        msg["To"] = clean_recipient
        msg["Subject"] = clean_subject
        msg_id = f"<hisabpilot-{request.idempotency_key[:24]}@hisabpilot.local>"
        msg["Message-ID"] = msg_id
        msg["X-Idempotency-Key"] = request.idempotency_key
        msg.set_content(request.body)

        try:
            if self.port == 465:
                with smtplib.SMTP_SSL(clean_host, self.port, timeout=15) as server:
                    if self.username and self.password:
                        server.login(self.username, self.password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(clean_host, self.port, timeout=15) as server:
                    if self.use_tls:
                        server.starttls()
                    if self.username and self.password:
                        server.login(self.username, self.password)
                    server.send_message(msg)
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=msg_id,
                delivery_status=DeliveryEventStatus.SENT,
                raw_summary={
                    "mode": "live",
                    "channel": "email",
                    "recipient": request.recipient,
                    "message_id": msg_id,
                },
            )
        except smtplib.SMTPResponseException as err:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.FAILED,
                error_code=f"SMTP_{err.smtp_code}",
                error_message=str(err.smtp_error)[:450],
                retryable=400 <= err.smtp_code < 500,
            )
        except (TimeoutError, smtplib.SMTPServerDisconnected, OSError) as err:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.UNKNOWN,
                error_code="SMTP_TIMEOUT_OR_TRANSIENT",
                error_message=str(err)[:450],
                retryable=True,
            )


class _HTTPWebhookGatewayAdapter:
    """Shared HTTPS gateway adapter for SMS & WhatsApp APIs with strict sandbox isolation."""

    def __init__(
        self,
        *,
        provider_name: str,
        endpoint_url: str = "",
        api_token: str = "",
        sender_id: str = "",
        account_sid: str = "",
    ) -> None:
        self.provider_name = provider_name
        self.endpoint_url = endpoint_url.strip()
        self.api_token = api_token
        self.sender_id = sender_id.strip()
        self.account_sid = account_sid.strip()

    @staticmethod
    def _nepal_local_digits(recipient: str) -> str:
        digits = "".join(ch for ch in recipient if ch.isdigit())
        if digits.startswith("977") and len(digits) == 13:
            return digits[3:]
        return digits

    def _build_provider_request(
        self, request: ProviderSendRequest
    ) -> tuple[
        dict[str, str], dict[str, Any] | None, dict[str, str] | None, tuple[str, str] | None
    ]:
        pname = self.provider_name.strip().lower()
        clean_recipient = sanitize_header_value(request.recipient, field_name="recipient")
        if pname in {"meta_whatsapp", "whatsapp_cloud"}:
            digits = "".join(ch for ch in clean_recipient if ch.isdigit())
            return (
                {
                    "Authorization": f"Bearer {self.api_token}",
                    "Content-Type": "application/json",
                },
                {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": digits or clean_recipient,
                    "type": "text",
                    "text": {"preview_url": False, "body": request.body},
                },
                None,
                None,
            )
        if pname == "sparrow_sms":
            return (
                {"Content-Type": "application/json"},
                {
                    "token": self.api_token,
                    "from": self.sender_id or "TheAlert",
                    "to": self._nepal_local_digits(clean_recipient),
                    "text": request.body,
                },
                None,
                None,
            )
        if pname == "aakash_sms":
            return (
                {"Content-Type": "application/json"},
                {
                    "auth_token": self.api_token,
                    "to": self._nepal_local_digits(clean_recipient),
                    "text": request.body,
                },
                None,
                None,
            )
        if pname in {"twilio_sms", "twilio_whatsapp"}:
            to_val = (
                f"whatsapp:{clean_recipient}"
                if pname == "twilio_whatsapp" and not clean_recipient.startswith("whatsapp:")
                else clean_recipient
            )
            from_val = (
                f"whatsapp:{self.sender_id}"
                if pname == "twilio_whatsapp"
                and self.sender_id
                and not self.sender_id.startswith("whatsapp:")
                else self.sender_id
            )
            sid = self.account_sid or self.sender_id
            return (
                {},
                None,
                {"To": to_val, "From": from_val, "Body": request.body},
                (sid, self.api_token),
            )
        return (
            {
                "Authorization": f"Bearer {self.api_token}",
                "Idempotency-Key": request.idempotency_key,
                "Content-Type": "application/json",
            },
            {
                "to": clean_recipient,
                "sender_id": self.sender_id,
                "channel": request.channel.value,
                "language": request.language.value,
                "body": request.body,
                "idempotency_key": request.idempotency_key,
            },
            None,
            None,
        )

    def send(
        self,
        request: ProviderSendRequest,
        *,
        effective_send_mode: SendMode,
    ) -> ProviderSendResult:
        if effective_send_mode != SendMode.LIVE:
            return MockProviderAdapter().send(request, effective_send_mode=effective_send_mode)

        if not self.endpoint_url or not self.api_token:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.FAILED,
                error_code="PROVIDER_NOT_CONFIGURED",
                error_message=f"{self.provider_name} endpoint or token is not configured",
                retryable=False,
            )

        try:
            safe_url = validate_external_url(
                self.endpoint_url, require_https=(get_settings().app_env == "production")
            )
            headers, json_payload, form_payload, basic_auth = self._build_provider_request(request)
        except ValueError as err:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.FAILED,
                error_code="SSRF_BLOCKED_ENDPOINT",
                error_message=str(err)[:300],
                retryable=False,
            )

        try:
            with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                if form_payload is not None and basic_auth is not None:
                    resp = client.post(
                        safe_url, headers=headers, data=form_payload, auth=basic_auth
                    )
                elif form_payload is not None:
                    resp = client.post(safe_url, headers=headers, data=form_payload)
                else:
                    resp = client.post(safe_url, headers=headers, json=json_payload)
            if resp.status_code >= 500 or resp.status_code == 429:
                return ProviderSendResult(
                    provider_name=self.provider_name,
                    provider_reference=None,
                    delivery_status=DeliveryEventStatus.UNKNOWN,
                    error_code=f"HTTP_{resp.status_code}",
                    error_message=resp.text[:300],
                    retryable=True,
                )
            if resp.status_code >= 400:
                return ProviderSendResult(
                    provider_name=self.provider_name,
                    provider_reference=None,
                    delivery_status=DeliveryEventStatus.FAILED,
                    error_code=f"HTTP_{resp.status_code}",
                    error_message=resp.text[:300],
                    retryable=False,
                )
            data = resp.json() if resp.content else {}
            messages_list = data.get("messages") if isinstance(data, dict) else None
            meta_msg_id = (
                messages_list[0].get("id")
                if isinstance(messages_list, list)
                and messages_list
                and isinstance(messages_list[0], dict)
                else None
            )
            ref = str(
                meta_msg_id
                or data.get("sid")
                or data.get("message_id")
                or data.get("id")
                or request.idempotency_key[:16]
            )
            status_norm = normalize_provider_status(str(data.get("status", "sent")))
            if status_norm == DeliveryEventStatus.DELIVERED:
                # Synchronous send responses never assert delivery without webhook confirmation
                status_norm = DeliveryEventStatus.SENT
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=ref,
                delivery_status=status_norm,
                raw_summary={"mode": "live", "http_status": resp.status_code, "provider_ref": ref},
            )
        except (httpx.TimeoutException, TimeoutError) as err:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.UNKNOWN,
                error_code="PROVIDER_TIMEOUT",
                error_message=str(err)[:450],
                retryable=True,
            )
        except httpx.HTTPError as err:
            return ProviderSendResult(
                provider_name=self.provider_name,
                provider_reference=None,
                delivery_status=DeliveryEventStatus.FAILED,
                error_code="HTTP_ERROR",
                error_message=str(err)[:450],
                retryable=True,
            )


class SMSGatewayAdapter(_HTTPWebhookGatewayAdapter):
    """SMS gateway adapter (SparrowSMS / AakashSMS / Twilio / HTTP webhook)."""

    def __init__(
        self,
        *,
        endpoint_url: str = "",
        api_token: str = "",
        sender_id: str = "HisabPilot",
        provider_name: str = "sms_gateway",
        account_sid: str = "",
    ) -> None:
        super().__init__(
            provider_name=provider_name,
            endpoint_url=endpoint_url,
            api_token=api_token,
            sender_id=sender_id,
            account_sid=account_sid,
        )


class WhatsAppBusinessAdapter(_HTTPWebhookGatewayAdapter):
    """WhatsApp Business Cloud API / BSP / Twilio adapter."""

    def __init__(
        self,
        *,
        endpoint_url: str = "",
        api_token: str = "",
        sender_id: str = "",
        provider_name: str = "whatsapp_business",
        account_sid: str = "",
    ) -> None:
        super().__init__(
            provider_name=provider_name,
            endpoint_url=endpoint_url,
            api_token=api_token,
            sender_id=sender_id,
            account_sid=account_sid,
        )


def _load_credential_payload(cred: ProviderCredential | None) -> dict[str, Any]:
    if cred is None:
        return {}
    try:
        raw = decrypt_secret(cred.encrypted_config)
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def resolve_channel_adapter(
    db: Session,
    *,
    company_id: int,
    channel: ChannelType,
    effective_send_mode: SendMode,
) -> ChannelAdapter:
    """Resolve safe channel adapter strictly respecting dry_run & sandbox isolation."""
    if effective_send_mode == SendMode.DRY_RUN:
        return DryRunNoopAdapter()
    if effective_send_mode == SendMode.SANDBOX:
        return MockProviderAdapter()

    cred = db.execute(
        select(ProviderCredential).where(
            ProviderCredential.company_id == company_id,
            ProviderCredential.channel == channel,
            ProviderCredential.is_active.is_(True),
        )
    ).scalar_one_or_none()
    cfg = _load_credential_payload(cred)
    pub = cfg.get("public", {}) if isinstance(cfg.get("public"), dict) else {}
    sec = cfg.get("secrets", {}) if isinstance(cfg.get("secrets"), dict) else {}

    if channel == ChannelType.EMAIL:
        return EmailSMTPAdapter(
            host=str(pub.get("host", "")),
            port=int(pub.get("port", 587) or 587),
            username=str(
                pub.get("username") or (pub.get("from_email") if sec.get("password") else "")
            ),
            password=str(sec.get("password", "")),
            use_tls=bool(pub.get("use_tls", True)),
            from_email=str(pub.get("from_email", "")),
        )
    if channel == ChannelType.SMS:
        return SMSGatewayAdapter(
            endpoint_url=str(pub.get("endpoint_url", "")),
            api_token=str(sec.get("api_token", "")),
            sender_id=str(pub.get("sender_id", "HisabPilot")),
            provider_name=cred.provider_name if cred else "sms_gateway",
            account_sid=str(pub.get("account_sid", "")),
        )
    if channel == ChannelType.WHATSAPP:
        return WhatsAppBusinessAdapter(
            endpoint_url=str(pub.get("endpoint_url", "")),
            api_token=str(sec.get("api_token", "")),
            sender_id=str(pub.get("phone_number_id") or pub.get("sender_id") or ""),
            provider_name=cred.provider_name if cred else "whatsapp_business",
            account_sid=str(pub.get("account_sid", "")),
        )
    return MockProviderAdapter()


def get_company_webhook_secret(db: Session, *, company_id: int, provider_name: str) -> str:
    """Return company-specific encrypted webhook secret if configured, else app fallback."""
    rows = list(
        db.execute(
            select(ProviderCredential).where(
                ProviderCredential.company_id == company_id,
                ProviderCredential.provider_name == provider_name,
                ProviderCredential.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        cfg = _load_credential_payload(row)
        sec = cfg.get("secrets", {}) if isinstance(cfg.get("secrets"), dict) else {}
        if sec.get("webhook_secret"):
            return str(sec["webhook_secret"])
    return get_settings().webhook_hmac_secret


def upsert_provider_credential(
    db: Session,
    *,
    company_id: int,
    channel: ChannelType,
    provider_name: str,
    is_active: bool,
    public_config: dict[str, Any],
    secret_config: dict[str, str],
    actor_user_id: int,
    actor_role: str,
) -> ProviderCredential:
    """Encrypt and store channel provider credentials cleanly without exposing secrets in audit."""
    if channel == ChannelType.NONE:
        raise ValueError("Cannot configure credentials for channel 'none'")
    if "endpoint_url" in public_config and str(public_config["endpoint_url"]).strip():
        validate_external_url(
            str(public_config["endpoint_url"]),
            require_https=(get_settings().app_env == "production"),
        )
    if "host" in public_config and str(public_config["host"]).strip():
        validate_smtp_host(str(public_config["host"]))
    existing = db.execute(
        select(ProviderCredential).where(
            ProviderCredential.company_id == company_id,
            ProviderCredential.channel == channel,
            ProviderCredential.provider_name == provider_name,
        )
    ).scalar_one_or_none()

    merged_secrets: dict[str, str] = {}
    if existing is not None:
        old_payload = _load_credential_payload(existing)
        if isinstance(old_payload.get("secrets"), dict):
            merged_secrets.update({str(k): str(v) for k, v in old_payload["secrets"].items() if v})
    for k, v in secret_config.items():
        if v.strip():
            merged_secrets[k] = v.strip()

    encrypted = encrypt_secret(json.dumps({"public": public_config, "secrets": merged_secrets}))
    if existing is None:
        existing = ProviderCredential(
            company_id=company_id,
            channel=channel,
            provider_name=provider_name,
            encrypted_config=encrypted,
            key_version=1,
            is_active=is_active,
        )
        db.add(existing)
    else:
        existing.encrypted_config = encrypted
        existing.key_version += 1
        existing.is_active = is_active

    db.flush()
    AuditService.record_event(
        db,
        company_id=company_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="provider_credential.upserted",
        entity_type="provider_credential",
        entity_id=existing.id,
        after={
            "channel": channel.value,
            "provider_name": provider_name,
            "is_active": is_active,
            "secret_keys": sorted(merged_secrets.keys()),
        },
    )
    db.commit()
    db.refresh(existing)
    return existing


def summarize_provider_credentials(db: Session, *, company_id: int) -> list[dict[str, Any]]:
    """Return provider credential summaries with all secrets redacted."""
    rows = list(
        db.execute(
            select(ProviderCredential)
            .where(ProviderCredential.company_id == company_id)
            .order_by(ProviderCredential.channel.asc(), ProviderCredential.provider_name.asc())
        )
        .scalars()
        .all()
    )
    summaries: list[dict[str, Any]] = []
    for row in rows:
        cfg = _load_credential_payload(row)
        pub = cfg.get("public", {}) if isinstance(cfg.get("public"), dict) else {}
        sec = cfg.get("secrets", {}) if isinstance(cfg.get("secrets"), dict) else {}
        summaries.append(
            {
                "channel": row.channel,
                "provider_name": row.provider_name,
                "is_active": row.is_active,
                "key_version": row.key_version,
                "has_secret": bool(sec),
                "public_config": pub,
                "updated_at": row.updated_at,
            }
        )
    return summaries
