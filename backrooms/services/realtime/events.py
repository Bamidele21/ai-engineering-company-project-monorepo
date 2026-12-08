"""Redis Stream-backed event bus for real-time SSE notifications.

The pipeline workers publish events with the synchronous client; the Inventory
API consumes them with a per-connection asynchronous reader. Redis Streams give
ordered ids (used as the SSE ``id:`` field) and short server-side replay for
``Last-Event-ID`` reconnections.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

import redis
import redis.asyncio as redis_async
from redis.exceptions import ResponseError

logger = logging.getLogger("nexova.realtime.events")

EVENT_RFP_TICKET_CREATED = "rfp_ticket_created"
EVENT_REPLAY_GAP = "replay_gap"


def _read_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


STREAM_KEY = os.getenv("REALTIME_EVENT_STREAM", "nexova:realtime:events")
STREAM_MAXLEN = _read_int_env("REALTIME_EVENT_MAXLEN", 1000)
BLOCK_MS = _read_int_env("REALTIME_EVENT_BLOCK_MS", 15000)


def _redis_url() -> str:
    return os.getenv("REDIS_URL", "redis://localhost:6379/0")


@dataclass(frozen=True)
class StoredEvent:
    """One entry read from the Redis Stream."""

    id: str
    event: str
    data: dict[str, Any]


class EventReader(Protocol):
    """A single SSE connection's view of the stream."""

    async def stream_state(self) -> tuple[str | None, str | None]: ...

    def read_events(self, start: str) -> AsyncIterator[StoredEvent]: ...

    async def aclose(self) -> None: ...


class EventStore(Protocol):
    """Append side of the bus plus a per-connection reader factory."""

    def append(self, event: str, data: dict[str, Any]) -> str: ...

    def open_reader(self) -> EventReader: ...


def parse_stream_id(value: str | None) -> tuple[int, int] | None:
    """Parse a Redis stream id (``<milliseconds>-<sequence>``)."""

    if not value:
        return None
    milliseconds, separator, sequence = value.partition("-")
    if not separator:
        return None
    try:
        return int(milliseconds), int(sequence)
    except ValueError:
        return None


def is_before(left: str, right: str) -> bool:
    """True when ``left`` is a strictly older stream id than ``right``."""

    parsed_left = parse_stream_id(left)
    parsed_right = parse_stream_id(right)
    if parsed_left is None or parsed_right is None:
        return False
    return parsed_left < parsed_right


def replay_gap_payload(
    *,
    reason: str,
    requested_id: str | None = None,
    oldest_available_id: str | None = None,
    latest_available_id: str | None = None,
) -> dict[str, Any]:
    """Explain why the client must refetch the REST list."""

    payload: dict[str, Any] = {"reason": reason}
    if requested_id is not None:
        payload["requested_id"] = requested_id
    if oldest_available_id is not None:
        payload["oldest_available_id"] = oldest_available_id
    if latest_available_id is not None:
        payload["latest_available_id"] = latest_available_id
    return payload


class RedisEventReader:
    """An async XREAD loop owning one Redis connection."""

    def __init__(
        self,
        *,
        url: str | None = None,
        stream_key: str = STREAM_KEY,
        block_ms: int = BLOCK_MS,
        client: Any | None = None,
    ) -> None:
        self._client = client or redis_async.Redis.from_url(
            url or _redis_url(), decode_responses=True
        )
        self._stream_key = stream_key
        self._block_ms = block_ms

    async def stream_state(self) -> tuple[str | None, str | None]:
        """Return ``(oldest_retained_id, latest_generated_id)``.

        Both are ``None`` when the stream is empty or does not exist yet.
        """

        try:
            info = await self._client.xinfo_stream(self._stream_key)
        except ResponseError:
            # XINFO raises when the key does not exist yet (no event ever
            # published, or the stream was deleted).
            return None, None
        first_entry = info.get("first-entry") if isinstance(info, dict) else None
        last_entry = info.get("last-entry") if isinstance(info, dict) else None
        first_id = str(first_entry[0]) if first_entry else None
        last_id = str(last_entry[0]) if last_entry else None
        return first_id, last_id

    async def read_events(self, start: str) -> AsyncIterator[StoredEvent]:
        """Yield entries strictly after ``start``; blocks between events."""

        last_id = start
        while True:
            try:
                response = await self._client.xread(
                    {self._stream_key: last_id},
                    block=self._block_ms,
                    count=100,
                )
            except redis.RedisError:
                logger.exception("Realtime event stream unavailable")
                yield StoredEvent(
                    id="",
                    event=EVENT_REPLAY_GAP,
                    data={"reason": "event_store_unavailable"},
                )
                return
            if not response:
                continue
            for _stream_name, entries in response:
                for entry_id, fields in entries:
                    last_id = entry_id
                    raw_data = fields.get("data") or "{}"
                    try:
                        payload = json.loads(raw_data)
                    except (TypeError, json.JSONDecodeError):
                        logger.warning(
                            "Dropping malformed realtime event id=%s", entry_id
                        )
                        continue
                    if not isinstance(payload, dict):
                        logger.warning(
                            "Dropping non-object realtime event id=%s", entry_id
                        )
                        continue
                    yield StoredEvent(
                        id=str(entry_id),
                        event=str(fields.get("event") or ""),
                        data=payload,
                    )

    async def aclose(self) -> None:
        await self._client.aclose()


