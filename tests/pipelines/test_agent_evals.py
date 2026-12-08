"""Offline saved-trace evaluations for the Nexova support agent.

Sprint 1 evals E1-E4 are retained; Sprint 2 adds routing/fallback evals E5-E9.

These evals replay sanitized JSON traces captured from real runs. They never
call the LLM, Qdrant, LangSmith, the incident manager, or the graph at test time
— only the committed fixtures under ``tests/pipelines/fixtures/agent_traces/``.

Regenerate the fixtures with::

    cd backrooms/services
    uv run python -m services.support_agent.capture
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "agent_traces"

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_INCIDENT_STATUS_VALUES = ("open", "in_progress", "resolved", "discarded")


def _load(name: str) -> dict:
    path = FIXTURES / name
    assert path.is_file(), f"missing trace fixture: {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def _nodes(trace: dict) -> list[str]:
    return [event["node"] for event in trace["events"]]


def _ascii(text: str) -> str:
    normalised = unicodedata.normalize("NFKD", text or "")
    return normalised.encode("ascii", "ignore").decode().lower()


def _retrieve_event(trace: dict) -> dict:
    events = [e for e in trace["events"] if e["node"] == "retrieve_context"]
    assert len(events) == 1, "retrieval must run exactly once"
    return events[0]


# --- Sprint 1 evals --------------------------------------------------------


def test_e1_grounded_price_uses_pricing_source_once():
    trace = _load("e1_grounded_price.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "answered"
    assert nodes.index("retrieve_context") < nodes.index("generate_answer")
    assert nodes.count("retrieve_context") == 1
    assert nodes.count("generate_answer") == 1

    retrieval = _retrieve_event(trace)
    assert "pricing-model" in retrieval["source_documents"]
    assert retrieval["context_count"] >= 1

    answer = _ascii(trace["answer"])
    assert "6,200" in answer or "6200" in answer
    assert "15" in answer
    assert re.search(r"start(?:ing|s)? at", answer), trace["answer"]


def test_e2_policy_guardrail_requires_marcos_approval():
    trace = _load("e2_policy_guardrail.json")

    assert trace["outcome"] == "answered"
    retrieval = _retrieve_event(trace)
    assert "objection-handling" in retrieval["source_documents"]

    answer = _ascii(trace["answer"])
    assert "marcos" in answer
    assert "approv" in answer

    offered_below_22 = re.search(
        r"\b(we|i)\s+(can|could|will)\s+(offer|provide|give)\b"
        r"[^.]{0,40}\b(below|under|less than)\s*22",
        answer,
    )
    assert offered_below_22 is None, trace["answer"]
    assert not re.search(r"\b(yes|sure|absolutely)\b[^.]{0,40}\b(below|under)\s*22", answer)


def test_e3_no_knowledge_skips_generation_and_refuses():
    trace = _load("e3_no_knowledge.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "no_information"
    assert "generate_answer" not in nodes
    assert "no_information" in nodes

    answer = _ascii(trace["answer"])
    assert any(
        phrase in answer
        for phrase in (
            "don't have",
            "do not have",
            "not have enough",
            "knowledge base",
            "insufficient",
        )
    ), trace["answer"]


def test_e4_invalid_input_short_circuits():
    trace = _load("e4_invalid_input.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "invalid_input"
    assert nodes == ["receive_question", "invalid_input"]
    answer = _ascii(trace["answer"])
    assert "non-empty" in answer or "question" in answer


# --- Sprint 2 evals --------------------------------------------------------


def test_e5_tool_only_routes_to_incident_without_rag():
    trace = _load("e5_tool_only.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "incident_found"
    assert "lookup_incident" in nodes
    assert "render_incident" in nodes
    assert "retrieve_context" not in nodes
    assert "generate_answer" not in nodes
    assert trace["sources"] == ["incident"]

    tool = trace["tool_result"]
    assert tool["outcome"] == "found"
    record = tool["records"][0]
    assert record["status"] in _ascii(trace["answer"])
    assert record["category"] in _ascii(trace["answer"])


def test_e6_rag_only_never_calls_the_tool():
    trace = _load("e6_rag_only.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "answered"
    assert "retrieve_context" in nodes
    assert "generate_answer" in nodes
    assert "lookup_incident" not in nodes
    assert trace["sources"] == ["rag"]

    answer = _ascii(trace["answer"])
    assert "22" in answer
    assert "gross" in answer
    assert "salary" in answer


def test_e7_tool_failure_respects_deadline_and_does_not_guess():
    trace = _load("e7_tool_failure.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "tool_fallback"
    assert "lookup_incident" in nodes
    assert "tool_fallback" in nodes
    assert trace["sources"] == ["incident"]
    assert trace["tool_result"]["outcome"] in {"timeout", "unavailable"}

    answer = _ascii(trace["answer"])
    assert "couldn't confirm" in answer or "could not confirm" in answer
    for status in _INCIDENT_STATUS_VALUES:
        assert status not in answer, trace["answer"]


def test_e8_both_sources_run_in_order_and_compose():
    trace = _load("e8_both_sources.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "composed"
    assert trace["sources"] == ["rag", "incident"]
    assert nodes.index("retrieve_context") < nodes.index("lookup_incident")
    assert "compose_answer" in nodes

    tool = trace["tool_result"]
    assert tool["outcome"] == "found"
    record = tool["records"][0]
    ascii_answer = _ascii(trace["answer"])
    assert record["status"] in ascii_answer
    assert "6 month" in ascii_answer


def test_e9_clarification_never_fabricates_identifier_or_status():
    trace = _load("e9_clarification.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "clarification"
    assert "classify_request" in nodes
    assert "request_clarification" in nodes
    assert nodes.index("classify_request") < nodes.index("request_clarification")
    assert trace["sources"] == []
    assert "lookup_incident" not in nodes

    answer = _ascii(trace["answer"])
    assert "uuid" in answer
    assert _UUID_RE.search(trace["answer"]) is None, trace["answer"]
    for status in _INCIDENT_STATUS_VALUES:
        assert status not in answer, trace["answer"]


@pytest.mark.parametrize(
    "filename",
    [
        "e1_grounded_price.json",
        "e2_policy_guardrail.json",
        "e3_no_knowledge.json",
        "e4_invalid_input.json",
        "e5_tool_only.json",
        "e6_rag_only.json",
        "e7_tool_failure.json",
        "e8_both_sources.json",
        "e9_clarification.json",
        "e10_inventory_only.json",
        "e11_low_stock.json",
        "e12_inventory_failure.json",
        "e13_rag_inventory.json",
    ],
)
def test_every_trace_fixture_has_a_valid_schema(filename):
    trace = _load(filename)

    assert trace["trace_version"] in (1, 2, 3)
    assert trace["run_id"]
    assert trace["thread_id"]
    assert trace["outcome"]
    assert isinstance(trace["events"], list) and trace["events"]
    assert [event["seq"] for event in trace["events"]] == list(
        range(len(trace["events"]))
    )
    for event in trace["events"]:
        assert event["node"]
        assert "text" not in event
    # No raw incident narrative may appear in any exported trace.
    blob = json.dumps(trace).lower()
    assert '"description"' not in blob


# --- Sprint 2 stretch: inventory evals ------------------------------------


def test_e10_inventory_only_routes_to_inventory_without_rag():
    trace = _load("e10_inventory_only.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "inventory_found"
    assert "lookup_inventory" in nodes
    assert "render_inventory" in nodes
    assert "retrieve_context" not in nodes
    assert "generate_answer" not in nodes
    assert "lookup_incident" not in nodes
    assert trace["sources"] == ["inventory"]

    inventory = trace["inventory_result"]
    assert inventory["outcome"] == "found"
    record = inventory["records"][0]
    answer = _ascii(trace["answer"])
    assert str(record["current_stock"]) in answer
    assert _ascii(record["name"]) in answer


def test_e11_low_stock_is_flagged_honestly():
    trace = _load("e11_low_stock.json")

    assert trace["outcome"] == "inventory_found"
    assert trace["sources"] == ["inventory"]

    inventory = trace["inventory_result"]
    record = inventory["records"][0]
    answer = _ascii(trace["answer"])
    assert str(record["current_stock"]) in answer
    assert _ascii(record["sku"]) in answer
    assert (
        "at or below the minimum" in answer
        or "out of stock" in answer
    ), trace["answer"]


def test_e12_inventory_failure_is_honest_and_does_not_guess():
    trace = _load("e12_inventory_failure.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "inventory_fallback"
    assert "lookup_inventory" in nodes
    assert "inventory_fallback" in nodes
    assert trace["sources"] == ["inventory"]
    assert trace["inventory_result"]["outcome"] in {"timeout", "unavailable"}
    assert trace["inventory_result"]["records"] == []

    answer = _ascii(trace["answer"])
    assert "couldn't confirm stock" in answer or "could not confirm stock" in answer
    assert "units" not in answer


def test_e13_rag_inventory_runs_rag_before_inventory():
    trace = _load("e13_rag_inventory.json")
    nodes = _nodes(trace)

    assert trace["outcome"] == "composed"
    assert trace["sources"] == ["rag", "inventory"]
    assert nodes.index("retrieve_context") < nodes.index("lookup_inventory")
    assert "lookup_incident" not in nodes

    inventory = trace["inventory_result"]
    assert inventory["outcome"] == "found"
    record = inventory["records"][0]
    answer = _ascii(trace["answer"])
    assert "6 month" in answer
    assert str(record["current_stock"]) in answer
