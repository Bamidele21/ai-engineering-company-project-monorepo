"""In-memory per-session pub/sub and transcript store for the chat WebSocket.

Producer/consumer boundary: the runner publishes named events to a
:class:`ChatChannel`; every connected WebSocket owns a :class:`Subscription`
queue. One session has exactly one active generation, so several viewers share
one agent run.

All state mutations and queue scheduling happen under one re-entrant lock. A
worker thread may publish too (token chunks); ``call_soon_threadsafe`` puts the
event on the subscriber's event loop in publish order, so no lock is ever held
across an ``await``.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from .events import (
    EVENT_ERROR,
    EVENT_GENERATION_COMPLETED,
    EVENT_GENERATION_FINALIZED,
    EVENT_GENERATION_INTERRUPTED,
    EVENT_GENERATION_STARTED,
    EVENT_SESSION_SNAPSHOT,
    EVENT_TOKEN_CHUNK,
    EVENT_USER_MESSAGE,
    envelope,
    error_payload,
    generation_completed_payload,
    generation_finalized_payload,
    generation_interrupted_payload,
    generation_started_payload,
    session_snapshot_payload,
    token_chunk_payload,
    user_message_payload,
)
from .models import (
    AGENT_ID,
    ChatMessage,
    ChatSession,
    Generation,
    new_generation_id,
    new_message_id,
    new_session_id,
)

logger = logging.getLogger("nexova.chat.hub")

MAX_HISTORY_MESSAGES = 200


class SessionBusyError(RuntimeError):
    """Raised when a new turn starts while another generation is active."""


@dataclass(eq=False)
class Subscription:
    session_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[dict[str, Any]]
    closed: bool = False


@dataclass
class ChatSessionState:
    session: ChatSession
    messages: list[ChatMessage] = field(default_factory=list)
    subscriptions: set[Subscription] = field(default_factory=set)
    generation: Generation | None = None


class ChatChannel:
    """One session's subscriber set; the only way events reach a socket."""

    def __init__(self, state: ChatSessionState, lock: threading.RLock) -> None:
        self._state = state
        self._lock = lock

    @property
    def session_id(self) -> str:
        return self._state.session.session_id

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> Subscription:
        """Register a consumer and queue the rehydration snapshot first."""

        subscription = Subscription(
            session_id=self.session_id,
            loop=loop,
            queue=asyncio.Queue(),
        )
        with self._lock:
            self._state.subscriptions.add(subscription)
            subscription.queue.put_nowait(
                envelope(
                    EVENT_SESSION_SNAPSHOT,
                    session_snapshot_payload(
                        session_id=self.session_id,
                        messages=self._state.messages,
                    ),
                )
            )
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        with self._lock:
            self._state.subscriptions.discard(subscription)
            subscription.closed = True

    def publish(self, event: str, data: dict[str, Any]) -> None:
        """Fan one event out to every live subscriber, in order."""

        wire = envelope(event, data)
        with self._lock:
            for subscription in list(self._state.subscriptions):
                if subscription.closed:
                    continue
                try:
                    subscription.loop.call_soon_threadsafe(
                        subscription.queue.put_nowait, wire
                    )
                except RuntimeError:
                    # The subscriber's loop is gone; stop trying to feed it.
                    subscription.closed = True
                    self._state.subscriptions.discard(subscription)


