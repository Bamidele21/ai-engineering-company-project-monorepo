"""Checkpointer selection tests (no live Postgres required)."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver

from services.rfp import checkpointer


def test_memory_mode_returns_a_memory_saver(monkeypatch):
    monkeypatch.setenv("RFP_APPROVAL_CHECKPOINTER", "memory")
    checkpointer.reset_checkpointer()
    try:
        saver = checkpointer.get_checkpointer()
        assert isinstance(saver, MemorySaver)
        info = checkpointer.checkpointer_info()
        assert info["mode"] == "memory"
        assert info["ready"] is True
    finally:
        checkpointer.reset_checkpointer()


def test_sqlite_database_url_falls_back_to_memory_in_tests(monkeypatch):
    monkeypatch.setenv("RFP_APPROVAL_CHECKPOINTER", "postgres")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.delenv("RFP_APPROVAL_CHECKPOINT_URL", raising=False)
    checkpointer.reset_checkpointer()
    try:
        assert isinstance(checkpointer.get_checkpointer(), MemorySaver)
        assert checkpointer.checkpointer_info()["mode"] == "memory"
    finally:
        checkpointer.reset_checkpointer()
