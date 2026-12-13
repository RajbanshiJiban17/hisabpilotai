"""Zero-hallucination bilingual Copilot API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from apps.api.deps import require_csrf, require_permission
from services.ai_assistant.chatbot import answer_chatbot_query, execute_chatbot_action
from shared.db.models.core import User
from shared.db.session import get_db
from shared.schemas.assistant import (
    ChatbotActionRequest,
    ChatbotActionResponse,
    ChatbotQueryRequest,
    ChatbotQueryResponse,
)
from shared.security.rbac import Permission

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])


@router.post("/chat", response_model=ChatbotQueryResponse, dependencies=[Depends(require_csrf)])
def chat_with_copilot(
    payload: ChatbotQueryRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.DASHBOARD_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ChatbotQueryResponse:
    return answer_chatbot_query(db, user=current_user, payload=payload)


@router.post(
    "/action",
    response_model=ChatbotActionResponse,
    dependencies=[Depends(require_csrf)],
)
def run_copilot_action(
    payload: ChatbotActionRequest,
    current_user: Annotated[User, Depends(require_permission(Permission.DASHBOARD_READ))],
    db: Annotated[Session, Depends(get_db)],
) -> ChatbotActionResponse:
    try:
        return execute_chatbot_action(db, user=current_user, payload=payload)
    except PermissionError as err:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
