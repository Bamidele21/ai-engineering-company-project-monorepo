# Real-time SSE notifications for RFP intake (RTS-1)

## Problem

The Sales team discovers a new RFP ticket only by refreshing `/rfp`. The intake
API already persists the ticket and runs classification in a Celery worker; this
feature adds a push path so the dashboard shows a valid RFP the moment it is
classified.

## Data flow

```
POST /rfp/tickets                     Celery intake worker
  creates rfp_tickets row  ──────────► run_intake → run_pipeline
  status=analyzing                     classify → extract_metadata → orchestrate
                                                         │
                                                         ▼ on_valid_rfp(metadata)
                                       XADD nexova:realtime:events
                                       {event: rfp_ticket_created, data: JSON}
                                                         │
                         Inventory API                   ▼
GET /events (JWT)  ──────────────►  XREAD BLOCK → ServerSentEvent(id, event, data)
                         ▲                               │
                         │ Last-Event-ID                  ▼
                    fetch + ReadableStream ──────► /rfp dashboard
```

### Why the event fires after classification

The RFP ticket row is created synchronously at upload with `status=analyzing`,
but `client_name`, `client_hq`, and `services_requested` only exist after the
classifier and metadata extractor have run in the Celery worker. The briefing
defines the event as a valid RFP starting processing, so the emission point is
the `orchestrate` node: classification has accepted the document, metadata is
available, the ticket is still `analyzing`, and the department workers have not
started. Invalid documents (for example the ATS vendor pitch) go to `discard`
and never emit.

The publication is best-effort: a Redis outage logs an error and never fails
intake. Reprocessed tickets can emit again; the UI deduplicates by `ticket_id`.

## Wire contract

`GET /events` requires the same JWT as every backoffice route (the browser sends
`Authorization: Bearer …`; `EventSource` is not used because it cannot set that
header). FastAPI 0.141's SSE support sets `Content-Type: text/event-stream`,
`Cache-Control: no-cache`, `X-Accel-Buffering: no`, and injects `: ping`
comments while the stream is idle.

`rfp_ticket_created` data (the briefing's seven fields):

```json
{
  "ticket_id": "uuid",
  "rfp_id": "NXV-RFP-XXXXXXXX",
  "client_name": "NubeSoft",
  "client_hq": "miami",
  "services_requested": ["soporte"],
  "status": "analyzing",
  "created_at": "2026-12-08T14:32:00Z"
}
```

Every real event carries `id: <redis stream id>`. The `replay_gap` control event
carries no id (so it never advances the client cursor) and a `reason` field:
`history_trimmed`, `stream_empty`, `unknown_position`, `invalid_last_event_id`,
or `event_store_unavailable`.

## Recovery: Last-Event-ID replay

The chosen strategy is server-side replay from the Redis Stream:

1. The first connection has no cursor and reads from `$` (future events only).
   The initial `GET /rfp/tickets` response already covers existing tickets.
2. Every event id is remembered by the client. On reconnect the request sends
   `Last-Event-ID`, and `XREAD` replays every retained entry after it.
3. If `XINFO STREAM` shows the requested id is older than the oldest retained
   entry, the server emits `replay_gap` (`history_trimmed`); the client refetches
   the ticket list once and continues live from `$`.
4. The client deduplicates by `ticket_id`, so a replay that overlaps the REST
   list or an already-received event never creates a second row/notification.
5. The client reconnects with progressive backoff (1 s, 2 s, 4 s, … capped at
   30 s, small jitter). A 401 stops retrying because the auth wrapper redirects
   to login. An abort (navigation/unmount) stops silently.

The stream retains roughly the last 1000 events (`REALTIME_EVENT_MAXLEN`). The
tickets themselves live in PostgreSQL, so a notification lost beyond the
retention window is still visible on the next list load.

The ticket-list merge also protects the initial race: the page opens the stream
and loads the list concurrently, buffers events that arrive before the list
resolves, and merges them afterwards. A very recent realtime row missing from a
server page is kept for five minutes; rows that have advanced past `analyzing`
are never downgraded.

## Fan-out and scale

Each SSE connection owns one asynchronous Redis client and one blocking
`XREAD`; Redis fans the same stream out to every connection. Fifty sales users
means fifty lightweight blocked reads, which Redis handles comfortably; there is
no in-process broadcaster and no shared mutable queue. If the API is scaled to
multiple workers, all of them read the same stream. Thousands of connections
would move to a single tailer broadcasting to per-client queues (or Redis
consumer groups), but that complexity is not needed here.

## SSE versus WebSockets

SSE is a one-way, HTTP-native notification channel: the server pushes ticket
events, the client sends nothing after the request, JWT auth and CORS work as on
any other route, and reconnection is simple to control. WebSockets would be the
right tool if the same channel had to accept client actions or low-latency
bidirectional traffic — that is exactly the RFP chat use case in Part 2.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `REDIS_URL` | `redis://localhost:6379/0` | Existing Redis broker/memory backend; reused for the stream |
| `REALTIME_EVENT_STREAM` | `nexova:realtime:events` | Stream key |
| `REALTIME_EVENT_MAXLEN` | `1000` | Approximate retention |
| `REALTIME_EVENT_BLOCK_MS` | `15000` | `XREAD BLOCK` window |

No new Python dependency: `redis>=8.1` and `fastapi==0.141.1` are already
installed.

## Manual verification

```bash
# 1. Start the services (Redis is required for the stream).
docker compose up -d --build redis inventory-api celery-worker ui

# 2. Log in at http://localhost:3001/login and copy the token
#    (localStorage key nexova.auth.token), then watch the stream.
curl -N \
  -H "Authorization: Bearer $TOKEN" \
  -H "Accept: text/event-stream" \
  http://localhost:8001/events

# 3. Upload a valid PDF (nexova-request-2.pdf) at /rfp. Expect:
#    event: rfp_ticket_created
#    data: {"ticket_id":"…","rfp_id":"…","client_name":"NubeSoft",
#           "client_hq":"miami","services_requested":["soporte"],
#           "status":"analyzing","created_at":"…"}
#    id: <stream id>

# 4. Upload the invalid ATS pitch (nexova-request-3.pdf): no event, ticket discarded.

# 5. Copy the last id, upload another valid PDF while disconnected, then:
curl -N -H "Authorization: Bearer $TOKEN" \
  -H "Last-Event-ID: <id>" \
  -H "Accept: text/event-stream" http://localhost:8001/events
#    The missed event replays before live events.

# 6. In the browser, toggle DevTools → Network → Offline/Online on /rfp:
#    the status shows "Reconnecting…", then recovers; no duplicate row.
```

Tests cover the endpoint headers, named event, exact JSON payload, 401, replay,
gap reasons, keep-alive, parser chunk boundaries, backoff, abort, and dedupe.
