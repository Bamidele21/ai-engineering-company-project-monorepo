"""Unit tests for the chat hub's pub/sub, transcript, and abort semantics."""

from __future__ import annotations

import asyncio

import pytest

from services.support_agent.chat.hub import ChatHub, SessionBusyError


def _run(coro):
    return asyncio.run(coro)


async def _drain(subscription, count: int) -> list[dict]:
    events: list[dict] = []
    for _ in range(count):
        events.append(
            await asyncio.wait_for(subscription.queue.get(), timeout=1.0)
        )
    return events


def test_start_turn_appends_and_publishes_user_then_generation():
    async def scenario():
        hub = ChatHub()
        session = hub.create_session(user_id="7")
        subscription = hub.subscribe(
            session.session_id, asyncio.get_running_loop()
        )

        snapshot = await _drain(subscription, 1)
        generation = hub.start_user_turn(session.session_id, "hello")
        events = await _drain(subscription, 2)

        assert snapshot[0]["event"] == "session_snapshot"
        assert [event["event"] for event in events] == [
            "user_message",
            "generation_started",
        ]
        assert events[0]["data"] == {
            "session_id": session.session_id,
            "text": "hello",
        }
        assert events[1]["data"] == {
            "session_id": session.session_id,
            "message_id": generation.message_id,
        }
        snapshot_payload = hub.snapshot_payload(session.session_id)
        assert [message["role"] for message in snapshot_payload["messages"]] == [
            "user",
            "assistant",
        ]

    _run(scenario())


def test_two_subscribers_receive_the_same_ordered_events():
    async def scenario():
        hub = ChatHub()
        session = hub.create_session(user_id="7")
        loop = asyncio.get_running_loop()
        first = hub.subscribe(session.session_id, loop)
        second = hub.subscribe(session.session_id, loop)
        await _drain(first, 1)
        await _drain(second, 1)

        generation = hub.start_user_turn(session.session_id, "hello")
        hub.append_token(session.session_id, generation.generation_id, "Hi")
        hub.append_token(session.session_id, generation.generation_id, " there")
        first_events = await _drain(first, 4)
        second_events = await _drain(second, 4)

        assert first_events == second_events
        assert [event["event"] for event in first_events] == [
            "user_message",
            "generation_started",
            "token_chunk",
            "token_chunk",
        ]
        assert [event["data"]["sequence"] for event in first_events[2:]] == [
            1,
            2,
        ]

    _run(scenario())


def test_second_turn_while_active_is_rejected():
    hub = ChatHub()
    session = hub.create_session(user_id="7")
    hub.start_user_turn(session.session_id, "first")

    with pytest.raises(SessionBusyError):
        hub.start_user_turn(session.session_id, "second")


def test_interrupt_keeps_partial_text_and_drops_late_tokens():
    async def scenario():
        hub = ChatHub()
        session = hub.create_session(user_id="7")
        subscription = hub.subscribe(
            session.session_id, asyncio.get_running_loop()
        )
        await _drain(subscription, 1)
        generation = hub.start_user_turn(session.session_id, "first")
        hub.append_token(session.session_id, generation.generation_id, "part")
        await _drain(subscription, 3)

        aborted = hub.interrupt_generation(session.session_id)
        event = await _drain(subscription, 1)

        assert aborted is generation
        assert event[0]["event"] == "generation_interrupted"
        assert event[0]["data"] == {
            "session_id": session.session_id,
            "message_id": generation.message_id,
            "status": "interrupted",
        }
        assert (
            hub.append_token(
                session.session_id, generation.generation_id, "late"
            )
            is None
        )
        messages = hub.snapshot_payload(session.session_id)["messages"]
        assert messages[-1]["status"] == "interrupted"
        assert messages[-1]["text"] == "part"
        assert session.status == "interrupted"

    _run(scenario())


def test_finalize_stores_the_guarded_answer_and_drops_late_tokens():
    async def scenario():
        hub = ChatHub()
        session = hub.create_session(user_id="7")
        subscription = hub.subscribe(
            session.session_id, asyncio.get_running_loop()
        )
        await _drain(subscription, 1)
        generation = hub.start_user_turn(session.session_id, "first")
        hub.append_token(session.session_id, generation.generation_id, "draft")
        await _drain(subscription, 3)

        completed = hub.finalize_generation(
            session.session_id,
            generation.generation_id,
            answer="final answer",
            replaced=True,
            memory_proposal={"proposal_id": "p1"},
            memory_decision=None,
        )
        events = await _drain(subscription, 2)

        assert completed is True
        assert [event["event"] for event in events] == [
            "generation_finalized",
            "generation_completed",
        ]
        assert events[0]["data"]["answer"] == "final answer"
        assert events[0]["data"]["replaced"] is True
        assert events[0]["data"]["memory_proposal"] == {"proposal_id": "p1"}
        assert events[1]["data"] == {
            "session_id": session.session_id,
            "message_id": generation.message_id,
        }
        assert (
            hub.append_token(
                session.session_id, generation.generation_id, "late"
            )
            is None
        )
        messages = hub.snapshot_payload(session.session_id)["messages"]
        assert messages[-1]["status"] == "completed"
        assert messages[-1]["text"] == "final answer"

    _run(scenario())


def test_finalize_after_interrupt_is_rejected():
    hub = ChatHub()
    session = hub.create_session(user_id="7")
    generation = hub.start_user_turn(session.session_id, "first")
    hub.interrupt_generation(session.session_id)

    assert (
        hub.finalize_generation(
            session.session_id,
            generation.generation_id,
            answer="too late",
            replaced=False,
            memory_proposal=None,
            memory_decision=None,
        )
        is False
    )


def test_interrupt_when_idle_returns_none():
    hub = ChatHub()
    session = hub.create_session(user_id="7")

    assert hub.interrupt_generation(session.session_id) is None


def test_snapshot_includes_a_streaming_partial_message():
    hub = ChatHub()
    session = hub.create_session(user_id="7")
    generation = hub.start_user_turn(session.session_id, "first")
    hub.append_token(session.session_id, generation.generation_id, "part")

    snapshot = hub.snapshot_payload(session.session_id)
    assistant = snapshot["messages"][-1]

    assert assistant["status"] == "streaming"
    assert assistant["text"] == "part"
    assert assistant["sequence"] == 1
