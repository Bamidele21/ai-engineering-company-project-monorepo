"""Authenticated Server-Sent Events stream for backoffice notifications."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header
from fastapi.responses import EventSourceResponse
from fastapi.sse import ServerSentEvent
from redis.exceptions import RedisError

from services.Supply_directory_API.auth.dependencies import get_current_user
from services.realtime.events import (
    EVENT_REPLAY_GAP,
    EventStore,
    get_event_store,
    is_before,
    parse_stream_id,
    replay_gap_payload,
)

logger = logging.getLogger("nexova.realtime.router")

router = APIRouter(tags=["realtime"])

_MAX_LAST_EVENT_ID_LENGTH = 64


@router.get("/events", response_class=EventSourceResponse)
async def stream_events(
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    store: EventStore = Depends(get_event_store),
    _user=Depends(get_current_user),
) -> AsyncIterator[ServerSentEvent]:
    """Stream realtime events with Last-Event-ID replay.

    The backoffice consumes this with ``fetch`` so it can send both the bearer
    token and the ``Last-Event-ID`` header. A missing/unknown id starts from
    ``$`` (only future events); the initial REST list covers history.
    """

    reader = store.open_reader()
    try:
        start = "$"
        normalized = (last_event_id or "").strip()
        too_long = len(normalized) > _MAX_LAST_EVENT_ID_LENGTH
        if too_long or (normalized and parse_stream_id(normalized) is None):
            yield ServerSentEvent(
                event=EVENT_REPLAY_GAP,
                data=replay_gap_payload(reason="invalid_last_event_id"),
            )
        elif normalized:
            try:
                oldest, latest = await reader.stream_state()
            except RedisError:
                yield ServerSentEvent(
                    event=EVENT_REPLAY_GAP,
                    data=replay_gap_payload(reason="event_store_unavailable"),
                )
                return
            if oldest is None:
                yield ServerSentEvent(
                    event=EVENT_REPLAY_GAP,
                    data=replay_gap_payload(reason="stream_empty"),
                )
            elif is_before(normalized, oldest):
                yield ServerSentEvent(
                    event=EVENT_REPLAY_GAP,
                    data=replay_gap_payload(
                        reason="history_trimmed",
                        requested_id=normalized,
                        oldest_available_id=oldest,
                    ),
                )
            elif latest is not None and is_before(latest, normalized):
                yield ServerSentEvent(
                    event=EVENT_REPLAY_GAP,
                    data=replay_gap_payload(
                        reason="unknown_position",
                        requested_id=normalized,
                        latest_available_id=latest,
                    ),
                )
            else:
                start = normalized

        async for entry in reader.read_events(start):
            yield ServerSentEvent(
                event=entry.event,
                data=entry.data,
                id=entry.id or None,
            )
    finally:
        try:
            await reader.aclose()
        except Exception:  # noqa: BLE001 - teardown must not mask the stream
            logger.warning("Could not close the realtime event reader")


__all__ = ["router"]
