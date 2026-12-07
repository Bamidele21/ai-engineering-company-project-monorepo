"""Tests for ``POST /agent/query``.

The router must authenticate the caller, delegate to the compiled graph through
the tracing runner, validate input at the boundary, and map failures to safe
HTTP responses without leaking internals.
"""

from __future__ import annotations

import services.support_agent.router as agent_router
from services.support_agent.state import (
    OUTCOME_ANSWERED,
    OUTCOME_ERROR,
    OUTCOME_NO_INFORMATION,
)
from services.support_agent.tracing import TraceResult


def _result(outcome: str, answer: str, run_id: str = "run-123") -> TraceResult:
    return TraceResult(
        run_id=run_id,
        thread_id=run_id,
        outcome=outcome,
        answer=answer,
        trace={"run_id": run_id},
    )


def test_agent_query_requires_authentication(inventory_client):
    response = inventory_client.post(
        "/agent/query", json={"question": "How much is the 8-week programme?"}
    )

    assert response.status_code == 401


def test_agent_query_delegates_to_compiled_graph(
    inventory_client, auth_headers, monkeypatch
):
    captured: dict = {}
    sentinel = object()
    monkeypatch.setattr(agent_router, "get_compiled_graph", lambda: sentinel)

    def fake_run_graph(graph, question, **kwargs):
        captured["graph"] = graph
        captured["question"] = question
        return _result(OUTCOME_ANSWERED, "The 8-week programme starts at 6,200 USD.")

    monkeypatch.setattr(agent_router, "run_graph", fake_run_graph)

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "  How much is the 8-week programme?  "},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "The 8-week programme starts at 6,200 USD."
    assert body["run_id"] == "run-123"
    assert body["conversation_id"]
    assert "memory_proposal" not in body
    assert captured["graph"] is sentinel
    assert captured["question"] == "How much is the 8-week programme?"


def test_agent_query_rejects_blank_question_without_running_graph(
    inventory_client, auth_headers, monkeypatch
):
    called = {"value": False}

    def fake_run_graph(graph, question, **kwargs):  # pragma: no cover
        called["value"] = True
        return _result(OUTCOME_ANSWERED, "unused")

    monkeypatch.setattr(agent_router, "run_graph", fake_run_graph)

    blank = inventory_client.post(
        "/agent/query", headers=auth_headers, json={"question": "   "}
    )
    missing = inventory_client.post(
        "/agent/query", headers=auth_headers, json={}
    )

    assert blank.status_code == 422
    assert missing.status_code == 422
    assert called["value"] is False


def test_agent_query_returns_honest_no_information_answer(
    inventory_client, auth_headers, monkeypatch
):
    monkeypatch.setattr(agent_router, "get_compiled_graph", lambda: object())
    monkeypatch.setattr(
        agent_router,
        "run_graph",
        lambda graph, question, **kw: _result(
            OUTCOME_NO_INFORMATION,
            "I don't have enough information in the Nexova knowledge base.",
        ),
    )

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "What is the capital of France?"},
    )

    assert response.status_code == 200
    assert "knowledge base" in response.json()["answer"]


def test_agent_query_maps_graph_failure_to_safe_503(
    inventory_client, auth_headers, monkeypatch
):
    monkeypatch.setattr(agent_router, "get_compiled_graph", lambda: object())
    monkeypatch.setattr(
        agent_router,
        "run_graph",
        lambda graph, question, **kw: _result(
            OUTCOME_ERROR, "internal detail that must not leak"
        ),
    )

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "any question"},
    )

    assert response.status_code == 503
    assert "internal detail" not in response.text
    assert "couldn't complete" in response.json()["detail"]


