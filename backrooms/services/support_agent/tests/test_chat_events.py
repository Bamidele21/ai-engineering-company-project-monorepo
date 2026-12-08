"""Contract tests for the chat WebSocket event payloads and parser."""

from __future__ import annotations

import pytest

from services.support_agent.chat.events import (
    ChatProtocolError,
    generation_completed_payload,
    generation_interrupted_payload,
    parse_client_event,
    session_snapshot_payload,
    token_chunk_payload,
    user_message_payload,
)
from services.support_agent.chat.models import ChatMessage


def test_token_chunk_matches_the_briefing_payload():
    assert token_chunk_payload(
        session_id="chat_0157", token="Sure", sequence=4
    ) == {"session_id": "chat_0157", "token": "Sure", "sequence": 4}


def test_generation_completed_matches_the_briefing_payload():
    assert generation_completed_payload(
        session_id="chat_0157", message_id="msg_0322"
    ) == {"session_id": "chat_0157", "message_id": "msg_0322"}


def test_generation_interrupted_matches_the_briefing_payload():
    assert generation_interrupted_payload(
        session_id="chat_0157", message_id="msg_0321"
    ) == {
        "session_id": "chat_0157",
        "message_id": "msg_0321",
        "status": "interrupted",
    }


def test_user_message_matches_the_briefing_payload():
    assert user_message_payload(
        session_id="chat_0157", text="hello"
    ) == {"session_id": "chat_0157", "text": "hello"}


def test_session_snapshot_serializes_messages():
    message = ChatMessage(
        message_id="msg_0321",
        role="assistant",
        text="partial",
        status="interrupted",
        sequence=4,
    )

    payload = session_snapshot_payload(
        session_id="chat_0157", messages=[message]
    )

    assert payload["session_id"] == "chat_0157"
    assert payload["messages"] == [
        {
            "message_id": "msg_0321",
            "role": "assistant",
            "text": "partial",
            "status": "interrupted",
            "sequence": 4,
            "created_at": message.created_at.isoformat().replace("+00:00", "Z"),
            "memory_proposal": None,
            "memory_decision": None,
        }
    ]


def test_parse_user_message_strips_and_normalises():
    event, data = parse_client_event(
        {
            "event": "user_message",
            "data": {"session_id": " chat_0157 ", "text": "  hello  "},
        }
    )

    assert event == "user_message"
    assert data == {"session_id": "chat_0157", "text": "hello"}


def test_parse_interrupt_requested_strips_and_normalises():
    event, data = parse_client_event(
        {
            "event": "interrupt_requested",
            "data": {
                "session_id": "chat_0157",
                "new_input": " actually the invoice ",
            },
        }
    )

    assert event == "interrupt_requested"
    assert data == {
        "session_id": "chat_0157",
        "new_input": "actually the invoice",
    }


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("not-an-object", "invalid_frame"),
        ({}, "invalid_frame"),
        ({"event": "user_message"}, "invalid_frame"),
        (
            {"event": "unknown", "data": {"session_id": "chat_1"}},
            "unknown_event",
        ),
        (
            {"event": "user_message", "data": {"text": "hi"}},
            "invalid_frame",
        ),
        (
            {
                "event": "user_message",
                "data": {"session_id": "chat_1", "text": "   "},
            },
            "empty_message",
        ),
        (
            {
                "event": "interrupt_requested",
                "data": {"session_id": "chat_1", "new_input": ""},
            },
            "empty_new_input",
        ),
        (
            {
                "event": "user_message",
                "data": {"session_id": "chat_1", "text": "x" * 2001},
            },
            "message_too_long",
        ),
    ],
)
def test_parse_client_event_rejects_invalid_frames(raw, code):
    with pytest.raises(ChatProtocolError) as caught:
        parse_client_event(raw)

    assert caught.value.code == code
