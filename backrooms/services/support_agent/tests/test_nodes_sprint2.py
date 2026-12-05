"""Unit tests for the Sprint 2 routing, tool, and composition nodes."""

from __future__ import annotations

import pytest

from services.support_agent import nodes, routing
from services.support_agent.routing import RouteDecision
from services.support_agent.state import (
    OUTCOME_CLARIFICATION,
    OUTCOME_CLASSIFIED,
    OUTCOME_COMPOSED,
    OUTCOME_ERROR,
    OUTCOME_GENERATION_ERROR,
    OUTCOME_INCIDENT_EMPTY,
    OUTCOME_INCIDENT_FOUND,
    OUTCOME_INCIDENT_NOT_FOUND,
    OUTCOME_RETRIEVAL_ERROR,
    OUTCOME_TOOL_FALLBACK,
)
from services.support_agent.tools.incidents import (
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_NOT_FOUND,
    TOOL_TIMEOUT,
    IncidentLookupResult,
    IncidentQuery,
)

UUID = "3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b"


def _decision(route, *, incident_id=None, filters=None, policy="q", incident="q"):
    return RouteDecision(
        route=route,
        incident_query=IncidentQuery.from_mapping(
            {"incident_id": incident_id, **(filters or {})}
        ),
        policy_question=policy,
        incident_question=incident,
        reason="test",
    )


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


def test_classify_request_node_stores_validated_decision(monkeypatch):
    monkeypatch.setattr(
        nodes.routing,
        "classify_request",
        lambda question: _decision(
            routing.ROUTE_INCIDENT,
            incident_id=UUID,
            policy="policy part",
            incident="incident part",
        ),
    )

    update = nodes.classify_request({"question": "status?"})

    assert update["route"] == routing.ROUTE_INCIDENT
    assert update["incident_query"]["incident_id"] == UUID
    assert update["policy_question"] == "policy part"
    assert update["incident_question"] == "incident part"
    assert update["outcome"] == OUTCOME_CLASSIFIED


def test_classify_request_node_maps_failure(monkeypatch):
    def boom(question):
        raise RuntimeError("router down")

    monkeypatch.setattr(nodes.routing, "classify_request", boom)

    update = nodes.classify_request({"question": "q"})

    assert update["outcome"] == OUTCOME_ERROR
    assert update["failed_node"] == "classify_request"
    assert nodes.route_after_classify(update) == "safe_error"


@pytest.mark.parametrize(
    ("route", "expected"),
    [
        (routing.ROUTE_RAG, "retrieve_context"),
        (routing.ROUTE_INCIDENT, "lookup_incident"),
        (routing.ROUTE_BOTH, "retrieve_context"),
        (routing.ROUTE_CLARIFY, "request_clarification"),
    ],
)
def test_route_after_classify(route, expected):
    assert nodes.route_after_classify({"route": route}) == expected


def test_retrieve_context_uses_policy_subquestion(monkeypatch):
    calls = []
    monkeypatch.setattr(
        nodes.rag_pipeline,
        "retrieve",
        lambda question, **kwargs: calls.append(question) or [{"source_document": "x"}],
    )

    update = nodes.retrieve_context(
        {"question": "original", "policy_question": "policy part"}
    )

    assert calls == ["policy part"]
    assert update["sources"] == ["rag"]


def test_route_after_retrieve_both_always_reaches_lookup():
    assert (
        nodes.route_after_retrieve(
            {
                "route": routing.ROUTE_BOTH,
                "context": [],
                "outcome": OUTCOME_RETRIEVAL_ERROR,
            }
        )
        == "lookup_incident"
    )
    assert (
        nodes.route_after_retrieve(
            {"route": routing.ROUTE_BOTH, "context": [], "outcome": "retrieved"}
        )
        == "lookup_incident"
    )
    assert (
        nodes.route_after_retrieve(
            {"route": routing.ROUTE_BOTH, "context": [{"x": 1}], "outcome": "retrieved"}
        )
        == "generate_answer"
    )


def test_lookup_incident_node_records_found_result(monkeypatch):
    monkeypatch.setattr(
        nodes.incident_tool, "lookup_incident", lambda query: _found()
    )

    update = nodes.lookup_incident(
        {
            "question": f"status of {UUID}?",
            "route": routing.ROUTE_INCIDENT,
            "incident_query": {"incident_id": UUID},
        }
    )

    assert update["outcome"] == OUTCOME_INCIDENT_FOUND
    assert update["sources"] == ["incident"]
    assert update["tool_result"]["outcome"] == TOOL_FOUND
    assert update["tool_result"]["count"] == 1


def test_lookup_incident_node_maps_timeout_to_fallback(monkeypatch):
    monkeypatch.setattr(
        nodes.incident_tool,
        "lookup_incident",
        lambda query: IncidentLookupResult(TOOL_TIMEOUT, error="deadline exceeded"),
    )

    update = nodes.lookup_incident(
        {
            "question": "q",
            "route": routing.ROUTE_INCIDENT,
            "incident_query": {"incident_id": UUID},
        }
    )

    assert update["outcome"] == OUTCOME_TOOL_FALLBACK
    assert update["failed_node"] == "lookup_incident"
    assert nodes.route_after_lookup(update) == "tool_fallback"