def test_agent_query_end_to_end_with_real_graph_and_fake_rag(
    inventory_client, auth_headers, monkeypatch
):
    from services.support_agent import nodes
    from services.support_agent.graph import reset_compiled_graph

    reset_compiled_graph()
    monkeypatch.setattr(
        nodes.rag_pipeline,
        "retrieve",
        lambda question, **kwargs: [
            {
                "source_document": "pricing-model",
                "section": "Corporate training",
                "text": "8-week program: starting at 6,200 USD for up to 15 people.",
                "score": 0.9,
            }
        ],
    )
    monkeypatch.setattr(
        nodes.rag_pipeline,
        "generate_answer",
        lambda question, context, **kwargs: "An 8-week programme starts at 6,200 USD.",
    )

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "How much is the 8-week programme?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "An 8-week programme starts at 6,200 USD."
    assert body["run_id"]


def test_agent_query_maps_unexpected_exception_to_safe_503(
    inventory_client, auth_headers, monkeypatch
):
    monkeypatch.setattr(agent_router, "get_compiled_graph", lambda: object())

    def boom(graph, question, **kwargs):
        raise RuntimeError("secret stack trace")

    monkeypatch.setattr(agent_router, "run_graph", boom)

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "any question"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Support agent unavailable"}
    assert "secret stack trace" not in response.text


def test_agent_query_routes_to_inventory_and_answers(
    inventory_client, auth_headers, monkeypatch
):
    from services.support_agent import nodes, routing
    from services.support_agent.routing import (
        ROUTE_INVENTORY,
        SOURCE_INVENTORY,
        RouteDecision,
    )
    from services.support_agent.tools.contracts import (
        TOOL_FOUND as INV_FOUND,
        InventoryLookupResult,
        InventoryQuery,
    )

    decision = RouteDecision(
        route=ROUTE_INVENTORY,
        source_plan=(SOURCE_INVENTORY,),
        inventory_query=InventoryQuery(name="Ergonomic mouse"),
        policy_question="",
        incident_question="",
        inventory_question="stock?",
    )
    monkeypatch.setattr(routing, "classify_request", lambda question: decision)

    record = {
        "id": "3",
        "name": "Ergonomic mouse",
        "sku": "NXV-PER-001",
        "category": "onboarding_equipment",
        "office": "Valencia",
        "programme_id": 3,
        "min_stock": 10,
        "current_stock": 30,
    }
    monkeypatch.setattr(
        nodes.mcp_tools,
        "lookup_inventory",
        lambda query: InventoryLookupResult(INV_FOUND, [record]),
    )

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "Do we have stock of the Ergonomic mouse?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert "30 units" in body["answer"]
    assert body["run_id"]


def test_agent_query_accepts_and_echoes_conversation_id(
    inventory_client, auth_headers, monkeypatch
):
    captured: dict = {}
    monkeypatch.setattr(agent_router, "get_compiled_graph", lambda: object())

    def fake_run_graph(graph, question, **kwargs):
        captured.update(kwargs)
        return _result(OUTCOME_ANSWERED, "ok")

    monkeypatch.setattr(agent_router, "run_graph", fake_run_graph)

    response = inventory_client.post(
        "/agent/query",
        headers=auth_headers,
        json={"question": "any question", "conversation_id": "conv-9"},
    )

    assert response.status_code == 200
    assert response.json()["conversation_id"] == "conv-9"
    assert captured["conversation_id"] == "conv-9"
    assert captured["user_id"]


def test_agent_query_returns_memory_proposal_and_decision(
    inventory_client, auth_headers, monkeypatch
):
    monkeypatch.setattr(agent_router, "get_compiled_graph", lambda: object())
    result = TraceResult(
        run_id="run-1",
        thread_id="run-1",
        outcome=OUTCOME_ANSWERED,
        answer="ok",
        trace={},
        memory_proposal={
            "proposal_id": "prop-1",
            "kind": "client_preference",
            "business_line": "support_outsourcing",
            "text": "Finance clients want email confirmation.",
        },
        memory_decision={
            "proposal_id": "prop-0",
            "decision": "approved",
            "applied": True,
        },
    )
    monkeypatch.setattr(agent_router, "run_graph", lambda *a, **k: result)

    response = inventory_client.post(
        "/agent/query", headers=auth_headers, json={"question": "any question"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["memory_proposal"]["kind"] == "client_preference"
    assert body["memory_decision"]["decision"] == "approved"
