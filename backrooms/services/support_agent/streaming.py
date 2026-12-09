"""Token-streaming hooks for the support agent.

The chat WebSocket runner registers a :class:`TokenSink` for a graph run; the
answer-generation node looks it up by ``run_id`` and forwards OpenAI deltas to
it. The REST ``POST /agent/query`` path never registers a sink, so it keeps the
existing non-streaming behavior.

The abort exception deliberately inherits from ``BaseException``: the answer
node catches ``Exception`` broadly to map generation failures to a safe state,
and a user interrupt must not be converted into an ordinary generation error.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

TokenWriter = Callable[[dict[str, Any]], None]
TokenCallback = Callable[[str], None]


class GenerationAborted(BaseException):
    """Raised from the token callback to stop an in-flight generation."""


@dataclass
class TokenSink:
    """The chat run's view of one generation's token stream and abort flag."""

    run_id: str
    abort_event: threading.Event = field(default_factory=threading.Event)

    @property
    def aborted(self) -> bool:
        return self.abort_event.is_set()

    def emit(self, token: str, writer: TokenWriter) -> None:
        """Forward one token, or abort the graph at the next token boundary."""

        if not token:
            return
        if self.abort_event.is_set():
            raise GenerationAborted("generation aborted by client")
        writer({"type": "token", "token": token})

    def make_writer(self, writer: TokenWriter) -> TokenCallback:
        def on_token(token: str) -> None:
            self.emit(token, writer)

        return on_token


_lock = threading.Lock()
_sinks: dict[str, TokenSink] = {}


def register_token_sink(sink: TokenSink) -> None:
    with _lock:
        _sinks[sink.run_id] = sink


def get_token_sink(run_id: str | None) -> TokenSink | None:
    if not run_id:
        return None
    with _lock:
        return _sinks.get(run_id)


def unregister_token_sink(run_id: str | None) -> None:
    if not run_id:
        return
    with _lock:
        _sinks.pop(run_id, None)


def reset_token_sinks() -> None:
    """Clear the registry (tests and application shutdown)."""

    with _lock:
        _sinks.clear()


__all__ = [
    "GenerationAborted",
    "TokenCallback",
    "TokenSink",
    "TokenWriter",
    "get_token_sink",
    "register_token_sink",
    "reset_token_sinks",
    "unregister_token_sink",
]
