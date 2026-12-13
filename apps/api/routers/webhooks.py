"""Provider-signature-verified delivery webhook endpoints (WhatsApp, SMS, Email, Mock)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from services.messaging.orchestrator import process_delivery_webhook
from shared.db.session import get_db
from shared.schemas.messaging import WebhookEventPayload, WebhookProcessResponse

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


MAX_WEBHOOK_BYTES = 1024 * 1024  # 1 MiB


@router.post("/{provider_name}/delivery", response_model=WebhookProcessResponse)
async def handle_delivery_webhook(
    provider_name: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    x_webhook_signature: Annotated[str | None, Header(alias="X-Webhook-Signature")] = None,
    x_hub_signature_256: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
) -> WebhookProcessResponse:
    raw_body = await request.body()
    if len(raw_body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Webhook payload exceeds 1 MiB limit",
        )
    try:
        payload = WebhookEventPayload.model_validate_json(raw_body)
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid webhook payload: {err}",
        ) from err

    sig = x_webhook_signature or x_hub_signature_256
    try:
        return process_delivery_webhook(
            db,
            provider_name=provider_name,
            raw_body=raw_body,
            signature_header=sig,
            payload=payload,
        )
    except PermissionError as err:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(err)) from err
