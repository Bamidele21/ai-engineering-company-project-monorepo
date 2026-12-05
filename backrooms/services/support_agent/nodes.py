"""Single-responsibility nodes for the Nexova support-agent graph.

Each node reuses the existing RAG pipeline directly:

* :func:`retrieve_context` calls ``data.pipelines.rag.retrieve`` exactly once.
* :func:`generate_answer` calls ``data.pipelines.rag.generate_answer`` with the
  exact context the retrieval node produced. The monolithic ``query()`` is
  never used inside a node.
"""

from __future__ import annotations

import logging
from typing import Any

from data.pipelines import rag as rag_pipeline

from .state import (
    OUTCOME_ANSWERED,
    OUTCOME_ERROR,
    OUTCOME_GENERATION_ERROR,
    OUTCOME_INVALID_INPUT,
    OUTCOME_NO_INFORMATION,
    OUTCOME_RECEIVED,
    OUTCOME_RETRIEVAL_ERROR,
    OUTCOME_RETRIEVED,
)

logger = logging.getLogger("nexova.agent.nodes")

INVALID_INPUT_ANSWER = (
    "Please ask a non-empty question about Nexova's policies, pricing, or services."
)
NO_INFORMATION_ANSWER = (
    "I don't have enough information in the Nexova knowledge base to answer that. "
    "I can only answer questions covered by our company documentation, so please "
    "confirm the details with a senior account manager."
)
SAFE_ERROR_ANSWER = (
    "I couldn't complete that request right now. Please try again in a moment; "
    "if it keeps happening, confirm the answer with a senior account manager."
)


def _error_text(error: BaseException) -> str:
    """A short, safe error string for the trace (never sent to API clients)."""

    message = str(error).strip().replace("\n", " ")
    return f"{type(error).__name__}: {message[:200]}"


def receive_question(state: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise the incoming question."""

    cleaned = (state.get("question") or "").strip()
    if not cleaned:
        return {
            "question": "",
            "outcome": OUTCOME_INVALID_INPUT,
            "error": "question must not be blank",
            "failed_node": "receive_question",
        }
    return {"question": cleaned, "outcome": OUTCOME_RECEIVED}


def route_after_receive(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_INVALID_INPUT:
        return "invalid_input"
    return "retrieve_context"


def retrieve_context(state: dict[str, Any]) -> dict[str, Any]:
    """Embed the question and retrieve above-threshold context exactly once."""

    question = state["question"]
    try:
        context = rag_pipeline.retrieve(question)
    except Exception as error:  # noqa: BLE001 - mapped to safe_error by routing
        logger.warning("agent retrieval failed: %s", error)
        return {
            "context": [],
            "outcome": OUTCOME_RETRIEVAL_ERROR,
            "error": _error_text(error),
            "failed_node": "retrieve_context",
        }
    return {"context": list(context or []), "outcome": OUTCOME_RETRIEVED}


def route_after_retrieve(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_RETRIEVAL_ERROR:
        return "safe_error"
    if state.get("context"):
        return "generate_answer"
    return "no_information"


def generate_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Generate the final answer from the already-retrieved context."""

    question = state["question"]
    context = list(state.get("context") or [])
    try:
        answer = rag_pipeline.generate_answer(question, context)
    except Exception as error:  # noqa: BLE001 - mapped to safe_error by routing
        logger.warning("agent generation failed: %s", error)
        return {
            "answer": "",
            "outcome": OUTCOME_GENERATION_ERROR,
            "error": _error_text(error),
            "failed_node": "generate_answer",
        }
    return {"answer": (answer or "").strip(), "outcome": OUTCOME_ANSWERED}


def route_after_generate(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_GENERATION_ERROR:
        return "safe_error"
    return "end"


def invalid_input(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "answer": INVALID_INPUT_ANSWER,
        "outcome": OUTCOME_INVALID_INPUT,
        "error": state.get("error") or "question must not be blank",
        "failed_node": state.get("failed_node") or "receive_question",
    }


def no_information(state: dict[str, Any]) -> dict[str, Any]:
    """Honest refusal: never call the generation model on empty context."""

    return {"answer": NO_INFORMATION_ANSWER, "outcome": OUTCOME_NO_INFORMATION}


def safe_error(state: dict[str, Any]) -> dict[str, Any]:
    """Terminal recovery node; preserves the failed node for the trace."""

    update: dict[str, Any] = {
        "answer": SAFE_ERROR_ANSWER,
        "outcome": OUTCOME_ERROR,
    }
    if state.get("error"):
        update["error"] = state["error"]
    if state.get("failed_node"):
        update["failed_node"] = state["failed_node"]
    return update
