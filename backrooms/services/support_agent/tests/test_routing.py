"""Routing classifier tests (Sprint 2).

Verifies the LLM structured path, its validation, and the deterministic
fallback that guarantees a route even when the model is unavailable or returns
malformed output.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.support_agent import routing
from services.support_agent.routing import (
    ROUTE_ALL,
    ROUTE_BOTH,
    ROUTE_CLARIFY,
    ROUTE_INCIDENT,
    ROUTE_INCIDENT_INVENTORY,
    ROUTE_INVENTORY,
    ROUTE_RAG,
    ROUTE_RAG_INVENTORY,
    SOURCE_INCIDENT,
    SOURCE_INVENTORY,
    SOURCE_RAG,
    classify_request,
    sources_for_route,
)

UUID = "3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b"


def _payload(**overrides):
    values = {
        "route": ROUTE_RAG,
        "incident_id": None,
        "filters": {
            "status": None,
            "origin": None,
            "branch": None,
            "category": None,
        },
        "policy_question": "the original question",
        "incident_question": "the original question",
    }
    values.update(overrides)
    return values


def _client(content: str | None = None, *, raises: Exception | None = None):
    class _Completions:
        def create(self, **kwargs):
            if raises is not None:
                raise raises
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=content)
                    )
                ]
            )

    return SimpleNamespace(
        model_name="test-model",
        chat=SimpleNamespace(completions=_Completions()),
    )


@pytest.fixture(autouse=True)
def _enable_llm_path(monkeypatch):
    monkeypatch.delenv(routing.ROUTING_LLM_DISABLED_ENV, raising=False)


def _classify(question: str, payload: dict | None = None, *, raises=None):
    content = None if payload is None else json.dumps(payload)
    return classify_request(question, client=_client(content, raises=raises))


def test_llm_rag_decision_is_validated():
    decision = _classify(
        "What is Nexova's standard headhunting fee?",
        _payload(
            route=ROUTE_RAG,
            policy_question="What is the standard headhunting fee?",
            incident_question="unused",
        ),
    )

    assert decision.route == ROUTE_RAG
    assert decision.reason == "llm"
    assert decision.policy_question == "What is the standard headhunting fee?"
    assert decision.incident_query.incident_id is None


def test_llm_incident_decision_keeps_uuid():
    decision = _classify(
        f"What is the current status of incident {UUID}?",
        _payload(route=ROUTE_INCIDENT, incident_id=UUID),
    )

    assert decision.route == ROUTE_INCIDENT
    assert decision.incident_query.incident_id == UUID


def test_llm_both_decision_keeps_subquestions():
    decision = _classify(
        f"What is the status of incident {UUID}, and the minimum outsourcing contract?",
        _payload(
            route=ROUTE_BOTH,
            incident_id=UUID,
            policy_question="What is the minimum outsourcing contract?",
            incident_question=f"What is the status of incident {UUID}?",
        ),
    )

    assert decision.route == ROUTE_BOTH
    assert decision.policy_question.startswith("What is the minimum")
    assert decision.incident_question.startswith("What is the status")


def test_llm_clarify_route_is_preserved():
    decision = _classify(
        "What is the status of ticket 482?",
        _payload(route=ROUTE_CLARIFY),
    )

    assert decision.route == ROUTE_CLARIFY


def test_lookup_route_without_identifier_becomes_clarification():
    decision = _classify(
        "What is the status of ticket 482?",
        _payload(route=ROUTE_INCIDENT, incident_id=None),
    )

    assert decision.route == ROUTE_CLARIFY


def test_lookup_route_with_supported_filters_is_allowed():
    decision = _classify(
        "Show me open customer incidents",
        _payload(
            route=ROUTE_INCIDENT,
            filters={
                "status": "open",
                "origin": "customer",
                "branch": None,
                "category": None,
            },
        ),
    )

    assert decision.route == ROUTE_INCIDENT
    assert decision.incident_query.filters == {
        "status": "open",
        "origin": "customer",
    }


def test_invalid_uuid_from_model_falls_back_to_heuristic():
    decision = _classify(
        "What is the status of ticket 482?",
        _payload(route=ROUTE_INCIDENT, incident_id="482"),
    )

    assert decision.reason == "heuristic"
    assert decision.route == ROUTE_CLARIFY
    assert decision.incident_query.incident_id is None


def test_malformed_json_falls_back_to_heuristic():
    decision = classify_request(
        "How much does training cost?", client=_client("not json at all")
    )

    assert decision.reason == "heuristic"
    assert decision.route == ROUTE_RAG


def test_unknown_route_falls_back_to_heuristic():
    decision = _classify(
        "How much does training cost?", _payload(route="telepathy")
    )

    assert decision.reason == "heuristic"
    assert decision.route == ROUTE_RAG


def test_model_failure_falls_back_to_heuristic():
    decision = classify_request(
        "How much does training cost?",
        client=_client(raises=RuntimeError("model down")),
    )

    assert decision.reason == "heuristic"
    assert decision.route == ROUTE_RAG


@pytest.mark.parametrize(
    ("question", "route"),
    [
        (f"What is the status of incident {UUID}?", ROUTE_INCIDENT),
        (
            f"What is the status of incident {UUID} and the minimum contract?",
            ROUTE_BOTH,
        ),
        ("What is Nexova's standard headhunting fee?", ROUTE_RAG),
        ("What is the capital of France?", ROUTE_RAG),
    ],
)
def test_heuristic_routes_common_questions(question, route):
    decision = routing._heuristic_route(question)

    assert decision.route == route


def test_heuristic_never_invents_identifier_for_legacy_ticket():
    decision = routing._heuristic_route("What is the status of ticket 482?")

    assert decision.route == ROUTE_CLARIFY
    assert decision.incident_query.incident_id is None


def test_decision_trace_shape():
    decision = routing._heuristic_route(
        f"What is the status of incident {UUID}?"
    )

    trace = decision.to_trace()

    assert trace["route"] == ROUTE_INCIDENT
    assert trace["incident_query"]["incident_id"] == UUID


def _sources_payload(sources, *, incident_id=None, inventory=None, **overrides):
    payload = {
        "sources": list(sources),
        "incident_id": incident_id,
        "filters": {
            "status": None,
            "origin": None,
            "branch": None,
            "category": None,
        },
        "inventory": {
            "product": None,
            "sku": None,
            "category": None,
            "office": None,
        },
        "policy_question": "the original question",
        "incident_question": "the original question",
        "inventory_question": "the original question",
    }
    if inventory is not None:
        payload["inventory"] = {**payload["inventory"], **inventory}
    payload.update(overrides)
    return payload


def test_llm_inventory_only_keeps_product():
    decision = _classify(
        "Do we have stock of the Ergonomic mouse?",
        _sources_payload(
            [SOURCE_INVENTORY], inventory={"product": "Ergonomic mouse"}
        ),
    )

    assert decision.route == ROUTE_INVENTORY
    assert decision.source_plan == (SOURCE_INVENTORY,)
    assert decision.inventory_query.name == "Ergonomic mouse"


def test_llm_rag_inventory_plan():
    decision = _classify(
        "What is the minimum contract and do we have the mouse in stock?",
        _sources_payload(
            [SOURCE_RAG, SOURCE_INVENTORY],
            inventory={"product": "Ergonomic mouse"},
        ),
    )

    assert decision.route == ROUTE_RAG_INVENTORY
    assert decision.source_plan == (SOURCE_RAG, SOURCE_INVENTORY)


def test_llm_incident_inventory_plan():
    decision = _classify(
        f"Status of incident {UUID}, and do we have the mouse in stock?",
        _sources_payload(
            [SOURCE_INCIDENT, SOURCE_INVENTORY],
            incident_id=UUID,
            inventory={"product": "Ergonomic mouse"},
        ),
    )

    assert decision.route == ROUTE_INCIDENT_INVENTORY
    assert decision.source_plan == (SOURCE_INCIDENT, SOURCE_INVENTORY)


def test_llm_all_sources_plan():
    decision = _classify(
        f"Incident {UUID} status, the minimum contract, and mouse stock?",
        _sources_payload(
            [SOURCE_RAG, SOURCE_INCIDENT, SOURCE_INVENTORY],
            incident_id=UUID,
            inventory={"product": "Ergonomic mouse"},
        ),
    )

    assert decision.route == ROUTE_ALL
    assert decision.source_plan == (
        SOURCE_RAG,
        SOURCE_INCIDENT,
        SOURCE_INVENTORY,
    )


def test_inventory_without_product_becomes_clarification():
    decision = _classify(
        "Do we have it in stock?",
        _sources_payload([SOURCE_INVENTORY]),
    )

    assert decision.route == ROUTE_CLARIFY
    assert decision.source_plan == ()


def test_inventory_without_product_is_dropped_from_mixed_plan():
    decision = _classify(
        "What is the minimum contract and do we have stock?",
        _sources_payload([SOURCE_RAG, SOURCE_INVENTORY]),
    )

    assert decision.route == ROUTE_RAG
    assert decision.source_plan == (SOURCE_RAG,)


@pytest.mark.parametrize(
    ("question", "route", "plan"),
    [
        (
            "Do we have stock of the Ergonomic mouse?",
            ROUTE_INVENTORY,
            (SOURCE_INVENTORY,),
        ),
        (
            "How many A4 paper reams do we have?",
            ROUTE_INVENTORY,
            (SOURCE_INVENTORY,),
        ),
        (
            "What is the minimum contract, and do we have the Leadership "
            "training workbook in stock?",
            ROUTE_RAG_INVENTORY,
            (SOURCE_RAG, SOURCE_INVENTORY),
        ),
        (
            f"What is the status of incident {UUID}, and do we have the "
            "Ergonomic mouse in stock?",
            ROUTE_INCIDENT_INVENTORY,
            (SOURCE_INCIDENT, SOURCE_INVENTORY),
        ),
        (
            f"Incident {UUID} status, the minimum contract, and do we have the "
            "Ergonomic mouse in stock?",
            ROUTE_ALL,
            (SOURCE_RAG, SOURCE_INCIDENT, SOURCE_INVENTORY),
        ),
    ],
)
def test_heuristic_inventory_routing(question, route, plan):
    decision = routing._heuristic_route(question)

    assert decision.route == route
    assert decision.source_plan == plan


def test_heuristic_stock_question_without_product_clarifies():
    decision = routing._heuristic_route("Do we have it in stock?")

    assert decision.route == ROUTE_CLARIFY
    assert decision.source_plan == ()


def test_heuristic_extracts_product_phrase():
    decision = routing._heuristic_route(
        "Do we have stock of the Ergonomic mouse?"
    )

    assert decision.inventory_query.name == "Ergonomic mouse"


@pytest.mark.parametrize(
    ("route", "plan"),
    [
        (ROUTE_RAG, (SOURCE_RAG,)),
        (ROUTE_INCIDENT, (SOURCE_INCIDENT,)),
        (ROUTE_INVENTORY, (SOURCE_INVENTORY,)),
        (ROUTE_BOTH, (SOURCE_RAG, SOURCE_INCIDENT)),
        (ROUTE_RAG_INVENTORY, (SOURCE_RAG, SOURCE_INVENTORY)),
        (ROUTE_INCIDENT_INVENTORY, (SOURCE_INCIDENT, SOURCE_INVENTORY)),
        (
            ROUTE_ALL,
            (SOURCE_RAG, SOURCE_INCIDENT, SOURCE_INVENTORY),
        ),
        (ROUTE_CLARIFY, ()),
    ],
)
def test_sources_for_route_mapping(route, plan):
    assert sources_for_route(route) == plan


def test_general_how_many_question_is_not_inventory():
    decision = routing._heuristic_route("How many employees does Nexova have?")

    assert decision.route == ROUTE_RAG
    assert routing.SOURCE_INVENTORY not in decision.source_plan
