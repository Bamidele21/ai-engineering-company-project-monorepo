"""Graph behaviour and contract tests."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START

from services.support_agent import nodes, routing
from services.support_agent.graph import (
    CONDITIONAL_TARGETS,
    NODE_NAMES,
    STATIC_EDGES,
    GraphContractError,
    build_graph,
    checked_node,
    validate_topology,
)
from services.support_agent.routing import (
    ROUTE_BOTH,
    ROUTE_CLARIFY,
    ROUTE_INCIDENT,
    ROUTE_RAG,
    RouteDecision,
)
from services.support_agent.state import (
    OUTCOME_ANSWERED,
    OUTCOME_CLARIFICATION,
    OUTCOME_COMPOSED,
    OUTCOME_ERROR,
    OUTCOME_INCIDENT_FOUND,
    OUTCOME_INVALID_INPUT,
    OUTCOME_NO_INFORMATION,
    OUTCOME_TOOL_FALLBACK,
    StateContractError,
    validate_state_update,
)
from services.support_agent.tools.incidents import (
    TOOL_FOUND,
    TOOL_TIMEOUT,
    IncidentLookupResult,
    IncidentQuery,
)
from services.support_agent.tracing import run_graph

from .fakes import PRICING_CONTEXT, make_generate, make_retrieve

UUID = "3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b"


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


def _patch_route(
    monkeypatch,
    route,
    *,
    incident_id=None,
    filters=None,
    policy="policy?",
    incident=None,
):
    decision = RouteDecision(
        route=route,
        incident_query=IncidentQuery.from_mapping(
            {"incident_id": incident_id, **(filters or {})}
        ),
        policy_question=policy,
        incident_question=incident or f"status of {incident_id}?",
        reason="test",
    )
    monkeypatch.setattr(routing, "classify_request", lambda question: decision)
    return decision


def _found(*records):
    if not records:
        records = (
            {
                "id": UUID,
                "status": "open",
                "category": "technical_failure",
                "origin": "customer",
                "branch": "central",
                "created_at": "2026-12-01T08:00:00+00:00",
                "updated_at": "2026-12-01T09:00:00+00:00",
            },
        )
    return IncidentLookupResult(TOOL_FOUND, list(records))


def _trace_nodes(result) -> list[str]:
    return [event["node"] for event in result.trace["events"]]


def test_incident_route_skips_rag_and_renders_status(monkeypatch):
    _patch_route(monkeypatch, ROUTE_INCIDENT, incident_id=UUID)
    monkeypatch.setattr(
        nodes.incident_tool, "lookup_incident", lambda query: _found()
    )

    def forbidden(*args, **kwargs):  # pragma: no cover
        raise AssertionError("RAG must not run for an incident question")

    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", forbidden)
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", forbidden)

    result = run_graph(build_graph(checkpointer=MemorySaver()), "status?")

    nodes_run = _trace_nodes(result)
    assert "retrieve_context" not in nodes_run
    assert "generate_answer" not in nodes_run
    assert nodes_run == [
        "receive_question",
        "classify_request",
        "lookup_incident",
        "render_incident",
    ]
    assert result.outcome == OUTCOME_INCIDENT_FOUND
    assert result.trace["sources"] == ["incident"]
    assert "open" in result.answer


def test_rag_route_never_calls_the_tool(monkeypatch):
    _patch_route(monkeypatch, ROUTE_RAG)
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve())
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", make_generate())

    def forbidden(query):  # pragma: no cover
        raise AssertionError("incident tool must not run for a policy question")

    monkeypatch.setattr(nodes.incident_tool, "lookup_incident", forbidden)

    result = run_graph(
        build_graph(checkpointer=MemorySaver()),
        "How much is the 8-week programme?",
    )

    nodes_run = _trace_nodes(result)
    assert "lookup_incident" not in nodes_run
    assert result.outcome == OUTCOME_ANSWERED
    assert result.trace["sources"] == ["rag"]


def test_both_route_runs_rag_before_incident_and_composes(monkeypatch):
    _patch_route(
        monkeypatch,
        ROUTE_BOTH,
        incident_id=UUID,
        policy="minimum outsourcing contract?",
    )
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve())
    monkeypatch.setattr(
        nodes.rag_pipeline,
        "generate_answer",
        make_generate("The minimum support outsourcing contract is 6 months."),
    )
    monkeypatch.setattr(
        nodes.incident_tool, "lookup_incident", lambda query: _found()
    )

    result = run_graph(build_graph(checkpointer=MemorySaver()), "both?")

    nodes_run = _trace_nodes(result)
    assert nodes_run.index("retrieve_context") < nodes_run.index("lookup_incident")
    assert result.trace["sources"] == ["rag", "incident"]
    assert result.outcome == OUTCOME_COMPOSED
    assert "6 months" in result.answer
    assert "open" in result.answer


def test_both_route_empty_retrieval_still_runs_incident(monkeypatch):
    _patch_route(monkeypatch, ROUTE_BOTH, incident_id=UUID)
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", make_retrieve(context=[]))

    def forbidden_generate(*args, **kwargs):  # pragma: no cover
        raise AssertionError("generation must not run on empty policy context")

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", forbidden_generate)
    monkeypatch.setattr(
        nodes.incident_tool, "lookup_incident", lambda query: _found()
    )

    result = run_graph(build_graph(checkpointer=MemorySaver()), "both?")

    nodes_run = _trace_nodes(result)
    assert "lookup_incident" in nodes_run
    assert "generate_answer" not in nodes_run
    assert result.trace["sources"] == ["rag", "incident"]
    assert result.outcome == OUTCOME_COMPOSED
    assert "knowledge base" in result.answer
    assert "open" in result.answer


def test_clarify_route_runs_no_sources(monkeypatch):
    _patch_route(monkeypatch, ROUTE_CLARIFY)

    def forbidden(*args, **kwargs):  # pragma: no cover
        raise AssertionError("clarification must not query any source")

    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", forbidden)
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", forbidden)
    monkeypatch.setattr(nodes.incident_tool, "lookup_incident", forbidden)

    result = run_graph(
        build_graph(checkpointer=MemorySaver()),
        "What is the status of ticket 482?",
    )

    assert _trace_nodes(result) == [
        "receive_question",
        "classify_request",
        "request_clarification",
    ]
    assert result.outcome == OUTCOME_CLARIFICATION
    assert result.trace["sources"] == []
    assert "UUID" in result.answer


def test_incident_timeout_never_fabricates_status(monkeypatch):
    _patch_route(monkeypatch, ROUTE_INCIDENT, incident_id=UUID)
    monkeypatch.setattr(
        nodes.incident_tool,
        "lookup_incident",
        lambda query: IncidentLookupResult(TOOL_TIMEOUT, error="deadline exceeded"),
    )

    result = run_graph(build_graph(checkpointer=MemorySaver()), "status?")

    assert result.outcome == OUTCOME_TOOL_FALLBACK
    assert result.trace["sources"] == ["incident"]
    assert "couldn't confirm" in result.answer
    assert "open" not in result.answer.lower()
