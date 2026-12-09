# WebSocket chat streaming for the support agent (RTS-2)

## Problem

The first-line support agent (`agent_id: first_line_support`) answered through
`POST /agent/query`: the customer sent one message and waited for the complete
reply. Roberto Díaz's Customer Support ticket asks for a live conversation —
tokens as they are generated and the ability to interrupt a wrong answer and
redirect it without waiting for it to finish.

Part 1's SSE channel is one-way. The interrupt and the redirected input must
travel on the same ordered channel as the stream, so this part adds an
authenticated WebSocket while leaving the agent's routing, tools, memory, and
the REST endpoint unchanged.

## Data flow

```
browser (/assistant)
  │ POST /chat/sessions (JWT)  ─────────────► ChatHub.create_session()
  │                                           ChatSession{agent_id, user_id, client_id, ...}
  │ WS /chat/ws?token=…&session_id=… (JWT) ─► auth + ownership check (before accept)
  │ ◄──────────── session_snapshot ────────── subscribe + history (atomic)
  │ ───────────── user_message ─────────────► start_user_turn
  │                                           runner task (one per session)
  │                                           asyncio.to_thread(graph.stream)
  │                                           nodes.generate_answer
  │                                             └─ rag.generate_answer(stream=True, on_token=…)
  │ ◄──────────── token_chunk ──────────────── ChatChannel.publish → every subscriber
  │ ───────────── interrupt_requested ───────► abort_event.set()
  │ ◄──────────── generation_interrupted ──── partial message kept + marked interrupted
  │ ───────────── (new_input) ───────────────► new user turn + new assistant message
  │ ◄──────────── generation_finalized ─────── final guarded answer / replaced / memory
  │ ◄──────────── generation_completed ───────
```

- **Pub/sub**: `ChatChannel` owns the subscriber queues for one session
  (`chat.<session_id>` semantics). The producer is one runner task per session;
  the consumers are the WebSocket connections. N viewers → one agent run.
- **Single process**: the hub and history are in memory, so the Inventory API
  runs one uvicorn process (the Docker command already does). Redis is not
  required by this deliverable.

## ChatSession entity

| Field | Value |
| --- | --- |
| `session_id` | `chat_<uuid12>` |
| `agent_id` | `first_line_support` |
| `user_id` | authenticated user id (string) |
| `client_id` | request value or `client_<uuid12>` |
| `status` | `active` \| `interrupted` \| `closed` |
| `created_at` | timezone-aware ISO-8601 |

`POST /chat/sessions` creates the thread; `GET /chat/sessions/{id}` is the
UI preflight that detects an API restart (404 → create a fresh session). Both
require the backoffice JWT. Only the owner may read the session or open its
socket.

## Wire contract

Envelope: `{"event": "<name>", "data": {...}}`.

| Direction | Event | Data | Notes |
| --- | --- | --- | --- |
| C→S | `user_message` | `session_id`, `text` | 1–2000 chars. During a generation the server returns `error:generation_in_progress`; clients interrupt instead. |
| C→S | `interrupt_requested` | `session_id`, `new_input` | 1–2000 chars. Aborts the active generation; starts a new turn. If idle, starts a normal turn. |
| S→C | `session_snapshot` | `session_id`, `messages[]` | First frame after accept and on every reconnect. Message fields: `message_id`, `role`, `text`, `status` (`streaming`/`completed`/`interrupted`/`failed`), `sequence`, `created_at`, `memory_proposal`, `memory_decision`. |
| S→C | `user_message` | `session_id`, `text` | Echo of the accepted turn, broadcast to every subscriber. |
| S→C | `generation_started` | `session_id`, `message_id` | Extra; creates the assistant bubble before the first token. |
| S→C | `token_chunk` | `session_id`, `token`, `sequence` | 1-based per assistant message; duplicates/out-of-order sequences are ignored. |
| S→C | `generation_finalized` | `session_id`, `message_id`, `answer`, `replaced`, `memory_proposal`, `memory_decision` | Extra; final guarded/composed answer. `replaced` is true when a streamed draft differs from the final answer. Deterministic/tool answers arrive here in full. |
| S→C | `generation_completed` | `session_id`, `message_id` | Exact briefing payload. |
| S→C | `generation_interrupted` | `session_id`, `message_id`, `status: "interrupted"` | Exact briefing payload; the partial text stays in history. |
| S→C | `error` | `session_id`, `code`, `detail` | Extra; recoverable protocol/generation errors. |

