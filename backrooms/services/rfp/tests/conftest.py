"""Test bootstrap for the RFP backend domain."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

TESTS_ROOT = Path(__file__).resolve().parent
BACKROOMS_ROOT = TESTS_ROOT.parents[2]
REPO_ROOT = BACKROOMS_ROOT.parent
for candidate in (REPO_ROOT, BACKROOMS_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

os.environ.setdefault("DATABASE_URL", "sqlite://")

from services.rfp import db as rfp_db  # noqa: E402
from services.rfp.storage import ensure_rfp_schema  # noqa: E402


@pytest.fixture(autouse=True)
def _disable_response_auto_start(monkeypatch):
    """Keep Part 1/2 runner assertions deterministic; auto-start has own tests."""

    monkeypatch.setenv("RFP_RESPONSE_AUTO_START", "0")
    monkeypatch.setenv("RFP_APPROVAL_AUTO_START", "0")
    monkeypatch.setenv("RFP_APPROVAL_CHECKPOINTER", "memory")


@pytest.fixture()
def rfp_engine(monkeypatch):
    """An isolated in-memory SQLite engine wired into the worker DB handle."""

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    ensure_rfp_schema(engine)
    monkeypatch.setattr(rfp_db, "get_engine", lambda: engine)
    try:
        yield engine
    finally:
        engine.dispose()