class ChatHub:
    """Process-wide registry of ChatSessions and their channels."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, ChatSessionState] = {}

    # -- sessions ---------------------------------------------------------

    def create_session(
        self,
        *,
        user_id: str,
        agent_id: str = AGENT_ID,
        client_id: str | None = None,
    ) -> ChatSession:
        with self._lock:
            session = ChatSession(
                session_id=new_session_id(),
                agent_id=agent_id,
                user_id=str(user_id),
                client_id=client_id or f"client_{uuid4().hex[:12]}",
            )
            self._sessions[session.session_id] = ChatSessionState(
                session=session
            )
            return session

    def get_session(self, session_id: str) -> ChatSession | None:
        with self._lock:
            state = self._sessions.get(session_id)
            return state.session if state is not None else None

    def get_channel(self, session_id: str) -> ChatChannel | None:
        with self._lock:
            state = self._sessions.get(session_id)
            return ChatChannel(state, self._lock) if state is not None else None

    def subscribe(
        self, session_id: str, loop: asyncio.AbstractEventLoop
    ) -> Subscription | None:
        channel = self.get_channel(session_id)
        return channel.subscribe(loop) if channel is not None else None

    def unsubscribe(self, subscription: Subscription) -> None:
        channel = self.get_channel(subscription.session_id)
        if channel is not None:
            channel.unsubscribe(subscription)

    def snapshot_payload(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return None
            return session_snapshot_payload(
                session_id=session_id, messages=state.messages
            )

    # -- turns ------------------------------------------------------------

    def start_user_turn(self, session_id: str, text: str) -> Generation:
        """Append the user turn and open a new assistant message."""

        with self._lock:
            state = self._state(session_id)
            if state.generation is not None:
                raise SessionBusyError(session_id)
            channel = ChatChannel(state, self._lock)

            self._append(
                state,
                ChatMessage(
                    message_id=new_message_id(),
                    role="user",
                    text=text,
                    status="completed",
                ),
            )
            channel.publish(
                EVENT_USER_MESSAGE,
                user_message_payload(session_id=session_id, text=text),
            )

            assistant = ChatMessage(
                message_id=new_message_id(),
                role="assistant",
                text="",
                status="streaming",
            )
            self._append(state, assistant)
            generation = Generation(
                generation_id=new_generation_id(),
                message_id=assistant.message_id,
            )
            state.generation = generation
            state.session.status = "active"
            channel.publish(
                EVENT_GENERATION_STARTED,
                generation_started_payload(
                    session_id=session_id, message_id=assistant.message_id
                ),
            )
            return generation

    def append_token(
        self, session_id: str, generation_id: str, token: str
    ) -> int | None:
        """Append one real model token; drop it if the turn was superseded."""

        if not token:
            return None
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return None
            generation = state.generation
            if (
                generation is None
                or generation.generation_id != generation_id
                or generation.abort_event.is_set()
            ):
                return None
            message = self._find_message(state, generation.message_id)
            if message is None or message.status != "streaming":
                return None
            generation.sequence += 1
            generation.streamed_text += token
            message.text += token
            message.sequence = generation.sequence
            ChatChannel(state, self._lock).publish(
                EVENT_TOKEN_CHUNK,
                token_chunk_payload(
                    session_id=session_id,
                    token=token,
                    sequence=generation.sequence,
                ),
            )
            return generation.sequence

    def finalize_generation(
        self,
        session_id: str,
        generation_id: str,
        *,
        answer: str,
        replaced: bool,
        memory_proposal: dict[str, Any] | None,
        memory_decision: dict[str, Any] | None,
    ) -> bool:
        """Store the guarded answer and complete the turn."""

        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return False
            generation = state.generation
            if (
                generation is None
                or generation.generation_id != generation_id
                or generation.abort_event.is_set()
            ):
                return False
            message = self._find_message(state, generation.message_id)
            if message is None:
                return False

            message.text = answer
            message.status = "completed"
            message.memory_proposal = memory_proposal
            message.memory_decision = memory_decision
            state.generation = None
            state.session.status = "active"
            channel = ChatChannel(state, self._lock)
            channel.publish(
                EVENT_GENERATION_FINALIZED,
                generation_finalized_payload(
                    session_id=session_id,
                    message_id=generation.message_id,
                    answer=answer,
                    replaced=replaced,
                    memory_proposal=memory_proposal,
                    memory_decision=memory_decision,
                ),
            )
            channel.publish(
                EVENT_GENERATION_COMPLETED,
                generation_completed_payload(
                    session_id=session_id, message_id=generation.message_id
                ),
            )
            return True

    def interrupt_generation(self, session_id: str) -> Generation | None:
        """Abort the active generation, keeping the partial assistant text."""

        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return None
            generation = state.generation
            if generation is None:
                return None

            generation.abort_event.set()
            message = self._find_message(state, generation.message_id)
            if message is not None:
                message.status = "interrupted"
            state.generation = None
            state.session.status = "interrupted"
            ChatChannel(state, self._lock).publish(
                EVENT_GENERATION_INTERRUPTED,
                generation_interrupted_payload(
                    session_id=session_id, message_id=generation.message_id
                ),
            )
            return generation

    def fail_generation(
        self,
        session_id: str,
        generation_id: str,
        *,
        code: str,
        detail: str,
    ) -> bool:
        """Mark a turn failed and publish a safe error event."""

        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return False
            generation = state.generation
            if generation is None or generation.generation_id != generation_id:
                return False
            message = self._find_message(state, generation.message_id)
            if message is not None:
                message.status = "failed"
            state.generation = None
            state.session.status = "active"
            ChatChannel(state, self._lock).publish(
                EVENT_ERROR,
                error_payload(session_id=session_id, code=code, detail=detail),
            )
            return True

    def publish_error(self, session_id: str, *, code: str, detail: str) -> None:
        """Report a recoverable protocol error without touching the turn."""

        channel = self.get_channel(session_id)
        if channel is not None:
            channel.publish(
                EVENT_ERROR,
                error_payload(session_id=session_id, code=code, detail=detail),
            )

    # -- lifecycle --------------------------------------------------------

    def shutdown(self) -> None:
        """Abort generations and close subscriptions (app shutdown/tests)."""

        with self._lock:
            for state in self._sessions.values():
                if state.generation is not None:
                    state.generation.abort_event.set()
                    state.generation = None
                for subscription in list(state.subscriptions):
                    subscription.closed = True
                state.subscriptions.clear()
            self._sessions.clear()

    # -- helpers ----------------------------------------------------------

    def _state(self, session_id: str) -> ChatSessionState:
        state = self._sessions.get(session_id)
        if state is None:
            raise KeyError(session_id)
        return state

    @staticmethod
    def _find_message(
        state: ChatSessionState, message_id: str
    ) -> ChatMessage | None:
        for message in state.messages:
            if message.message_id == message_id:
                return message
        return None

    @staticmethod
    def _append(state: ChatSessionState, message: ChatMessage) -> None:
        state.messages.append(message)
        overflow = len(state.messages) - MAX_HISTORY_MESSAGES
        if overflow > 0:
            del state.messages[:overflow]


_hub: ChatHub | None = None


def get_chat_hub() -> ChatHub:
    global _hub
    if _hub is None:
        _hub = ChatHub()
    return _hub


def reset_chat_hub() -> ChatHub | None:
    """Drop the singleton, aborting anything still in flight."""

    global _hub
    hub = _hub
    _hub = None
    if hub is not None:
        hub.shutdown()
    return hub


__all__ = [
    "ChatChannel",
    "ChatHub",
    "ChatSessionState",
    "MAX_HISTORY_MESSAGES",
    "SessionBusyError",
    "Subscription",
    "get_chat_hub",
    "reset_chat_hub",
]
