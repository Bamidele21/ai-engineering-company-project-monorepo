"""Graph behaviour and contract tests."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START

from services.support_agent import nodes
from services.support_agent.graph import (
    CONDITIONAL_TARGETS,
    NODE_NAMES,
    STATIC_EDGES,
    GraphContractError,
    build_graph,
    checked_node,
    validate_topology,
)
from services.support_agent.state import (
    OUTCOME_ANSWERED,
    OUTCOME_ERROR,
    OUTCOME_INVALID_INPUT,
    OUTCOME_NO_INFORMATION,
    StateContractError,
    validate_state_update,
)

from .fakes import PRICING_CONTEXT, make_generate, make_retrieve


def _config(thread_id: str = "thread-1") -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _invoke(question: str, thread_id: str = "thread-1") -> dict:
    graph = build_graph(checkpointer=MemorySaver())
    return graph.invoke({"question": question}, _config(thread_id))


def test_happy_path_answers_and_retrieves_once(monkeypatch):
    retrieve = make_retrieve()
    generate = make_generate()
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", retrieve)
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", generate)

    state = _invoke("How much is the 8-week programme?")

    assert state["outcome"] == OUTCOME_ANSWERED
    assert "6,200" in state["answer"]
    assert retrieve.calls == ["How much is the 8-week programme?"]
    assert len(generate.calls) == 1
    assert generate.calls[0][1] == PRICING_CONTEXT


def test_empty_retrieval_takes_no_information_without_generation(monkeypatch):
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve(context=[]))
    generate = make_generate()
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", generate)

    state = _invoke("What is the capital of France?")

    assert state["outcome"] == OUTCOME_NO_INFORMATION
    assert generate.calls == []
    assert "knowledge base" in state["answer"]


def test_retrieval_failure_ends_in_safe_error(monkeypatch):
    def boom(question, **kwargs):
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", boom)

    state = _invoke("any question")

    assert state["outcome"] == OUTCOME_ERROR
    assert state["failed_node"] == "retrieve_context"
    assert "couldn't complete" in state["answer"]


def test_generation_failure_ends_in_safe_error(monkeypatch):
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve())

    def boom(question, context):
        raise RuntimeError("model down")

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", boom)

    state = _invoke("any question")

    assert state["outcome"] == OUTCOME_ERROR
    assert state["failed_node"] == "generate_answer"


def test_blank_question_short_circuits_before_retrieval(monkeypatch):
    retrieve = make_retrieve()
    generate = make_generate()
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", retrieve)
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", generate)

    state = _invoke("   ")

    assert state["outcome"] == OUTCOME_INVALID_INPUT
    assert retrieve.calls == []
    assert generate.calls == []


def test_topology_contract_rejects_unknown_destination():
    with pytest.raises(GraphContractError):
        validate_topology(
            ("receive_question",),
            {"receive_question": {"oops": "missing_node"}},
        )


def test_topology_contract_accepts_declared_graph():
    validate_topology(NODE_NAMES, CONDITIONAL_TARGETS, STATIC_EDGES)


def test_topology_contract_rejects_unreachable_node():
    with pytest.raises(GraphContractError, match="unreachable"):
        validate_topology(
            ("a", "orphan"),
            {"a": {"end": END}},
            {START: ("a",)},
        )


def test_state_contract_rejects_unknown_key():
    with pytest.raises(StateContractError):
        validate_state_update("receive_question", {"question": "q", "bogus": 1})


def test_checked_node_fails_clearly_on_bad_update():
    bad = checked_node("receive_question", lambda state: {"bogus": True})

    with pytest.raises(StateContractError, match="bogus"):
        bad({"question": "q"})
