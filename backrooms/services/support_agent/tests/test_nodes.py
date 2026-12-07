"""Unit tests for the single-responsibility agent nodes."""

from __future__ import annotations

import pytest

from services.support_agent import nodes
from services.support_agent.state import (
    OUTCOME_ANSWERED,
    OUTCOME_ERROR,
    OUTCOME_INVALID_INPUT,
    OUTCOME_NO_INFORMATION,
    OUTCOME_RECEIVED,
    OUTCOME_RETRIEVAL_ERROR,
)

from .fakes import PRICING_CONTEXT, make_generate, make_retrieve


def test_receive_question_trims_valid_input():
    update = nodes.receive_question({"question": "  How much is training?  "})

    assert update == {
        "question": "How much is training?",
        "outcome": OUTCOME_RECEIVED,
    }
    assert nodes.route_after_receive(update) == "resolve_pending"


@pytest.mark.parametrize("blank", ["", "   ", None])
def test_receive_question_rejects_blank_input(blank):
    update = nodes.receive_question({"question": blank})

    assert update["outcome"] == OUTCOME_INVALID_INPUT
    assert update["failed_node"] == "receive_question"
    assert nodes.route_after_receive(update) == "invalid_input"


def test_retrieve_context_calls_retrieve_once_and_stores_context(monkeypatch):
    retrieve = make_retrieve()
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", retrieve)

    update = nodes.retrieve_context({"question": "training price?"})

    assert retrieve.calls == ["training price?"]
    assert update["context"] == PRICING_CONTEXT
    assert nodes.route_after_retrieve(update) == "generate_answer"


def test_retrieve_context_empty_result_routes_to_no_information(monkeypatch):
    retrieve = make_retrieve(context=[])
    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", retrieve)

    update = nodes.retrieve_context({"question": "unrelated?"})

    assert update["context"] == []
    assert nodes.route_after_retrieve(update) == "no_information"


def test_retrieve_context_maps_failure_to_safe_error_fields(monkeypatch):
    def boom(question, **kwargs):
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(nodes.rag_pipeline, "retrieve", boom)

    update = nodes.retrieve_context({"question": "q"})

    assert update["outcome"] == OUTCOME_RETRIEVAL_ERROR
    assert update["failed_node"] == "retrieve_context"
    assert "qdrant down" in update["error"]
    assert nodes.route_after_retrieve(update) == "safe_error"


def test_generate_answer_receives_exact_retrieved_context(monkeypatch):
    generate = make_generate("grounded answer")
    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", generate)

    state = {"question": "training price?", "context": PRICING_CONTEXT}
    update = nodes.generate_answer(state)

    assert update == {"answer": "grounded answer", "outcome": OUTCOME_ANSWERED}
    question, received = generate.calls[0]
    assert question == "training price?"
    assert received is not state["context"]
    assert received == PRICING_CONTEXT
    assert nodes.route_after_generate(update) == "self_evaluate"


def test_generate_answer_maps_failure(monkeypatch):
    def boom(question, context, **kwargs):
        raise RuntimeError("model down")

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", boom)

    update = nodes.generate_answer({"question": "q", "context": PRICING_CONTEXT})

    assert update["outcome"] == "generation_error"
    assert update["failed_node"] == "generate_answer"
    assert "model down" in update["error"]
    assert nodes.route_after_generate(update) == "safe_error"


def test_no_information_never_calls_generation(monkeypatch):
    called = {"value": False}

    def generate(question, context):
        called["value"] = True
        return "should not run"

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", generate)

    update = nodes.no_information({"question": "unrelated"})

    assert update["outcome"] == OUTCOME_NO_INFORMATION
    assert "knowledge base" in update["answer"]
    assert called["value"] is False


def test_safe_error_preserves_failed_node_and_error():
    update = nodes.safe_error(
        {"failed_node": "retrieve_context", "error": "RuntimeError: boom"}
    )

    assert update["outcome"] == OUTCOME_ERROR
    assert update["failed_node"] == "retrieve_context"
    assert update["error"] == "RuntimeError: boom"
    assert "couldn't complete" in update["answer"]
