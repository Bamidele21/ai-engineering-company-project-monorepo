"""Unit tests for the optional inventory routing, tool, and composition nodes."""

from __future__ import annotations

import pytest

from services.support_agent import nodes, routing
from services.support_agent.routing import RouteDecision
from services.support_agent.state import (
    OUTCOME_CLASSIFIED,
    OUTCOME_COMPOSED,
    OUTCOME_INVENTORY_EMPTY,
    OUTCOME_INVENTORY_FALLBACK,
    OUTCOME_INVENTORY_FOUND,
    OUTCOME_INVENTORY_NOT_FOUND,
)
from services.support_agent.tools.incidents import (
    TOOL_FOUND as INCIDENT_FOUND,
    IncidentLookupResult,
    IncidentQuery,
)
from services.support_agent.tools.inventory import (
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_NOT_FOUND,
    TOOL_TIMEOUT,
    InventoryLookupResult,
    InventoryQuery,
)

UUID = "3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b"


def _decision(*, route, plan, inventory=None, incident_id=None):
    return RouteDecision(
        route=route,
        incident_query=IncidentQuery(
            incident_id=incident_id if routing.SOURCE_INCIDENT in plan else None
        ),
        policy_question="policy part",
        incident_question="incident part",
        inventory_question="inventory part",
        reason="test",
        source_plan=tuple(plan),
        inventory_query=InventoryQuery.from_mapping(inventory or {}),
    )


def _product(**overrides):
    values = {
        "id": "3",
        "name": "Ergonomic mouse",
        "sku": "NXV-PER-001",
        "category": "onboarding_equipment",
        "office": "Valencia",
        "programme_id": 3,
        "min_stock": 10,
        "current_stock": 30,
    }
    values.update(overrides)
    return values


def _found(records=None):
    return InventoryLookupResult(TOOL_FOUND, records or [_product()])


def test_classify_node_stores_inventory_plan(monkeypatch):
    monkeypatch.setattr(
        nodes.routing,
        "classify_request",
        lambda question: _decision(
            route=routing.ROUTE_INVENTORY,
            plan=[routing.SOURCE_INVENTORY],
            inventory={"product": "Ergonomic mouse"},
        ),
    )

    update = nodes.classify_request({"question": "stock?"})

    assert update["route"] == routing.ROUTE_INVENTORY
    assert update["source_plan"] == [routing.SOURCE_INVENTORY]
    assert update["inventory_query"]["name"] == "Ergonomic mouse"
    assert update["inventory_question"] == "inventory part"
    assert update["outcome"] == OUTCOME_CLASSIFIED


def test_route_after_classify_inventory():
    state = {
        "route": routing.ROUTE_INVENTORY,
        "source_plan": [routing.SOURCE_INVENTORY],
        "inventory_query": {"name": "mouse"},
    }

    assert nodes.route_after_classify(state) == "lookup_inventory"


def test_lookup_inventory_node_records_found(monkeypatch):
    monkeypatch.setattr(
        nodes.inventory_tool, "lookup_inventory", lambda query: _found()
    )

    update = nodes.lookup_inventory(
        {
            "question": "stock?",
            "route": routing.ROUTE_INVENTORY,
            "source_plan": [routing.SOURCE_INVENTORY],
            "inventory_query": {"name": "Ergonomic mouse"},
        }
    )

    assert update["outcome"] == OUTCOME_INVENTORY_FOUND
    assert update["sources"] == ["inventory"]
    assert update["inventory_result"]["outcome"] == TOOL_FOUND
    assert update["inventory_result"]["records"][0]["current_stock"] == 30


def test_lookup_inventory_node_maps_timeout(monkeypatch):
    monkeypatch.setattr(
        nodes.inventory_tool,
        "lookup_inventory",
        lambda query: InventoryLookupResult(TOOL_TIMEOUT, error="deadline"),
    )

    update = nodes.lookup_inventory(
        {
            "question": "stock?",
            "route": routing.ROUTE_INVENTORY,
            "source_plan": [routing.SOURCE_INVENTORY],
            "inventory_query": {"name": "mouse"},
        }
    )

    assert update["outcome"] == OUTCOME_INVENTORY_FALLBACK
    assert update["failed_node"] == "lookup_inventory"
    assert nodes.route_after_inventory(update) == "inventory_fallback"


def test_lookup_inventory_in_mixed_plan_preserves_policy_outcome(monkeypatch):
    monkeypatch.setattr(
        nodes.inventory_tool, "lookup_inventory", lambda query: _found()
    )

    update = nodes.lookup_inventory(
        {
            "question": "q",
            "route": routing.ROUTE_RAG_INVENTORY,
            "source_plan": [routing.SOURCE_RAG, routing.SOURCE_INVENTORY],
            "inventory_query": {"name": "mouse"},
        }
    )

    assert "outcome" not in update
    assert update["sources"] == ["inventory"]
    assert update["inventory_result"]["outcome"] == TOOL_FOUND