class RedisEventStore:
    """Synchronous append side used by Celery workers."""

    def __init__(
        self,
        *,
        url: str | None = None,
        stream_key: str = STREAM_KEY,
        maxlen: int = STREAM_MAXLEN,
        block_ms: int = BLOCK_MS,
        client: Any | None = None,
    ) -> None:
        self._url = url or _redis_url()
        self._client = client or redis.Redis.from_url(
            self._url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        self._stream_key = stream_key
        self._maxlen = maxlen
        self._block_ms = block_ms

    def append(self, event: str, data: dict[str, Any]) -> str:
        entry_id = self._client.xadd(
            self._stream_key,
            {
                "event": event,
                "data": json.dumps(data, separators=(",", ":"), default=str),
            },
            maxlen=self._maxlen,
            approximate=True,
        )
        return str(entry_id)

    def open_reader(self) -> RedisEventReader:
        return RedisEventReader(
            url=self._url,
            stream_key=self._stream_key,
            block_ms=self._block_ms,
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:  # noqa: BLE001 - shutdown must never raise
            logger.exception("Could not close the realtime Redis client")


_store: RedisEventStore | None = None


def get_event_store() -> RedisEventStore:
    global _store
    if _store is None:
        _store = RedisEventStore()
    return _store


def reset_event_store() -> None:
    global _store
    if _store is not None:
        _store.close()
    _store = None


def publish_event(event: str, data: dict[str, Any]) -> str | None:
    """Append an event; a bus outage must never fail the caller's work."""

    try:
        return get_event_store().append(event, data)
    except Exception:  # noqa: BLE001 - notifications are best-effort
        logger.exception("Realtime event publish failed event=%s", event)
        return None


def _iso_utc(value: datetime | str) -> str:
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def rfp_ticket_created_payload(
    *,
    ticket_id: str,
    rfp_id: str,
    client_name: str | None,
    client_hq: str | None,
    services_requested: Sequence[str],
    status: str,
    created_at: datetime | str,
) -> dict[str, Any]:
    """The wire contract for ``rfp_ticket_created`` (the briefing's seven fields)."""

    return {
        "ticket_id": str(ticket_id),
        "rfp_id": str(rfp_id),
        "client_name": client_name,
        "client_hq": client_hq,
        "services_requested": [str(item) for item in services_requested],
        "status": str(status),
        "created_at": _iso_utc(created_at),
    }


def publish_rfp_ticket_created(
    *,
    ticket_id: str,
    rfp_id: str,
    client_name: str | None,
    client_hq: str | None,
    services_requested: Sequence[str],
    status: str,
    created_at: datetime | str,
) -> str | None:
    payload = rfp_ticket_created_payload(
        ticket_id=ticket_id,
        rfp_id=rfp_id,
        client_name=client_name,
        client_hq=client_hq,
        services_requested=services_requested,
        status=status,
        created_at=created_at,
    )
    return publish_event(EVENT_RFP_TICKET_CREATED, payload)


__all__ = [
    "BLOCK_MS",
    "EVENT_REPLAY_GAP",
    "EVENT_RFP_TICKET_CREATED",
    "EventReader",
    "EventStore",
    "RedisEventReader",
    "RedisEventStore",
    "STREAM_KEY",
    "STREAM_MAXLEN",
    "StoredEvent",
    "get_event_store",
    "is_before",
    "parse_stream_id",
    "publish_event",
    "publish_rfp_ticket_created",
    "replay_gap_payload",
    "reset_event_store",
    "rfp_ticket_created_payload",
]
