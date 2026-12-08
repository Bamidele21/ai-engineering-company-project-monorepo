"""Contracts and in-memory entities for the WebSocket chat."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

AGENT_ID = "first_line_support"
"""The only agent this WebSocket contract serves (Part 2 briefing)."""

ChatSessionStatus = Literal["active", "interrupted", "closed"]
ChatMessageStatus = Literal["streaming", "completed", "interrupted", "failed"]


def utc_now() -> datetime:
    """Timezone-aware timestamps, serialized to ISO-8601 on the wire."""

    return datetime.now(timezone.utc)


def new_session_id() -> str:
    return f"chat_{uuid4().hex[:12]}"


def new_message_id() -> str:
    return f"msg_{uuid4().hex[:12]}"


def new_generation_id() -> str:
    return f"gen_{uuid4().hex[:12]}"


class ChatSession(BaseModel):
    """The briefing's ChatSession entity."""

    session_id: str
    agent_id: Literal["first_line_support"] = AGENT_ID
    user_id: str
    client_id: str
    status: ChatSessionStatus = "active"
    created_at: datetime = Field(default_factory=utc_now)


class ChatMessage(BaseModel):
    """One transcript entry; assistant entries carry the token sequence."""

    message_id: str
    role: Literal["user", "assistant"]
    text: str = ""
    status: ChatMessageStatus = "completed"
    sequence: int = 0
    created_at: datetime = Field(default_factory=utc_now)
    memory_proposal: dict[str, Any] | None = None
    memory_decision: dict[str, Any] | None = None


class CreateChatSessionRequest(BaseModel):
    agent_id: Literal["first_line_support"] = AGENT_ID
    client_id: str | None = Field(default=None, max_length=128)


class Generation:
    """One in-flight assistant turn, owned by the hub."""

    __slots__ = (
        "abort_event",
        "generation_id",
        "message_id",
        "run_id",
        "sequence",
        "streamed_text",
    )

    def __init__(self, *, generation_id: str, message_id: str) -> None:
        self.generation_id = generation_id
        self.message_id = message_id
        self.run_id: str | None = None
        self.sequence = 0
        self.streamed_text = ""
        self.abort_event = threading.Event()


__all__ = [
    "AGENT_ID",
    "ChatMessage",
    "ChatMessageStatus",
    "ChatSession",
    "ChatSessionStatus",
    "CreateChatSessionRequest",
    "Generation",
    "new_generation_id",
    "new_message_id",
    "new_session_id",
    "utc_now",
]