def test_route_after_inventory():
    assert (
        nodes.route_after_inventory(
            {
                "route": routing.ROUTE_INVENTORY,
                "source_plan": [routing.SOURCE_INVENTORY],
                "outcome": OUTCOME_INVENTORY_FOUND,
            }
        )
        == "render_inventory"
    )
    assert (
        nodes.route_after_inventory(
            {
                "route": routing.ROUTE_INVENTORY,
                "source_plan": [routing.SOURCE_INVENTORY],
                "outcome": OUTCOME_INVENTORY_FALLBACK,
            }
        )
        == "inventory_fallback"
    )
    assert (
        nodes.route_after_inventory(
            {
                "route": routing.ROUTE_RAG_INVENTORY,
                "source_plan": [routing.SOURCE_RAG, routing.SOURCE_INVENTORY],
            }
        )
        == "compose_answer"
    )


def test_render_inventory_reports_stock_and_minimum():
    update = nodes.render_inventory(
        {"inventory_result": _found().to_trace()}
    )

    assert update["outcome"] == OUTCOME_INVENTORY_FOUND
    assert "Ergonomic mouse" in update["answer"]
    assert "30 units" in update["answer"]
    assert "minimum 10" in update["answer"]
    assert "below the minimum" not in update["answer"]


def test_render_inventory_flags_below_minimum():
    update = nodes.render_inventory(
        {
            "inventory_result": _found(
                [_product(name="A4 paper ream", sku="NXV-OFF-001", current_stock=9)]
            ).to_trace()
        }
    )

    assert "9 units" in update["answer"]
    assert "at or below the minimum" in update["answer"]


def test_render_inventory_reports_out_of_stock():
    update = nodes.render_inventory(
        {"inventory_result": _found([_product(current_stock=0)]).to_trace()}
    )

    assert "out of stock" in update["answer"]


def test_render_multiple_products_lists_each():
    records = [
        _product(name="Laptop 14\" Business", sku="NXV-IT-001"),
        _product(name="Laptop 14\" Business", sku="NXV-IT-002", office="Miami"),
    ]
    update = nodes.render_inventory(
        {"inventory_result": InventoryLookupResult(TOOL_FOUND, records).to_trace()}
    )

    assert "2 matching products" in update["answer"]
    assert "NXV-IT-001" in update["answer"]
    assert "NXV-IT-002" in update["answer"]


@pytest.mark.parametrize(
    ("tool_outcome", "expected_outcome", "phrase"),
    [
        (TOOL_EMPTY, OUTCOME_INVENTORY_EMPTY, "No product matches"),
        (TOOL_NOT_FOUND, OUTCOME_INVENTORY_NOT_FOUND, "couldn't find that product"),
        (TOOL_TIMEOUT, OUTCOME_INVENTORY_FALLBACK, "couldn't confirm stock"),
    ],
)
def test_inventory_fallback_is_honest(tool_outcome, expected_outcome, phrase):
    update = nodes.inventory_fallback(
        {"inventory_result": {"outcome": tool_outcome}}
    )

    assert update["outcome"] == expected_outcome
    assert phrase in update["answer"]
    assert "units" not in update["answer"].lower()


def test_compose_rag_and_inventory():
    update = nodes.compose_answer(
        {
            "source_plan": [routing.SOURCE_RAG, routing.SOURCE_INVENTORY],
            "answer": "The minimum contract is 6 months.",
            "outcome": "answered",
            "context": [{"source_document": "pricing-model"}],
            "inventory_result": _found().to_trace(),
        }
    )

    assert update["outcome"] == OUTCOME_COMPOSED
    assert "6 months" in update["answer"]
    assert "30 units" in update["answer"]


def test_compose_incident_and_inventory_has_no_policy_part():
    incident = {
        "outcome": INCIDENT_FOUND,
        "records": [
            {
                "id": UUID,
                "status": "open",
                "category": "process_error",
                "origin": "customer",
                "branch": "central",
                "created_at": None,
                "updated_at": None,
            }
        ],
    }
    update = nodes.compose_answer(
        {
            "source_plan": [routing.SOURCE_INCIDENT, routing.SOURCE_INVENTORY],
            "tool_result": incident,
            "inventory_result": _found().to_trace(),
        }
    )

    assert "knowledge base" not in update["answer"]
    assert "open" in update["answer"]
    assert "30 units" in update["answer"]


def test_compose_reports_inventory_failure_but_keeps_policy():
    update = nodes.compose_answer(
        {
            "source_plan": [routing.SOURCE_RAG, routing.SOURCE_INVENTORY],
            "answer": "The minimum contract is 6 months.",
            "outcome": "answered",
            "context": [{"source_document": "pricing-model"}],
            "inventory_result": {"outcome": TOOL_TIMEOUT},
        }
    )

    assert "6 months" in update["answer"]
    assert "couldn't confirm stock" in update["answer"]


def test_compose_all_three_sources():
    incident = {"outcome": INCIDENT_FOUND, "records": [
        {
            "id": UUID,
            "status": "resolved",
            "category": "process_error",
            "origin": "customer",
            "branch": "central",
            "created_at": None,
            "updated_at": None,
        }
    ]}
    update = nodes.compose_answer(
        {
            "source_plan": [
                routing.SOURCE_RAG,
                routing.SOURCE_INCIDENT,
                routing.SOURCE_INVENTORY,
            ],
            "answer": "The minimum contract is 6 months.",
            "outcome": "answered",
            "context": [{"source_document": "pricing-model"}],
            "tool_result": incident,
            "inventory_result": _found().to_trace(),
        }
    )

    assert "6 months" in update["answer"]
    assert "resolved" in update["answer"]
    assert "30 units" in update["answer"]
