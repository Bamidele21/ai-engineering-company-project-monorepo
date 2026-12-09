"""Named, structured event contract for the chat WebSocket.

The envelope is ``{"event": "<name>", "data": {...}}``. Outbound builders use
the briefing's field names; ``generation_started``, ``generation_finalized``
and ``error`` are documented extras that keep ``generation_completed`` and
``token_chunk`` exactly as specified.
"""

from __future__ import annotations

from typing import Any, Sequence

from .models import ChatMessage

EVENT_USER_MESSAGE = "user_message"
EVENT_INTERRUPT_REQUESTED = "interrupt_requested"
EVENT_SESSION_SNAPSHOT = "session_snapshot"
EVENT_GENERATION_STARTED = "generation_started"
EVENT_TOKEN_CHUNK = "token_chunk"
EVENT_GENERATION_FINALIZED = "generation_finalized"
EVENT_GENERATION_COMPLETED = "generation_completed"
EVENT_GENERATION_INTERRUPTED = "generation_interrupted"
EVENT_ERROR = "error"

MAX_TEXT_LENGTH = 2000

INBOUND_EVENTS = frozenset({EVENT_USER_MESSAGE, EVENT_INTERRUPT_REQUESTED})


class ChatProtocolError(ValueError):
    """A recoverable inbound-frame error, reported as an ``error`` event."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def envelope(event: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"event": event, "data": data}


def token_chunk_payload(
    *, session_id: str, token: str, sequence: int
) -> dict[str, Any]:
    return {"session_id": session_id, "token": token, "sequence": sequence}


def generation_started_payload(
    *, session_id: str, message_id: str
) -> dict[str, Any]:
    return {"session_id": session_id, "message_id": message_id}


def generation_finalized_payload(
    *,
    session_id: str,
    message_id: str,
    answer: str,
    replaced: bool,
    memory_proposal: dict[str, Any] | None,
    memory_decision: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "message_id": message_id,
        "answer": answer,
        "replaced": replaced,
        "memory_proposal": memory_proposal,
        "memory_decision": memory_decision,
    }


def generation_completed_payload(
    *, session_id: str, message_id: str
) -> dict[str, Any]:
    return {"session_id": session_id, "message_id": message_id}


def generation_interrupted_payload(
    *, session_id: str, message_id: str
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "message_id": message_id,
        "status": "interrupted",
    }


def session_snapshot_payload(
    *, session_id: str, messages: Sequence[ChatMessage]
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "messages": [message.model_dump(mode="json") for message in messages],
    }


def user_message_payload(*, session_id: str, text: str) -> dict[str, Any]:
    return {"session_id": session_id, "text": text}


def error_payload(*, session_id: str, code: str, detail: str) -> dict[str, Any]:
    return {"session_id": session_id, "code": code, "detail": detail}


def _required_string(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ChatProtocolError(
            "invalid_frame", f"data.{key} must be a non-empty string"
        )
    return value.strip()


def _bounded_text(value: Any, *, code: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ChatProtocolError(code, f"data.{field} must not be blank")
    cleaned = value.strip()
    if len(cleaned) > MAX_TEXT_LENGTH:
        raise ChatProtocolError(
            "message_too_long",
            f"data.{field} must be at most {MAX_TEXT_LENGTH} characters",
        )
    return cleaned


def parse_client_event(raw: Any) -> tuple[str, dict[str, Any]]:
    """Validate an inbound frame and return ``(event, normalised_data)``."""

    if not isinstance(raw, dict):
        raise ChatProtocolError("invalid_frame", "frame must be a JSON object")

    event = raw.get("event")
    data = raw.get("data")
    if not isinstance(event, str) or not isinstance(data, dict):
        raise ChatProtocolError(
            "invalid_frame", "frame must contain event and data objects"
        )
    if event not in INBOUND_EVENTS:
        raise ChatProtocolError("unknown_event", f"unsupported event: {event}")

    session_id = _required_string(data, "session_id")

    if event == EVENT_USER_MESSAGE:
        text = _bounded_text(
            data.get("text"), code="empty_message", field="text"
        )
        return event, {"session_id": session_id, "text": text}

    new_input = _bounded_text(
        data.get("new_input"), code="empty_new_input", field="new_input"
    )
    return event, {"session_id": session_id, "new_input": new_input}


__all__ = [
    "ChatProtocolError",
    "EVENT_ERROR",
    "EVENT_GENERATION_COMPLETED",
    "EVENT_GENERATION_FINALIZED",
    "EVENT_GENERATION_INTERRUPTED",
    "EVENT_GENERATION_STARTED",
    "EVENT_INTERRUPT_REQUESTED",
    "EVENT_SESSION_SNAPSHOT",
    "EVENT_TOKEN_CHUNK",
    "EVENT_USER_MESSAGE",
    "MAX_TEXT_LENGTH",
    "envelope",
    "error_payload",
    "generation_completed_payload",
    "generation_finalized_payload",
    "generation_interrupted_payload",
    "generation_started_payload",
    "parse_client_event",
    "session_snapshot_payload",
    "token_chunk_payload",
    "user_message_payload",
]