def test_lookup_incident_for_both_preserves_policy_outcome(monkeypatch):
    monkeypatch.setattr(
        nodes.incident_tool, "lookup_incident", lambda query: _found()
    )

    update = nodes.lookup_incident(
        {
            "question": "q",
            "route": routing.ROUTE_BOTH,
            "incident_query": {"incident_id": UUID},
        }
    )

    assert "outcome" not in update
    assert update["sources"] == ["incident"]
    assert update["tool_result"]["outcome"] == TOOL_FOUND


def test_route_after_lookup():
    assert (
        nodes.route_after_lookup(
            {
                "route": routing.ROUTE_BOTH,
                "outcome": "answered",
                "context": [{"source_document": "pricing-model"}],
                "tool_result": {"outcome": TOOL_FOUND, "records": []},
            }
        )
        == "compose_answer"
    )
    assert (
        nodes.route_after_lookup(
            {"route": routing.ROUTE_INCIDENT, "outcome": OUTCOME_INCIDENT_FOUND}
        )
        == "render_incident"
    )
    assert (
        nodes.route_after_lookup(
            {"route": routing.ROUTE_INCIDENT, "outcome": OUTCOME_TOOL_FALLBACK}
        )
        == "tool_fallback"
    )


def test_render_incident_uses_only_typed_fields():
    update = nodes.render_incident({"tool_result": _found().to_trace()})

    assert "open" in update["answer"]
    assert "technical_failure" in update["answer"]
    assert UUID in update["answer"]
    assert update["outcome"] == OUTCOME_INCIDENT_FOUND


def test_render_multiple_incidents_lists_each():
    records = [
        {"id": "a", "status": "open", "category": "process_error"},
        {"id": "b", "status": "resolved", "category": "sla_breach"},
    ]
    update = nodes.render_incident(
        {"tool_result": IncidentLookupResult(TOOL_FOUND, records).to_trace()}
    )

    assert "2 matching incidents" in update["answer"]
    assert "a: open" in update["answer"]
    assert "b: resolved" in update["answer"]


@pytest.mark.parametrize(
    ("tool_outcome", "expected_outcome", "phrase"),
    [
        (TOOL_EMPTY, OUTCOME_INCIDENT_EMPTY, "No incidents match"),
        (TOOL_NOT_FOUND, OUTCOME_INCIDENT_NOT_FOUND, "couldn't find"),
        (TOOL_TIMEOUT, OUTCOME_TOOL_FALLBACK, "couldn't confirm"),
    ],
)
def test_tool_fallback_is_honest(tool_outcome, expected_outcome, phrase):
    update = nodes.tool_fallback(
        {"tool_result": {"outcome": tool_outcome}}
    )

    assert update["outcome"] == expected_outcome
    assert phrase in update["answer"]
    assert "open" not in update["answer"].lower()


def test_compose_answer_combines_policy_and_incident():
    update = nodes.compose_answer(
        {
            "route": routing.ROUTE_BOTH,
            "answer": "The minimum contract is 6 months.",
            "outcome": "answered",
            "context": [{"source_document": "pricing-model"}],
            "tool_result": _found().to_trace(),
        }
    )

    assert update["outcome"] == OUTCOME_COMPOSED
    assert "6 months" in update["answer"]
    assert "open" in update["answer"]


def test_compose_answer_reports_policy_unavailable_but_keeps_incident():
    update = nodes.compose_answer(
        {
            "route": routing.ROUTE_BOTH,
            "answer": "",
            "outcome": OUTCOME_RETRIEVAL_ERROR,
            "context": [],
            "tool_result": _found().to_trace(),
        }
    )

    assert "couldn't confirm the policy" in update["answer"]
    assert "open" in update["answer"]


def test_compose_answer_reports_tool_failure_but_keeps_policy():
    update = nodes.compose_answer(
        {
            "route": routing.ROUTE_BOTH,
            "answer": "The minimum contract is 6 months.",
            "outcome": "answered",
            "context": [{"source_document": "pricing-model"}],
            "tool_result": {"outcome": TOOL_TIMEOUT},
        }
    )

    assert "6 months" in update["answer"]
    assert "couldn't confirm that ticket" in update["answer"]


def test_compose_answer_empty_policy_uses_no_information():
    update = nodes.compose_answer(
        {
            "route": routing.ROUTE_BOTH,
            "answer": "",
            "outcome": "retrieved",
            "context": [],
            "tool_result": _found().to_trace(),
        }
    )

    assert "knowledge base" in update["answer"]
    assert "open" in update["answer"]


def test_request_clarification_never_invents_identifier():
    update = nodes.request_clarification({})

    assert update["outcome"] == OUTCOME_CLARIFICATION
    assert "UUID" in update["answer"]
    assert "won't guess" in update["answer"]
