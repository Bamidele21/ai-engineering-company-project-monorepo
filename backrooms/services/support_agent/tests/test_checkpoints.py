"""Checkpoint inspection, restart recovery, and thread isolation tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from services.support_agent import nodes
from services.support_agent.checkpoints import checkpoint_db_path
from services.support_agent.graph import build_graph
from services.support_agent.state import OUTCOME_ANSWERED

from .fakes import PRICING_CONTEXT, make_generate, make_retrieve


def _saver(path):
    connection = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return connection, saver


def test_intermediate_checkpoint_is_inspectable_and_resumable(tmp_path, monkeypatch):
    retrieve = make_retrieve()
    generate = make_generate()
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", retrieve)
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", generate)

    db_path = tmp_path / "checkpoints.sqlite"
    config = {"configurable": {"thread_id": "resume-thread"}}

    connection, saver = _saver(db_path)
    graph = build_graph(checkpointer=saver, interrupt_before=["generate_answer"])
    graph.invoke({"question": "training price?"}, config)

    interrupted = graph.get_state(config)
    assert interrupted.next == ("generate_answer",)
    assert interrupted.values["context"] == PRICING_CONTEXT
    assert "answer" not in interrupted.values
    assert generate.calls == []

    # Simulate a process restart: reopen the database with a fresh saver/graph.
    connection.close()
    connection2, saver2 = _saver(db_path)
    restarted = build_graph(checkpointer=saver2)

    recovered = restarted.get_state(config)
    assert recovered.values["context"] == PRICING_CONTEXT

    restarted.invoke(None, config)
    completed = restarted.get_state(config)
    connection2.close()

    assert completed.values["outcome"] == OUTCOME_ANSWERED
    assert "6,200" in completed.values["answer"]
    assert len(generate.calls) == 1


def test_checkpoint_db_path_defaults_to_absolute_runtime_file(monkeypatch):
    monkeypatch.delenv("AGENT_CHECKPOINT_DB", raising=False)

    path = Path(checkpoint_db_path())

    assert path.is_absolute()
    assert path.name == "agent_checkpoints.sqlite"


def test_checkpoint_db_path_resolves_repo_relative(monkeypatch):
    monkeypatch.setenv(
        "AGENT_CHECKPOINT_DB", "backrooms/services/.runtime/x.sqlite"
    )

    path = Path(checkpoint_db_path())

    assert path.is_absolute()
    assert path.as_posix().endswith("backrooms/services/.runtime/x.sqlite")


def test_checkpoint_db_path_supports_memory(monkeypatch):
    monkeypatch.setenv("AGENT_CHECKPOINT_DB", ":memory:")

    assert checkpoint_db_path() == ":memory:"


def test_threads_have_isolated_checkpoints():
    graph = build_graph(checkpointer=MemorySaver())

    first = graph.get_state({"configurable": {"thread_id": "isolated-a"}})
    second = graph.get_state({"configurable": {"thread_id": "isolated-b"}})

    assert first.values == {}
    assert second.values == {}
