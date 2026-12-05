"""Tracing runner tests: ordering, sanitization, failures, and export."""

from __future__ import annotations

import json

from langgraph.checkpoint.memory import MemorySaver

from services.support_agent import nodes
from services.support_agent.graph import build_graph
from services.support_agent.state import OUTCOME_ANSWERED, OUTCOME_ERROR
from services.support_agent.tracing import (
    build_run_config,
    evidence_dir,
    read_trace_json,
    run_graph,
    tracing_enabled,
)

from .fakes import make_generate, make_retrieve


def _graph() -> object:
    return build_graph(checkpointer=MemorySaver())


def test_run_graph_records_ordered_sanitized_events(monkeypatch):
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve())
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", make_generate())

    result = run_graph(_graph(), "How much is the 8-week programme?")

    nodes_run = [event["node"] for event in result.trace["events"]]
    assert nodes_run == [
        "receive_question",
        "classify_request",
        "retrieve_context",
        "generate_answer",
    ]
    retrieve_event = result.trace["events"][2]
    assert retrieve_event["context_count"] == 1
    assert retrieve_event["source_documents"] == ["pricing-model"]
    assert "text" not in retrieve_event
    assert "starting at 6,200 USD" not in json.dumps(result.trace["events"])
    assert result.outcome == OUTCOME_ANSWERED
    assert result.trace["run_id"] == result.run_id
    assert result.trace["trace_version"] == 2
    assert result.trace["route"] == "rag"
    assert result.trace["sources"] == ["rag"]


def test_failed_generation_is_traced_with_failed_node(monkeypatch):
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve())

    def boom(question, context):
        raise RuntimeError("model down")

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", boom)

    result = run_graph(_graph(), "How much is the programme?")

    assert result.outcome == OUTCOME_ERROR
    assert result.trace["failed_node"] == "generate_answer"
    nodes_run = [event["node"] for event in result.trace["events"]]
    assert nodes_run[-2:] == ["generate_answer", "safe_error"]
    failure_event = result.trace["events"][-2]
    assert "model down" in failure_event["error"]


def test_trace_can_be_exported_and_read_back(tmp_path, monkeypatch):
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve())
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", make_generate())

    result = run_graph(_graph(), "How much is the programme?")
    path = result.save(tmp_path / "trace.json")

    loaded = read_trace_json(path)

    assert loaded == result.trace
    assert set(loaded) >= {
        "run_id",
        "thread_id",
        "outcome",
        "answer",
        "events",
    }


def test_run_config_keeps_metadata_out_of_state():
    config = build_run_config(run_id="run-1", thread_id="thread-1")

    assert config["configurable"] == {"thread_id": "thread-1"}
    assert config["metadata"]["agent_run_id"] == "run-1"
    assert "support-agent" in config["tags"]


def test_tracing_is_disabled_in_tests():
    assert tracing_enabled() is False


def test_evidence_dir_resolves_repo_relative(monkeypatch):
    monkeypatch.setenv("AGENT_TRACE_EXPORT_DIR", "docs/langgraph/evidence")

    path = evidence_dir()

    assert path.is_absolute()
    assert path.as_posix().endswith("docs/langgraph/evidence")