Pre-accept close codes: `4401` missing/invalid JWT, `4400` missing
`session_id`, `4404` unknown or foreign session. No chat frame is sent to an
unauthenticated client. The token is a query parameter because browsers cannot
set an `Authorization` header on a WebSocket. The application never logs the
token or message text; production deployments should redact the query string in
uvicorn/proxy access logs and use WSS.

## Token streaming

`langchain-openai` is not installed and the agent's answer comes from a raw
OpenAI-compatible client, so LangGraph's `messages` mode cannot see these
tokens. The runner therefore uses **`stream_mode=["updates", "custom"]`**:

1. The runner registers a `TokenSink` keyed by the turn's `run_id` in
   `support_agent/streaming.py`.
2. `nodes.generate_answer` finds the sink and passes an `on_token` callback to
   `rag.generate_answer`. The callback uses LangGraph's `get_stream_writer()`.
3. `rag.generate_answer` calls `chat.completions.create(..., stream=True)`,
   forwards every non-empty delta, and always closes the underlying stream.
4. The runner forwards custom chunks to the hub, which assigns `sequence`,
   appends to the assistant message, and publishes `token_chunk`.

The REST path registers no sink and never requests a stream, so
`POST /agent/query` is byte-for-byte unchanged.

**Per-turn checkpoint thread.** Each turn uses
`thread_id=f"{session_id}:{run_id}"` with `conversation_id=session_id`. Reusing
`session_id` as the thread would merge stale state into later turns;
`memory_nodes.route_after_resolve` reads `proposal_ack_text`, and
`nodes._pending_source` checks key presence (`context`, `tool_result`,
`inventory_result`). The agent state has no message list, so rehydration is the
hub's `session_snapshot`, which the briefing explicitly allows ("checkpoint
and/or message history").

## Abort semantics

- Each `Generation` owns a `threading.Event`. `interrupt_requested` sets it and
  the hub immediately marks the partial assistant message `interrupted`,
  publishes `generation_interrupted`, clears the active generation, and starts
  the new turn with `new_input`.
- The next `TokenSink.emit` raises `GenerationAborted`, a `BaseException`
  subclass so the node's `except Exception` and LangGraph's retry handling do
  not swallow it. `rag.generate_answer` closes the HTTP stream in `finally`.
- Every `append_token`/`finalize_generation` call is checked against the active
  generation id, so a late token or a late finalization from an abandoned
  thread is dropped. The old assistant message is never overwritten; the next
  turn gets a new `message_id`.
- Ordering under one hub lock: `generation_interrupted` → `user_message`
  (new input) → `generation_started` → new tokens. Any old token that wins the
  lock before the interrupt appears before it; every later one is dropped.

## Reconnect and rehydration

The UI stores only `nexova.chat.session_id`. On connect the server subscribes
the socket and queues `session_snapshot` atomically, before live tokens, so
there is no gap or overlap. A reconnecting client:
- reuses the same `session_id` and JWT query param,
- backs off progressively (1 s, 2 s, 4 s … capped at 30 s, jitter) via the
  existing `computeBackoffDelay`,
- replaces its transcript from the snapshot, marks a `streaming` message as
  the active turn, and ignores token sequences it already has.

A dropped socket does not cancel the generation; a later viewer receives the
completed answer in the snapshot. In-memory sessions do not survive an API
restart: the preflight `GET` returns 404 and the UI creates a new session.

## Guardrail reconciliation

Tokens are visible before `guard_output` runs. `generation_finalized` carries
the final guarded answer and `replaced`; the UI replaces the bubble and shows
"Final answer updated after verification." A blocked draft is briefly visible;
buffering the whole answer would defeat live streaming, so this is an explicit
tradeoff. Only `generate_answer` produces real model tokens; deterministic,
tool, guardrail, and acknowledgement answers are delivered whole by
`generation_finalized` — the server never fabricates token chunks.

## Configuration

No new environment variables. The UI reuses `NEXT_PUBLIC_INVENTORY_API_URL`
(default `http://localhost:8001`) and `nexova.auth.token`; the backend reuses
`JWT_SECRET_KEY`, the TinyDB user store, the agent checkpointer, and
`get_compiled_graph`. `websockets 17.1` is already installed via uvicorn.

Run the Inventory API as a single process (`uvicorn main:app`, as the Docker
command does); the in-memory hub and sessions are not shared across workers.

