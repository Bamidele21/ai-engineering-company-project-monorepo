"""Graph execution adapter for the chat WebSocket.

This drives the same compiled support-agent graph as ``POST /agent/query``, but
with LangGraph's ``custom`` stream mode so the answer node can forward real
model tokens. Each turn gets a fresh checkpoint thread
(``{session_id}:{run_id}``) while ``conversation_id`` stays the session id.

The REST path is untouched: it never registers a token sink and keeps
``stream_mode="updates"``.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from typing import Any

from ..graph import get_compiled_graph
from ..state import OUTCOME_ERROR
from ..streaming import (
    GenerationAborted,
    TokenSink,
    register_token_sink,
    unregister_token_sink,
)
from ..tracing import build_run_config
from .hub import ChatHub, SessionBusyError, get_chat_hub
from .models import Generation

logger = logging.getLogger("nexova.chat.runner")

_AGENT_UNAVAILABLE = "The support assistant is unavailable right now."


class ChatRunner:
    """Owns the per-session producer tasks and the abort checks."""

    def __init__(
        self,
        hub: ChatHub,
        *,
        graph_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._hub = hub
        self._graph_factory = graph_factory or get_compiled_graph
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    # -- inbound dispatch -------------------------------------------------

    async def handle_user_message(
        self, *, session_id: str, text: str, user_id: str
    ) -> None:
        async with self._lock_for(session_id):
            try:
                generation = self._hub.start_user_turn(session_id, text)
            except SessionBusyError:
                self._hub.publish_error(
                    session_id,
                    code="generation_in_progress",
                    detail=(
                        "A response is already being generated; send an "
                        "interrupt_requested frame to redirect it."
                    ),
                )
                return
            self._spawn(session_id, text, user_id, generation)

    async def handle_interrupt(
        self, *, session_id: str, new_input: str, user_id: str
    ) -> None:
        async with self._lock_for(session_id):
            # Marks the partial message interrupted and drops late tokens.
            self._hub.interrupt_generation(session_id)
            try:
                generation = self._hub.start_user_turn(session_id, new_input)
            except SessionBusyError:  # pragma: no cover - defensive
                self._hub.publish_error(
                    session_id,
                    code="generation_in_progress",
                    detail="Could not start the redirected turn.",
                )
                return
            self._spawn(session_id, new_input, user_id, generation)

    def cancel_tasks(self) -> None:
        """Cancel local tasks (application shutdown)."""

        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            task.cancel()

    async def wait_for_idle(self) -> None:
        """Wait until every spawned generation task has finished."""

        while self._tasks:
            await asyncio.gather(
                *list(self._tasks.values()), return_exceptions=True
            )

    # -- producer ---------------------------------------------------------

    def _spawn(
        self,
        session_id: str,
        text: str,
        user_id: str,
        generation: Generation,
    ) -> None:
        task = asyncio.create_task(
            self._drive(session_id, text, user_id, generation)
        )
        self._tasks[generation.generation_id] = task
        task.add_done_callback(
            lambda _task: self._tasks.pop(generation.generation_id, None)
        )

    async def _drive(
        self,
        session_id: str,
        text: str,
        user_id: str,
        generation: Generation,
    ) -> None:
        loop = asyncio.get_running_loop()
        try:
            await asyncio.to_thread(
                self._run_graph, loop, session_id, text, user_id, generation
            )
        except asyncio.CancelledError:
            raise

    def _run_graph(
        self,
        loop: asyncio.AbstractEventLoop,
        session_id: str,
        text: str,
        user_id: str,
        generation: Generation,
    ) -> None:
        """Worker-thread body: stream the graph and publish its events."""

        run_id = str(uuid.uuid4())
        generation.run_id = run_id
        sink = TokenSink(run_id=run_id, abort_event=generation.abort_event)
        register_token_sink(sink)

        streamed: list[str] = []
        answer = ""
        outcome: str | None = None
        memory_proposal: dict[str, Any] | None = None
        memory_decision: dict[str, Any] | None = None

        def emit_token(token: str) -> None:
            try:
                loop.call_soon_threadsafe(
                    self._hub.append_token,
                    session_id,
                    generation.generation_id,
                    token,
                )
            except RuntimeError:
                # The event loop is gone (shutdown); the turn is abandoned.
                pass

        def schedule(callback: Callable[[], Any]) -> None:
            """Queue a hub mutation after every token already scheduled.

            Token chunks are published with ``call_soon_threadsafe``; the final
            state transition must join the same FIFO queue, otherwise a fast
            worker could complete the turn before the loop drains its tokens
            and ``append_token`` would correctly (but wrongly for the client)
            drop them.
            """

            try:
                loop.call_soon_threadsafe(callback)
            except RuntimeError:
                pass

        try:
            if generation.abort_event.is_set():
                return
            graph = self._graph_factory()
            initial_state = {
                "question": text,
                "run_id": run_id,
                "conversation_id": session_id,
                "user_id": user_id,
            }
            config = build_run_config(
                run_id=run_id,
                # A fresh thread per turn: AgentState has no message history,
                # and reusing a thread leaks presence-checked keys such as
                # context/tool_result/proposal_ack_text into later turns.
                thread_id=f"{session_id}:{run_id}",
                tags=["chat-ws"],
            )
            stream = graph.stream(
                initial_state,
                config=config,
                stream_mode=["updates", "custom"],
            )
            try:
                for mode, chunk in stream:
                    if generation.abort_event.is_set():
                        return
                    if mode == "custom":
                        if isinstance(chunk, dict) and chunk.get("type") == "token":
                            token = str(chunk.get("token") or "")
                            if token:
                                streamed.append(token)
                                emit_token(token)
                        continue
                    if mode != "updates" or not isinstance(chunk, dict):
                        continue
                    for _node_name, update in chunk.items():
                        if not isinstance(update, dict):
                            continue
                        if "answer" in update:
                            answer = str(update.get("answer") or "")
                        if "outcome" in update:
                            outcome = str(update.get("outcome") or "")
                        if "memory_proposal" in update:
                            memory_proposal = update.get("memory_proposal")
                        if "memory_decision" in update:
                            memory_decision = update.get("memory_decision")
            finally:
                close = getattr(stream, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:  # noqa: BLE001 - teardown only
                        logger.debug("chat graph stream close failed")
        except GenerationAborted:
            return
        except Exception:  # noqa: BLE001 - mapped to a safe error event
            if generation.abort_event.is_set():
                return
            logger.exception(
                "chat generation failed session=%s generation=%s",
                session_id,
                generation.generation_id,
            )
            schedule(
                lambda: self._hub.fail_generation(
                    session_id,
                    generation.generation_id,
                    code="internal_error",
                    detail=_AGENT_UNAVAILABLE,
                )
            )
            return
        finally:
            unregister_token_sink(run_id)

        if generation.abort_event.is_set():
            return
        if outcome == OUTCOME_ERROR or not answer.strip():
            schedule(
                lambda: self._hub.fail_generation(
                    session_id,
                    generation.generation_id,
                    code="agent_unavailable",
                    detail=_AGENT_UNAVAILABLE,
                )
            )
            return

        streamed_text = "".join(streamed)
        replaced = bool(streamed_text.strip()) and (
            answer.strip() != streamed_text.strip()
        )
        schedule(
            lambda: self._hub.finalize_generation(
                session_id,
                generation.generation_id,
                answer=answer,
                replaced=replaced,
                memory_proposal=memory_proposal,
                memory_decision=memory_decision,
            )
        )

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock


_runner: ChatRunner | None = None


def get_chat_runner() -> ChatRunner:
    global _runner
    if _runner is None:
        _runner = ChatRunner(get_chat_hub())
    return _runner


def reset_chat_runner() -> ChatRunner | None:
    global _runner
    runner = _runner
    _runner = None
    if runner is not None:
        runner.cancel_tasks()
    return runner


__all__ = [
    "ChatRunner",
    "get_chat_runner",
    "reset_chat_runner",
]
