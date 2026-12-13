"""Pydantic v2 schemas for the SQL-grounded bilingual HisabPilot Copilot."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from shared.db.models.enums import LanguageCode
from shared.schemas.common import APIModel


class ChatHistoryTurn(APIModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatbotQueryRequest(APIModel):
    message: str = Field(min_length=1, max_length=1000)
    language: Literal["auto", "en", "ne"] = "auto"
    history: list[ChatHistoryTurn] = Field(default_factory=list, max_length=12)
    context_party_id: int | None = Field(default=None, ge=1)


class ChatbotCardRow(APIModel):
    title: str
    subtitle: str | None = None
    amount_npr: str | None = None
    badge: str | None = None
    badge_tone: Literal["neutral", "good", "warn", "danger"] = "neutral"
    href: str | None = None
    party_id: int | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class ChatbotActionSuggestion(APIModel):
    action_id: Literal[
        "resume_and_run_queue",
        "queue_party_reminder",
        "open_link",
    ]
    label: str
    description: str
    href: str | None = None
    party_id: int | None = None
    requires_permission: str | None = None
    allowed_for_user: bool = True


class ChatbotQueryResponse(APIModel):
    intent: str
    language: LanguageCode
    reply: str
    facts_used: dict[str, Any] = Field(default_factory=dict)
    cards: list[ChatbotCardRow] = Field(default_factory=list)
    recommended_actions: list[ChatbotActionSuggestion] = Field(default_factory=list)
    quick_prompts: list[str] = Field(default_factory=list)
    active_party_id: int | None = None
    grounded: bool = True
    generated_at: datetime


class ChatbotActionRequest(APIModel):
    action_id: Literal["resume_and_run_queue", "queue_party_reminder"]
    party_id: int | None = Field(default=None, ge=1)
    language: LanguageCode = LanguageCode.EN


class ChatbotActionResponse(APIModel):
    action_id: str
    ok: bool
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    executed_at: datetime
