"""Offline saved-trace evaluations for the Nexova support agent (Sprint 1).

These evals replay sanitized JSON traces captured from real runs. They never
call the LLM, Qdrant, LangSmith, or the graph at test time — only the committed
fixtures under ``tests/pipelines/fixtures/agent_traces/``.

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
    assert nodes[-1] == "no_information"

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


@pytest.mark.parametrize(
    "filename",
    [
        "e1_grounded_price.json",
        "e2_policy_guardrail.json",
        "e3_no_knowledge.json",
        "e4_invalid_input.json",
    ],
)
def test_every_trace_fixture_has_a_valid_schema(filename):
    trace = _load(filename)

    assert trace["trace_version"] == 1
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
