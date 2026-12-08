"""Unit tests for the Redis Stream event bus and RFP payload contract."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from redis.exceptions import RedisError, ResponseError

from services.realtime import events


class FakeSyncRedis:
    def __init__(self, entry_id: str = "1-0", error: Exception | None = None):
        self.entry_id = entry_id
        self.error = error
        self.calls: list[dict] = []
        self.closed = False

    def xadd(self, key, fields, *, maxlen=None, approximate=None):
        self.calls.append(
            {
                "key": key,
                "fields": fields,
                "maxlen": maxlen,
                "approximate": approximate,
            }
        )
        if self.error is not None:
            raise self.error
        return self.entry_id

    def close(self):
        self.closed = True


class FakeAsyncRedis:
    def __init__(self):
        self.info: dict | Exception = {}
        self.batches: list[list] = []
        self.error: Exception | None = None
        self.last_read_args: list[dict] = []
        self.closed = False

    async def xinfo_stream(self, key):
        if isinstance(self.info, Exception):
            raise self.info
        return self.info

    async def xread(self, streams, *, block=None, count=None):
        self.last_read_args.append(
            {"streams": streams, "block": block, "count": count}
        )
        if self.error is not None:
            raise self.error
        if self.batches:
            return self.batches.pop(0)
        return None

    async def aclose(self):
        self.closed = True


def _run(coro):
    return asyncio.run(coro)


def _take(agen, count: int):
    async def collect():
        items = []
        try:
            async for item in agen:
                items.append(item)
                if len(items) >= count:
                    break
        finally:
            await agen.aclose()
        return items

    return _run(collect())


def test_rfp_payload_matches_the_briefing_contract():
    payload = events.rfp_ticket_created_payload(
        ticket_id="tkt_0341",
        rfp_id="NXV-RFP-0127ABCD",
        client_name="NubeSoft",
        client_hq="miami",
        services_requested=["soporte"],
        status="analyzing",
        created_at=datetime(2026, 7, 24, 14, 32, tzinfo=timezone.utc),
    )

    assert set(payload) == {
        "ticket_id",
        "rfp_id",
        "client_name",
        "client_hq",
        "services_requested",
        "status",
        "created_at",
    }
    assert payload["ticket_id"] == "tkt_0341"
    assert payload["rfp_id"] == "NXV-RFP-0127ABCD"
    assert payload["client_name"] == "NubeSoft"
    assert payload["client_hq"] == "miami"
    assert payload["services_requested"] == ["soporte"]
    assert payload["status"] == "analyzing"
    assert payload["created_at"] == "2026-07-24T14:32:00Z"


def test_rfp_payload_normalizes_naive_datetimes_to_utc():
    payload = events.rfp_ticket_created_payload(
        ticket_id="tkt-1",
        rfp_id="rfp-1",
        client_name=None,
        client_hq=None,
        services_requested=[],
        status="analyzing",
        created_at=datetime(2026, 12, 8, 10, 0),
    )

    assert payload["created_at"] == "2026-12-08T10:00:00Z"


def test_publish_event_swallows_redis_failures(monkeypatch):
    class BrokenStore:
        def append(self, event, data):
            raise RedisError("down")

    monkeypatch.setattr(events, "get_event_store", lambda: BrokenStore())

    assert events.publish_event("rfp_ticket_created", {"ticket_id": "t"}) is None


def test_redis_store_appends_json_with_a_trimmed_stream():
    client = FakeSyncRedis(entry_id="1765228800000-0")
    store = events.RedisEventStore(
        client=client, stream_key="test:events", maxlen=1000
    )

    entry_id = store.append("rfp_ticket_created", {"ticket_id": "tkt_1"})

    assert entry_id == "1765228800000-0"
    call = client.calls[0]
    assert call["key"] == "test:events"
    assert call["maxlen"] == 1000
    assert call["approximate"] is True
    assert call["fields"]["event"] == "rfp_ticket_created"
    assert json.loads(call["fields"]["data"]) == {"ticket_id": "tkt_1"}


def test_stream_ids_compare_numerically_not_lexicographically():
    assert events.parse_stream_id("1765228800000-0") == (1765228800000, 0)
    assert events.parse_stream_id("not-an-id") is None
    assert events.parse_stream_id("1-2-3") is None
    assert events.is_before("999-0", "1000-0") is True
    assert events.is_before("1000-0", "1000-1") is True
    assert events.is_before("1000-1", "1000-0") is False


def test_reader_reports_first_and_latest_ids():
    client = FakeAsyncRedis()
    client.info = {
        "first-entry": ["100-0", {"event": "rfp_ticket_created"}],
        "last-entry": ["200-2", {"event": "rfp_ticket_created"}],
    }
    reader = events.RedisEventReader(client=client, stream_key="test:events")

    first, latest = _run(reader.stream_state())

    assert (first, latest) == ("100-0", "200-2")


def test_reader_treats_a_missing_stream_as_empty():
    client = FakeAsyncRedis()
    client.info = ResponseError("no such key")
    reader = events.RedisEventReader(client=client, stream_key="test:events")

    assert _run(reader.stream_state()) == (None, None)


def test_reader_reads_entries_after_the_requested_id():
    client = FakeAsyncRedis()
    client.batches = [
        [
            (
                "test:events",
                [
                    (
                        "300-0",
                        {
                            "event": "rfp_ticket_created",
                            "data": json.dumps({"ticket_id": "tkt_1"}),
                        },
                    )
                ],
            )
        ]
    ]
    reader = events.RedisEventReader(
        client=client, stream_key="test:events", block_ms=1000
    )

    items = _take(reader.read_events("200-0"), 1)

    assert [item.id for item in items] == ["300-0"]
    assert items[0].event == "rfp_ticket_created"
    assert items[0].data == {"ticket_id": "tkt_1"}
    assert client.last_read_args[0]["streams"] == {"test:events": "200-0"}
    assert client.last_read_args[0]["block"] == 1000


def test_reader_drops_malformed_payloads_without_crashing():
    client = FakeAsyncRedis()
    client.batches = [
        [
            (
                "test:events",
                [
                    ("300-0", {"event": "rfp_ticket_created", "data": "not-json"}),
                    ("300-1", {"event": "rfp_ticket_created", "data": "[1,2]"}),
                    (
                        "300-2",
                        {
                            "event": "rfp_ticket_created",
                            "data": json.dumps({"ticket_id": "tkt_2"}),
                        },
                    ),
                ],
            )
        ]
    ]
    reader = events.RedisEventReader(client=client, stream_key="test:events")

    items = _take(reader.read_events("0-0"), 1)

    assert [item.id for item in items] == ["300-2"]


def test_reader_emits_an_event_store_gap_on_redis_failure():
    client = FakeAsyncRedis()
    client.error = RedisError("down")
    reader = events.RedisEventReader(client=client, stream_key="test:events")

    items = _take(reader.read_events("0-0"), 1)

    assert items[0].event == events.EVENT_REPLAY_GAP
    assert items[0].data == {"reason": "event_store_unavailable"}
    assert items[0].id == ""


def test_replay_gap_payload_includes_available_context():
    payload = events.replay_gap_payload(
        reason="history_trimmed",
        requested_id="100-0",
        oldest_available_id="250-0",
    )

    assert payload == {
        "reason": "history_trimmed",
        "requested_id": "100-0",
        "oldest_available_id": "250-0",
    }