## Manual verification

```bash
# 1. Start the auth API (:8000) and the Inventory API (:8001), then the UI.
cd backrooms/services/Inventory-API
uvicorn main:app --reload --port 8001
cd uis/backoffice && npm run dev -- -p 3001

# 2. Log in at http://localhost:3001/login, copy the token from localStorage
#    key nexova.auth.token, create a session, and print the first frame.
TOKEN=<jwt>
SESSION=$(curl -s -X POST http://localhost:8001/chat/sessions \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"agent_id":"first_line_support"}' | jq -r .session_id)

python - "$TOKEN" "$SESSION" <<'PY'
import asyncio, json, sys, websockets

async def main(token, session_id):
    url = f"ws://localhost:8001/chat/ws?session_id={session_id}&token={token}"
    async with websockets.connect(url) as ws:
        print(json.loads(await ws.recv()))  # session_snapshot
        await ws.send(json.dumps({
            "event": "user_message",
            "data": {"session_id": session_id,
                     "text": "How much is the 8-week programme?"},
        }))
        while True:
            frame = json.loads(await ws.recv())
            print(frame["event"])
            if frame["event"] in {"generation_completed",
                                  "generation_interrupted"}:
                break

asyncio.run(main(sys.argv[1], sys.argv[2]))
PY

# 3. Interrupt: while tokens are arriving, send
#    {"event":"interrupt_requested","data":{"session_id":"…",
#     "new_input":"actually my question was about the invoice"}}
#    Expect generation_interrupted, no further old token_chunk frames, the
#    partial message kept as interrupted, then a new generation_started with a
#    different message_id and the redirected reply.

# 4. Reconnect: close and reopen with the same session_id; the first frame is
#    a session_snapshot containing the previous user/assistant messages.

# 5. Browser: /assistant streams tokens live; submitting while streaming shows
#    "Send & interrupt"; DevTools → Network → WS shows the frames. Toggle
#    offline/online to see "Reconnecting…" then snapshot rehydration.
```

## Tests

- `backrooms/services/support_agent/tests/test_streaming.py` — sink/abort hook.
- `backrooms/services/support_agent/tests/test_chat_events.py` — exact
  briefing payloads and inbound validation.
- `backrooms/services/support_agent/tests/test_chat_hub.py` — pub/sub fan-out,
  atomic snapshot, interrupt keeps partial text, late tokens dropped.
- `backrooms/services/support_agent/tests/test_chat_runner.py` — real graph +
  fake RAG: token order, interrupt aborts, per-turn thread ids, deterministic
  answers, failure mapping.
- `backrooms/services/Inventory-API/tests/test_chat_websocket.py` — auth and
  ownership rejection before accept, snapshot first, token contract, interrupt,
  busy turn, reconnect, two subscribers, malformed frames.
- `tests/pipelines/test_rag.py` — streaming callback, stream close on abort,
  unchanged non-streaming path.
- `uis/backoffice/lib/__tests__/chat.test.ts` and `chat-session.test.ts` — URL
  building, event parsing, reducer, session HTTP helpers.

Validation run: 800 backend tests and 225 Jest tests pass; TypeScript, ESLint,
and `next build` pass.

Live verification against the local Docker stack (2026-12-08): a policy
question streamed 34 `token_chunk` frames and completed; interrupting after
three chunks emitted `generation_interrupted` with the first message id, kept
48 characters of partial text, started a different message id, and a reconnect
with the same `session_id` restored the four-message transcript
(`user`, `assistant:interrupted`, `user`, `assistant:completed`). The redirected
turn completed through `generation_finalized` because it took a deterministic
answer path — the server correctly did not fabricate token chunks.

## Design-question answers

1. **Why WebSockets instead of SSE?** The interrupt and redirected input must
   share the ordered channel with the token stream. SSE is one-way; an
   interrupt would race on a separate request and could not be tied to the
   in-flight generation.
2. **Multiple clients on one session?** A per-session `ChatChannel` fans events
   out to every subscriber queue, and one producer task per session means a
   second viewer receives the same events without a second agent call.
3. **Stream abort vs. LangGraph HITL `interrupt()`?** No HITL pause is used.
   The hub-owned `threading.Event` makes the token sink raise
   `GenerationAborted`, the RAG stream closes, and the partial message is marked
   interrupted. The next turn uses a new message id and the new input; the
   interrupted message is never overwritten.
