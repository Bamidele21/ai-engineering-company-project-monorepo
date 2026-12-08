"""HTTP contract tests for the authenticated realtime SSE stream."""

from __future__ import annotations

import asyncio
import json

import pytest

import main as inventory_main
from services.realtime.events import (
    EVENT_REPLAY_GAP,
    EVENT_RFP_TICKET_CREATED,
    StoredEvent,
    get_event_store,
)

RFP_PAYLOAD = {
    "ticket_id": "tkt_0341",
    "rfp_id": "NXV-RFP-0127ABCD",
    "client_name": "NubeSoft",
    "client_hq": "miami",
    "services_requested": ["soporte"],
    "status": "analyzing",
    "created_at": "2026-12-08T10:00:00Z",
}


class FakeReader:
    def __init__(self, stored_events=None, *, state=(None, None), delay=0.0):
        self.events = list(stored_events or [])
        self.state = state
        self.delay = delay
        self.starts: list[str] = []
        self.closed = False

    async def stream_state(self):
        return self.state

    async def read_events(self, start):
        self.starts.append(start)
        if self.delay:
            await asyncio.sleep(self.delay)
        for event in self.events:
            yield event

    async def aclose(self):
        self.closed = True


class FakeStore:
    def __init__(self, reader: FakeReader):
        self.reader = reader
        self.appended: list[tuple[str, dict]] = []

    def append(self, event, data):
        self.appended.append((event, data))
        return "1-0"

    def open_reader(self):
        return self.reader


@pytest.fixture()
def realtime_store(inventory_client):
    store = FakeStore(FakeReader())
    inventory_main.app.dependency_overrides[get_event_store] = lambda: store
    yield store
    inventory_main.app.dependency_overrides.pop(get_event_store, None)


def _stream(client, headers):
    with client.stream("GET", "/events", headers=headers) as response:
        lines = list(response.iter_lines())
        return response.status_code, dict(response.headers), lines


def _rfp_event(entry_id: str = "1765228800000-0") -> StoredEvent:
    return StoredEvent(
        id=entry_id,
        event=EVENT_RFP_TICKET_CREATED,
        data=dict(RFP_PAYLOAD),
    )


def _event_block(lines: list[str], event_name: str) -> dict[str, str]:
    """Collect the SSE fields of the first frame with ``event: <name>``."""

    for index, line in enumerate(lines):
        if line == f"event: {event_name}":
            block: dict[str, str] = {"event": event_name}
            for following in lines[index + 1 :]:
                if following == "":
                    break
                field, _, value = following.partition(": ")
                block[field] = value
            return block
    raise AssertionError(f"event {event_name} not found in {lines!r}")


def test_events_requires_authentication(inventory_client):
    response = inventory_client.get("/events")

    assert response.status_code == 401
    assert "text/event-stream" not in response.headers.get("content-type", "")


def test_events_streams_the_named_rfp_event(
    inventory_client, auth_headers, realtime_store
):
    realtime_store.reader.events = [_rfp_event()]

    status, headers, lines = _stream(inventory_client, auth_headers)

    assert status == 200
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache"
    assert headers["x-accel-buffering"] == "no"

    block = _event_block(lines, EVENT_RFP_TICKET_CREATED)
    payload = json.loads(block["data"])
    assert payload == RFP_PAYLOAD
    assert block["id"] == "1765228800000-0"


def test_last_event_id_replays_events_after_the_cursor(
    inventory_client, auth_headers, realtime_store
):
    realtime_store.reader.state = ("1-0", "5-0")
    realtime_store.reader.events = [_rfp_event("4-0")]

    status, _headers, lines = _stream(
        inventory_client, {**auth_headers, "Last-Event-ID": "3-0"}
    )

    assert status == 200
    assert realtime_store.reader.starts == ["3-0"]
    assert "event: replay_gap" not in lines
    assert _event_block(lines, EVENT_RFP_TICKET_CREATED)["id"] == "4-0"


def test_trimmed_history_emits_replay_gap_and_starts_live(
    inventory_client, auth_headers, realtime_store
):
    realtime_store.reader.state = ("10-0", "20-0")
    realtime_store.reader.events = [_rfp_event("21-0")]

    _status, _headers, lines = _stream(
        inventory_client, {**auth_headers, "Last-Event-ID": "5-0"}
    )

    gap = _event_block(lines, EVENT_REPLAY_GAP)
    assert json.loads(gap["data"]) == {
        "reason": "history_trimmed",
        "requested_id": "5-0",
        "oldest_available_id": "10-0",
    }
    assert "id" not in gap
    assert realtime_store.reader.starts == ["$"]
    assert _event_block(lines, EVENT_RFP_TICKET_CREATED)["id"] == "21-0"


def test_malformed_last_event_id_asks_the_client_to_refetch(
    inventory_client, auth_headers, realtime_store
):
    realtime_store.reader.state = ("1-0", "2-0")
    realtime_store.reader.events = [_rfp_event("3-0")]

    _status, _headers, lines = _stream(
        inventory_client, {**auth_headers, "Last-Event-ID": "not-an-id"}
    )

    gap = _event_block(lines, EVENT_REPLAY_GAP)
    assert json.loads(gap["data"]) == {"reason": "invalid_last_event_id"}
    assert realtime_store.reader.starts == ["$"]


def test_empty_stream_with_a_cursor_asks_the_client_to_refetch(
    inventory_client, auth_headers, realtime_store
):
    realtime_store.reader.state = (None, None)
    realtime_store.reader.events = [_rfp_event("1-0")]

    _status, _headers, lines = _stream(
        inventory_client, {**auth_headers, "Last-Event-ID": "5-0"}
    )

    gap = _event_block(lines, EVENT_REPLAY_GAP)
    assert json.loads(gap["data"]) == {"reason": "stream_empty"}
    assert realtime_store.reader.starts == ["$"]


def test_cursor_ahead_of_the_stream_requests_a_refetch(
    inventory_client, auth_headers, realtime_store
):
    realtime_store.reader.state = ("1-0", "2-0")
    realtime_store.reader.events = [_rfp_event("3-0")]

    _status, _headers, lines = _stream(
        inventory_client, {**auth_headers, "Last-Event-ID": "9-0"}
    )

    gap = _event_block(lines, EVENT_REPLAY_GAP)
    assert json.loads(gap["data"]) == {
        "reason": "unknown_position",
        "requested_id": "9-0",
        "latest_available_id": "2-0",
    }
    assert realtime_store.reader.starts == ["$"]


def test_stream_sends_keepalive_comments_while_idle(
    inventory_client, auth_headers, realtime_store, monkeypatch
):
    from fastapi import routing as fastapi_routing

    monkeypatch.setattr(fastapi_routing, "_PING_INTERVAL", 0.01)
    realtime_store.reader.delay = 0.05

    _status, _headers, lines = _stream(inventory_client, auth_headers)

    assert ": ping" in lines
    assert realtime_store.reader.closed is True
