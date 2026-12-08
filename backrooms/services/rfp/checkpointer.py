"""Durable LangGraph checkpointer for the RFP approval graph.

Production uses Postgres/Supabase (`langgraph-checkpoint-postgres` + psycopg3).
Tests and the offline E2E helper inject ``MemorySaver`` instead. The saver is a
process-wide singleton because the Celery worker is a prefork process; each
child gets its own connection.

Supabase's transaction pooler (port 6543) does not support prepared statements,
so the connection is opened with ``prepare_threshold=None``. ``setup()`` is
idempotent and runs once per process. A session/direct URL can be supplied via
``RFP_APPROVAL_CHECKPOINT_URL`` if the pooler rejects the checkpoint DDL.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from data.pipelines.rfp_approval import settings

logger = logging.getLogger("nexova.rfp.approval.checkpointer")

_lock = threading.Lock()
_checkpointer: Any | None = None
_connection: Any | None = None
_setup_attempted = False

MEMORY = "memory"
POSTGRES = "postgres"
# Arbitrary stable key for the cross-process setup lock. Every Celery prefork
# child opens its own connection and would otherwise race on the
# checkpoint_migrations primary key.
_SETUP_LOCK_KEY = 7_211_940_313


def _normalized_url() -> str:
    url = settings.checkpoint_url().strip()
    if not url:
        return ""
    if url.startswith("postgresql+psycopg2://"):
        url = "postgresql://" + url[len("postgresql+psycopg2://") :]
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    return url


def _mode() -> str:
    mode = settings.checkpointer_mode()
    if mode == MEMORY:
        return MEMORY
    url = _normalized_url()
    if not url.startswith(("postgresql://", "postgres://")):
        # Tests use ``DATABASE_URL=sqlite://``; never try a SQLite URL with psycopg.
        return MEMORY
    if mode == POSTGRES:
        return POSTGRES
    return MEMORY


def _setup_with_cross_process_lock(saver: Any, connection: Any) -> None:
    """Serialize checkpoint migrations across Celery prefork children."""

    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", (_SETUP_LOCK_KEY,))
    try:
        saver.setup()
    finally:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK_KEY,))
        except Exception:  # noqa: BLE001 - unlock is best-effort on failure
            logger.exception("RFP approval checkpointer setup unlock failed")


def get_checkpointer() -> Any:
    """Return the process-wide durable saver (or MemorySaver in tests)."""

    global _checkpointer, _connection, _setup_attempted
    with _lock:
        if _checkpointer is not None:
            return _checkpointer

        if _mode() == MEMORY:
            from langgraph.checkpoint.memory import MemorySaver

            _checkpointer = MemorySaver()
            _setup_attempted = True
            return _checkpointer

        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row

        url = _normalized_url()
        _connection = psycopg.connect(
            url,
            autocommit=True,
            prepare_threshold=None,
            row_factory=dict_row,
        )
        saver = PostgresSaver(_connection)
        try:
            _setup_with_cross_process_lock(saver, _connection)
        except Exception:
            _connection.close()
            _connection = None
            raise
        _checkpointer = saver
        _setup_attempted = True
        logger.info("RFP approval Postgres checkpointer ready")
        return _checkpointer


def warm_checkpointer() -> bool:
    """Try to initialize the saver at worker start without blocking startup."""

    try:
        get_checkpointer()
        return True
    except Exception:  # noqa: BLE001 - worker must still start; tasks fail truthfully
        logger.exception(
            "RFP approval checkpointer unavailable at worker start; "
            "approval tasks will fail truthfully until it is reachable"
        )
        return False


def reset_checkpointer() -> None:
    """Drop the cached saver/connection (tests and explicit recovery)."""

    global _checkpointer, _connection, _setup_attempted
    with _lock:
        if _connection is not None:
            try:
                _connection.close()
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass
        _connection = None
        _checkpointer = None
        _setup_attempted = False


def close_checkpointer() -> None:
    reset_checkpointer()


def checkpointer_info() -> dict[str, Any]:
    """Safe diagnostics for logs/tests; never includes the connection URL."""

    return {
        "mode": _mode(),
        "ready": _checkpointer is not None,
        "setup_attempted": _setup_attempted,
    }


__all__ = [
    "MEMORY",
    "POSTGRES",
    "checkpointer_info",
    "close_checkpointer",
    "get_checkpointer",
    "reset_checkpointer",
    "warm_checkpointer",
]
