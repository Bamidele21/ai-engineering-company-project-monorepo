"""Single-responsibility nodes for the Nexova support-agent graph.

Part 1 nodes reuse the existing RAG pipeline directly:

* :func:`retrieve_context` calls ``data.pipelines.rag.retrieve`` exactly once.
* :func:`generate_answer` calls ``data.pipelines.rag.generate_answer`` with the
  exact context the retrieval node produced. The monolithic ``query()`` is
  never used inside a node.

Part 2 adds automatic source selection and a read-only incident tool:

* :func:`classify_request` selects ``rag`` / ``incident`` / ``both`` / ``clarify``.
* :func:`lookup_incident` calls the typed incident tool exactly once.
* :func:`render_incident`, :func:`tool_fallback` and :func:`compose_answer`
  turn typed outcomes into honest answers. A failed lookup never fabricates a
  ticket status.
"""

from __future__ import annotations

import logging
from typing import Any

from data.pipelines import rag as rag_pipeline

from . import routing
from .routing import (
    ROUTE_BOTH,
    ROUTE_CLARIFY,
    ROUTE_INCIDENT,
    ROUTE_RAG,
)
from .state import (
    OUTCOME_ANSWERED,
    OUTCOME_CLARIFICATION,
    OUTCOME_CLASSIFIED,
    OUTCOME_COMPOSED,
    OUTCOME_ERROR,
    OUTCOME_GENERATION_ERROR,
    OUTCOME_INCIDENT_EMPTY,
    OUTCOME_INCIDENT_FOUND,
    OUTCOME_INCIDENT_NOT_FOUND,
    OUTCOME_INVALID_INPUT,
    OUTCOME_NO_INFORMATION,
    OUTCOME_RECEIVED,
    OUTCOME_RETRIEVAL_ERROR,
    OUTCOME_RETRIEVED,
    OUTCOME_TOOL_FALLBACK,
)
from .tools import incidents as incident_tool
from .tools.incidents import (
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_NOT_FOUND,
    TOOL_UNAUTHORIZED,
    TOOL_TIMEOUT,
    TOOL_UNAVAILABLE,
    IncidentLookupResult,
    IncidentQuery,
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
CLARIFICATION_ANSWER = (
    "To look up an incident I need its UUID (a 36-character identifier), or "
    "supported filters such as status, origin, branch, or category. A legacy "
    "ticket number like '482' can't be looked up directly, and I won't guess an "
    "identifier."
)
TOOL_FALLBACK_ANSWER = (
    "I couldn't confirm that ticket's status right now. The incident service did "
    "not return a usable result, so I won't guess. Please try again in a moment "
    "or check the incident manager directly."
)
TOOL_EMPTY_ANSWER = (
    "No incidents match that request, so I can't confirm a ticket status from an "
    "empty result. Try a specific incident UUID or different filters."
)
TOOL_NOT_FOUND_ANSWER = (
    "I couldn't find an incident with that identifier in the incident manager. "
    "Please check the UUID and try again; I won't invent a status."
)
POLICY_UNAVAILABLE_ANSWER = (
    "I couldn't confirm the policy part of that question right now. Please check "
    "the knowledge base answer with a senior account manager."
)
SAFE_ERROR_ANSWER = (
    "I couldn't complete that request right now. Please try again in a moment; "
    "if it keeps happening, confirm the answer with a senior account manager."
)

_INCIDENT_OUTCOME_BY_TOOL = {
    TOOL_FOUND: OUTCOME_INCIDENT_FOUND,
    TOOL_EMPTY: OUTCOME_INCIDENT_EMPTY,
    TOOL_NOT_FOUND: OUTCOME_INCIDENT_NOT_FOUND,
    TOOL_TIMEOUT: OUTCOME_TOOL_FALLBACK,
    TOOL_UNAUTHORIZED: OUTCOME_TOOL_FALLBACK,
    TOOL_UNAVAILABLE: OUTCOME_TOOL_FALLBACK,
    "invalid_response": OUTCOME_TOOL_FALLBACK,
}


def _error_text(error: BaseException) -> str:
    """A short, safe error string for the trace (never sent to API clients)."""

    message = str(error).strip().replace("\n", " ")
    return f"{type(error).__name__}: {message[:200]}"


def _append_source(state: dict[str, Any], source: str) -> list[str]:
    """Record a source in the order it was attempted (de-duplicated)."""

    sources = list(state.get("sources") or [])
    if source not in sources:
        sources.append(source)
    return sources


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
    return "classify_request"


def classify_request(state: dict[str, Any]) -> dict[str, Any]:
    """Select the source plan and the validated incident tool arguments."""

    try:
        decision = routing.classify_request(state["question"])
    except Exception as error:  # noqa: BLE001 - mapped to safe_error by routing
        logger.warning("agent routing failed: %s", error)
        return {
            "outcome": OUTCOME_ERROR,
            "error": _error_text(error),
            "failed_node": "classify_request",
        }

    query = decision.incident_query
    return {
        "route": decision.route,
        "incident_query": {
            "incident_id": query.incident_id,
            **query.filters,
        },
        "policy_question": decision.policy_question,
        "incident_question": decision.incident_question,
        "outcome": OUTCOME_CLASSIFIED,
    }


def route_after_classify(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_ERROR:
        return "safe_error"
    route = state.get("route")
    if route == ROUTE_RAG:
        return "retrieve_context"
    if route == ROUTE_INCIDENT:
        return "lookup_incident"
    if route == ROUTE_BOTH:
        return "retrieve_context"
    if route == ROUTE_CLARIFY:
        return "request_clarification"
    return "safe_error"


def retrieve_context(state: dict[str, Any]) -> dict[str, Any]:
    """Embed the policy question and retrieve above-threshold context once."""

    question = state.get("policy_question") or state["question"]
    sources = _append_source(state, "rag")
    try:
        context = rag_pipeline.retrieve(question)
    except Exception as error:  # noqa: BLE001 - mapped to safe_error by routing
        logger.warning("agent retrieval failed: %s", error)
        return {
            "context": [],
            "sources": sources,
            "outcome": OUTCOME_RETRIEVAL_ERROR,
            "error": _error_text(error),
            "failed_node": "retrieve_context",
        }
    return {
        "context": list(context or []),
        "sources": sources,
        "outcome": OUTCOME_RETRIEVED,
    }


def route_after_retrieve(state: dict[str, Any]) -> str:
    # A mixed request must still run the incident lookup even when retrieval
    # fails or is empty: empty retrieval must not block the requested lookup.
    if state.get("route") == ROUTE_BOTH:
        if state.get("outcome") == OUTCOME_RETRIEVAL_ERROR:
            return "lookup_incident"
        if state.get("context"):
            return "generate_answer"
        return "lookup_incident"

    if state.get("outcome") == OUTCOME_RETRIEVAL_ERROR:
        return "safe_error"
    if state.get("context"):
        return "generate_answer"
    return "no_information"


def generate_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Generate the policy answer from the already-retrieved context."""

    question = state.get("policy_question") or state["question"]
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
    # For a mixed request, the incident lookup still runs; composition reports
    # whichever policy portion succeeded (or could not be confirmed).
    if state.get("route") == ROUTE_BOTH:
        return "lookup_incident"
    if state.get("outcome") == OUTCOME_GENERATION_ERROR:
        return "safe_error"
    return "end"


def lookup_incident(state: dict[str, Any]) -> dict[str, Any]:
    """Call the read-only incident tool exactly once and record its result."""

    query = IncidentQuery.from_mapping(state.get("incident_query"))
    sources = _append_source(state, "incident")

    try:
        result = incident_tool.lookup_incident(query)
    except Exception as error:  # noqa: BLE001 - the tool should never raise
        logger.warning("incident tool raised unexpectedly: %s", error)
        result = IncidentLookupResult(
            incident_tool.TOOL_UNAVAILABLE, error=_error_text(error)
        )

    update: dict[str, Any] = {
        "sources": sources,
        "tool_result": result.to_trace(),
    }

    # For a mixed request, keep the policy outcome for composition; the tool
    # outcome lives explicitly in ``tool_result``.
    if state.get("route") == ROUTE_BOTH:
        return update

    update["outcome"] = _INCIDENT_OUTCOME_BY_TOOL.get(
        result.outcome, OUTCOME_TOOL_FALLBACK
    )
    if result.outcome in (TOOL_TIMEOUT, TOOL_UNAUTHORIZED, TOOL_UNAVAILABLE) or (
        result.outcome not in (TOOL_FOUND, TOOL_EMPTY, TOOL_NOT_FOUND)
    ):
        update["failed_node"] = "lookup_incident"
        update["error"] = result.error or result.outcome
    return update


def route_after_lookup(state: dict[str, Any]) -> str:
    if state.get("route") == ROUTE_BOTH:
        return "compose_answer"
    if state.get("outcome") == OUTCOME_INCIDENT_FOUND:
        return "render_incident"
    return "tool_fallback"


def _render_records(records: list[dict[str, Any]]) -> str:
    if not records:
        return TOOL_NOT_FOUND_ANSWER
    if len(records) == 1:
        record = records[0]
        return (
            f"Incident {record.get('id')} is currently "
            f"**{record.get('status')}** (category: {record.get('category')}; "
            f"origin: {record.get('origin')}; branch: {record.get('branch')})."
        )

    lines = [f"I found {len(records)} matching incidents:"]
    for record in records:
        lines.append(
            f"- {record.get('id')}: {record.get('status')} "
            f"({record.get('category')})"
        )
    return "\n".join(lines)


def render_incident(state: dict[str, Any]) -> dict[str, Any]:
    """Render a successful typed incident result without inventing fields."""

    tool_result = state.get("tool_result") or {}
    records = list(tool_result.get("records") or [])
    return {
        "answer": _render_records(records),
        "outcome": OUTCOME_INCIDENT_FOUND,
    }


def tool_fallback(state: dict[str, Any]) -> dict[str, Any]:
    """Honest recovery for every failed/empty/not-found lookup."""

    tool_result = state.get("tool_result") or {}
    tool_outcome = tool_result.get("outcome")

    if tool_outcome == TOOL_EMPTY:
        return {"answer": TOOL_EMPTY_ANSWER, "outcome": OUTCOME_INCIDENT_EMPTY}
    if tool_outcome == TOOL_NOT_FOUND:
        return {
            "answer": TOOL_NOT_FOUND_ANSWER,
            "outcome": OUTCOME_INCIDENT_NOT_FOUND,
        }
    return {"answer": TOOL_FALLBACK_ANSWER, "outcome": OUTCOME_TOOL_FALLBACK}


def compose_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Compose the grounded policy portion with the typed incident result.

    Both source outcomes stay explicit: if either part failed, the answer says
    what could not be confirmed instead of guessing.
    """

    tool_result = state.get("tool_result") or {}
    tool_outcome = tool_result.get("outcome")
    context = list(state.get("context") or [])
    policy_answer = (state.get("answer") or "").strip()
    policy_outcome = state.get("outcome")
    failed_node = state.get("failed_node")

    if policy_answer:
        policy_text = policy_answer
    elif policy_outcome == OUTCOME_RETRIEVAL_ERROR or failed_node == "retrieve_context":
        policy_text = POLICY_UNAVAILABLE_ANSWER
    elif policy_outcome == OUTCOME_GENERATION_ERROR or failed_node == "generate_answer":
        policy_text = POLICY_UNAVAILABLE_ANSWER
    elif not context:
        policy_text = NO_INFORMATION_ANSWER
    else:
        policy_text = NO_INFORMATION_ANSWER

    if tool_outcome == TOOL_FOUND:
        incident_text = _render_records(list(tool_result.get("records") or []))
    elif tool_outcome == TOOL_EMPTY:
        incident_text = TOOL_EMPTY_ANSWER
    elif tool_outcome == TOOL_NOT_FOUND:
        incident_text = TOOL_NOT_FOUND_ANSWER
    else:
        incident_text = TOOL_FALLBACK_ANSWER

    return {
        "answer": f"{policy_text}\n\n{incident_text}",
        "outcome": OUTCOME_COMPOSED,
    }


def request_clarification(state: dict[str, Any]) -> dict[str, Any]:
    """Ask for a valid identifier/filters instead of guessing one."""

    return {
        "answer": CLARIFICATION_ANSWER,
        "outcome": OUTCOME_CLARIFICATION,
    }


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
