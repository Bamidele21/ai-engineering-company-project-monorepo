"""Lazy database engine for the Celery worker and CLI.

The FastAPI process uses ``Inventory-API/database.py``; the worker is a separate
process and cannot import that hyphenated app root, so it builds its own engine
from the same ``DATABASE_URL``. Tests monkeypatch ``get_engine`` or
``_engine`` with an isolated SQLite engine.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine

try:  # Load the repo-root .env for host-run workers without overriding Docker env.
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
except Exception:  # pragma: no cover - dotenv is optional at import time
    pass

_engine: Engine | None = None


class DatabaseUnavailableError(RuntimeError):
    """Raised when no database connection is configured."""


def _database_url() -> str:
    url = os.getenv("DATABASE_URL") or os.getenv("SUPABASE_URL")
    if not url:
        raise DatabaseUnavailableError(
            "DATABASE_URL must be configured to process RFP tickets"
        )
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    return url


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(_database_url(), pool_pre_ping=True)
    return _engine


def reset_engine() -> None:
    """Dispose the cached engine (tests and after config changes)."""

    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


@contextmanager
def session_scope() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
