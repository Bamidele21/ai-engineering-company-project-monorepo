"""Durable checkpointer configuration for the support-agent graph.

The milestone instance uses a local SQLite checkpoint database so a run can be
inspected and resumed after the graph process is rebuilt. Tests use an
in-memory saver (``AGENT_CHECKPOINT_DB=""`` or ``":memory:"``) so no file is
created.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from typing import Any

DEFAULT_DB_NAME = "agent_checkpoints.sqlite"
_SERVICES_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _SERVICES_DIR.parent.parent
_DEFAULT_DB_PATH = _SERVICES_DIR / ".runtime" / DEFAULT_DB_NAME

_lock = threading.Lock()
_checkpointer: Any | None = None
_connection: sqlite3.Connection | None = None


def checkpoint_db_path() -> str:
    """Return the configured checkpoint path (``""`` means in-memory).

    Relative paths are resolved against the repository root so the documented
    ``backrooms/services/.runtime/...`` example works regardless of the process
    working directory.
    """

    configured = os.getenv("AGENT_CHECKPOINT_DB")
    if configured is None:
        return str(_DEFAULT_DB_PATH)

    cleaned = configured.strip()
    if not cleaned or cleaned == ":memory:":
        return cleaned

    path = Path(cleaned)
    if not path.is_absolute():
        path = _REPO_ROOT / path
    return str(path)


def get_checkpointer() -> Any:
    """Return a process-wide checkpointer, creating it on first use."""

    global _checkpointer, _connection
    with _lock:
        if _checkpointer is not None:
            return _checkpointer

        path = checkpoint_db_path()
        if not path or path == ":memory:":
            from langgraph.checkpoint.memory import MemorySaver

            _checkpointer = MemorySaver()
            return _checkpointer

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        _connection = sqlite3.connect(path, check_same_thread=False)
        from langgraph.checkpoint.sqlite import SqliteSaver

        saver = SqliteSaver(_connection)
        saver.setup()
        _checkpointer = saver
        return _checkpointer


def close_checkpointer() -> None:
    """Close the SQLite connection (no-op for the in-memory saver)."""

    global _checkpointer, _connection
    with _lock:
        if _connection is not None:
            _connection.close()
        _connection = None
        _checkpointer = None
