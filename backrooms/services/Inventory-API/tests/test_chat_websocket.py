"""HTTP/WebSocket contract tests for the chat endpoints.

The router is exercised with a deterministic runner that drives the real hub,
so the wire contract, auth, reconnect, and abort semantics are tested without a
model call. The real graph is covered by ``test_chat_runner.py``.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import WebSocketDisconnect

import main as inventory_main
from services.support_agent.chat.hub import ChatHub, SessionBusyError, get_chat_hub
from services.support_agent.chat.runner import get_chat_runner


class FakeRunner:
    """A tiny producer: fast turns, slow turns, and the same abort semantics."""

    def __init__(self, hub: ChatHub) -> None:
        self.hub = hub
        self.user_messages: list[tuple[str, str]] = []
        self.interrupts: list[tuple[str, str]] = []
        self._tasks: set[asyncio.Task] = set()

    async def handle_user_message(
        self, *, session_id: str, text: str, user_id: str
    ) -> None:
        self.user_messages.append((session_id, text))
        try:
            generation = self.hub.start_user_turn(session_id, text)
        except SessionBusyError:
            self.hub.publish_error(
                session_id,
                code="generation_in_progress",
                detail="A response is already being generated.",
            )
            return
        self._spawn(session_id, text, generation)

    async def handle_interrupt(
        self, *, session_id: str, new_input: str, user_id: str
    ) -> None:
        self.interrupts.append((session_id, new_input))
        self.hub.interrupt_generation(session_id)
        try:
            generation = self.hub.start_user_turn(session_id, new_input)
        except SessionBusyError:  # pragma: no cover - defensive
            return
        self._spawn(session_id, new_input, generation)

    def _spawn(self, session_id: str, text: str, generation) -> None:
        task = asyncio.create_task(self._run(session_id, text, generation))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, session_id: str, text: str, generation) -> None:
        if "slow" in text:
            for index in range(20):
                if generation.abort_event.is_set():
                    return
                self.hub.append_token(
                    session_id, generation.generation_id, f"part{index} "
                )
                await asyncio.sleep(0.01)
            answer = "slow done"
        else:
            self.hub.append_token(
                session_id, generation.generation_id, "Hello "
            )
            self.hub.append_token(
                session_id, generation.generation_id, "world"
            )
            answer = "Hello world"
        self.hub.finalize_generation(
            session_id,
            generation.generation_id,
            answer=answer,
            replaced=False,
            memory_proposal=None,
            memory_decision=None,
        )


@pytest.fixture()
def chat_hub():
    return ChatHub()


@pytest.fixture()
def fake_runner(chat_hub):
    runner = FakeRunner(chat_hub)
    return runner


@pytest.fixture()
def chat_client(inventory_client, chat_hub, fake_runner):
    inventory_main.app.dependency_overrides[get_chat_hub] = lambda: chat_hub
    inventory_main.app.dependency_overrides[get_chat_runner] = lambda: (
        fake_runner
    )
    yield inventory_client
    inventory_main.app.dependency_overrides.pop(get_chat_hub, None)
    inventory_main.app.dependency_overrides.pop(get_chat_runner, None)


def _token(auth_headers: dict[str, str]) -> str:
    return auth_headers["Authorization"].removeprefix("Bearer ")


def _ws_url(session_id: str, token: str) -> str:
    return f"/chat/ws?session_id={session_id}&token={token}"


def _create_session(client, auth_headers) -> dict:
    response = client.post("/chat/sessions", headers=auth_headers, json={})
    assert response.status_code == 201, response.text
    return response.json()


def _receive(ws, count: int) -> list[dict]:
    return [ws.receive_json() for _ in range(count)]


def _receive_until(ws, event: str, *, limit: int = 50) -> list[dict]:
    events: list[dict] = []
    for _ in range(limit):
        event_payload = ws.receive_json()
        events.append(event_payload)
        if event_payload["event"] == event:
            return events
    raise AssertionError(f"{event} not received; events={events!r}")


def test_create_session_requires_authentication(chat_client):
    response = chat_client.post("/chat/sessions", json={})

    assert response.status_code == 401


def test_create_session_returns_the_briefing_entity(
    chat_client, auth_headers
):
    session = _create_session(chat_client, auth_headers)

    assert session["session_id"].startswith("chat_")
    assert session["agent_id"] == "first_line_support"
    assert session["user_id"]
    assert session["client_id"]
    assert session["status"] == "active"
    assert session["created_at"]


def test_get_session_is_owner_only(chat_client, auth_headers, chat_hub):
    session = _create_session(chat_client, auth_headers)
    other = chat_hub.create_session(user_id="999")

    own = chat_client.get(
        f"/chat/sessions/{session['session_id']}", headers=auth_headers
    )
    foreign = chat_client.get(
        f"/chat/sessions/{other.session_id}", headers=auth_headers
    )

    assert own.status_code == 200
    assert foreign.status_code == 404


def test_websocket_rejects_missing_or_invalid_token(
    chat_client, auth_headers
):
    session = _create_session(chat_client, auth_headers)

    for url in (
        f"/chat/ws?session_id={session['session_id']}",
        _ws_url(session["session_id"], "not-a-token"),
    ):
        with pytest.raises(WebSocketDisconnect) as caught:
            with chat_client.websocket_connect(url):
                pass
        assert caught.value.code == 4401


def test_websocket_rejects_unknown_or_foreign_sessions(
    chat_client, auth_headers, chat_hub
):
    other = chat_hub.create_session(user_id="999")
    token = _token(auth_headers)

    for session_id in ("chat_missing", other.session_id):
        with pytest.raises(WebSocketDisconnect) as caught:
            with chat_client.websocket_connect(
                _ws_url(session_id, token)
            ):
                pass
        assert caught.value.code == 4404


def test_websocket_snapshot_then_streams_the_turn(chat_client, auth_headers):
    session = _create_session(chat_client, auth_headers)
    session_id = session["session_id"]

    with chat_client.websocket_connect(
        _ws_url(session_id, _token(auth_headers))
    ) as ws:
        snapshot = ws.receive_json()
        assert snapshot == {
            "event": "session_snapshot",
            "data": {"session_id": session_id, "messages": []},
        }

        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": session_id, "text": "hello"},
            }
        )
        events = _receive_until(ws, "generation_completed")
        started = next(
            event for event in events if event["event"] == "generation_started"
        )
        message_id = started["data"]["message_id"]

        assert [event["event"] for event in events] == [
            "user_message",
            "generation_started",
            "token_chunk",
            "token_chunk",
            "generation_finalized",
            "generation_completed",
        ]
        assert events[0]["data"] == {
            "session_id": session_id,
            "text": "hello",
        }
        assert events[1]["data"] == {
            "session_id": session_id,
            "message_id": message_id,
        }
        assert events[2]["data"] == {
            "session_id": session_id,
            "token": "Hello ",
            "sequence": 1,
        }
        assert events[3]["data"]["sequence"] == 2
        assert events[4]["data"]["answer"] == "Hello world"
        assert events[4]["data"]["replaced"] is False
        assert events[5]["data"] == {
            "session_id": session_id,
            "message_id": message_id,
        }


def test_interrupt_keeps_the_partial_and_starts_a_new_turn(
    chat_client, auth_headers, fake_runner
):
    session = _create_session(chat_client, auth_headers)
    session_id = session["session_id"]

    with chat_client.websocket_connect(
        _ws_url(session_id, _token(auth_headers))
    ) as ws:
        ws.receive_json()  # snapshot
        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": session_id, "text": "slow question"},
            }
        )
        first = _receive_until(ws, "token_chunk")
        old_message_id = first[1]["data"]["message_id"]

        ws.send_json(
            {
                "event": "interrupt_requested",
                "data": {
                    "session_id": session_id,
                    "new_input": "redirected question",
                },
            }
        )
        events = _receive_until(ws, "generation_completed")

        interrupted = next(
            event
            for event in events
            if event["event"] == "generation_interrupted"
        )
        assert interrupted["data"] == {
            "session_id": session_id,
            "message_id": old_message_id,
            "status": "interrupted",
        }
        new_started = [
            event
            for event in events
            if event["event"] == "generation_started"
        ][-1]
        assert new_started["data"]["message_id"] != old_message_id
        assert any(
            event["event"] == "user_message"
            and event["data"]["text"] == "redirected question"
            for event in events
        )
        # No old-generation token is emitted after the interrupt: the only
        # tokens that follow belong to the new turn and start at sequence 1.
        after_interrupt = events[events.index(interrupted) + 1 :]
        assert [
            event["data"]["sequence"]
            for event in after_interrupt
            if event["event"] == "token_chunk"
        ] == [1, 2]

    snapshot = chat_client.get(
        f"/chat/sessions/{session_id}", headers=auth_headers
    )
    assert snapshot.status_code == 200
    assert fake_runner.interrupts == [(session_id, "redirected question")]


def test_user_message_during_a_generation_reports_busy(
    chat_client, auth_headers
):
    session = _create_session(chat_client, auth_headers)
    session_id = session["session_id"]

    with chat_client.websocket_connect(
        _ws_url(session_id, _token(auth_headers))
    ) as ws:
        ws.receive_json()
        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": session_id, "text": "slow question"},
            }
        )
        _receive_until(ws, "token_chunk")
        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": session_id, "text": "second question"},
            }
        )
        events = _receive_until(ws, "error")
        assert events[-1]["data"]["code"] == "generation_in_progress"


def test_reconnect_rehydrates_the_transcript(chat_client, auth_headers):
    session = _create_session(chat_client, auth_headers)
    session_id = session["session_id"]

    with chat_client.websocket_connect(
        _ws_url(session_id, _token(auth_headers))
    ) as ws:
        ws.receive_json()
        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": session_id, "text": "hello"},
            }
        )
        _receive_until(ws, "generation_completed")

    with chat_client.websocket_connect(
        _ws_url(session_id, _token(auth_headers))
    ) as ws:
        snapshot = ws.receive_json()

    assert snapshot["event"] == "session_snapshot"
    messages = snapshot["data"]["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[0]["text"] == "hello"
    assert messages[1]["status"] == "completed"
    assert messages[1]["text"] == "Hello world"


def test_two_subscribers_share_one_generation(
    chat_client, auth_headers, fake_runner
):
    session = _create_session(chat_client, auth_headers)
    session_id = session["session_id"]
    url = _ws_url(session_id, _token(auth_headers))

    with chat_client.websocket_connect(url) as first:
        first.receive_json()
        with chat_client.websocket_connect(url) as second:
            second.receive_json()
            first.send_json(
                {
                    "event": "user_message",
                    "data": {"session_id": session_id, "text": "hello"},
                }
            )
            first_events = _receive_until(first, "generation_completed")
            second_events = _receive_until(second, "generation_completed")

    assert [event["event"] for event in first_events] == [
        event["event"] for event in second_events
    ]
    assert len(fake_runner.user_messages) == 1


def test_malformed_frames_return_errors_without_closing(
    chat_client, auth_headers
):
    session = _create_session(chat_client, auth_headers)
    session_id = session["session_id"]

    with chat_client.websocket_connect(
        _ws_url(session_id, _token(auth_headers))
    ) as ws:
        ws.receive_json()
        ws.send_json({"event": "nope", "data": {"session_id": session_id}})
        error = _receive_until(ws, "error")[-1]
        assert error["data"]["code"] == "unknown_event"

        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": "chat_other", "text": "hi"},
            }
        )
        mismatch = _receive_until(ws, "error")[-1]
        assert mismatch["data"]["code"] == "session_mismatch"

        ws.send_json(
            {
                "event": "user_message",
                "data": {"session_id": session_id, "text": "hello"},
            }
        )
        assert _receive_until(ws, "generation_completed")
