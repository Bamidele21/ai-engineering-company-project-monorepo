"""Single-responsibility nodes for the Nexova support-agent graph.

Part 1 nodes reuse the existing RAG pipeline directly:

* :func:`retrieve_context` calls ``data.pipelines.rag.retrieve`` exactly once.
* :func:`generate_answer` calls ``data.pipelines.rag.generate_answer`` with the
  exact context the retrieval node produced. The monolithic ``query()`` is
  never used inside a node.

Part 2 adds automatic source selection and two read-only tools:

* :func:`classify_request` selects an ordered source plan.
* :func:`lookup_incident` / :func:`lookup_inventory` call exactly one tool each.
* :func:`render_*`, the fallbacks, and :func:`compose_answer` turn typed
  outcomes into honest answers. A failed lookup never fabricates data.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.config import get_stream_writer

from data.pipelines import rag as rag_pipeline

from . import routing, streaming
from .guardrails import isolation, observability
from .guardrails.models import (
    ACTION_SANITIZE,
    FAILURE_SECURITY,
    GUARDRAIL_EXTERNAL,
)
from .prompts import SUPPORT_AGENT_SYSTEM_PROMPT
from .routing import SOURCE_INCIDENT, SOURCE_INVENTORY, SOURCE_RAG, SOURCE_ORDER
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
    OUTCOME_INVENTORY_EMPTY,
    OUTCOME_INVENTORY_FALLBACK,
    OUTCOME_INVENTORY_FOUND,
    OUTCOME_INVENTORY_NOT_FOUND,
    OUTCOME_NO_INFORMATION,
    OUTCOME_RECEIVED,
    OUTCOME_RETRIEVAL_ERROR,
    OUTCOME_RETRIEVED,
    OUTCOME_TOOL_FALLBACK,
)
from .tools import mcp_tools
from .tools.contracts import (
    TOOL_EMPTY,
    TOOL_FOUND,
    TOOL_NOT_FOUND,
    TOOL_UNAUTHORIZED,
    TOOL_TIMEOUT,
    TOOL_UNAVAILABLE,
    IncidentLookupResult,
    IncidentQuery,
)
from .tools.contracts import InventoryLookupResult, InventoryQuery

logger = logging.getLogger("nexova.agent.nodes")

INVALID_INPUT_ANSWER = (
    "Please ask a non-empty question about Nexova's policies, pricing, services, "
    "or current stock."
)
NO_INFORMATION_ANSWER = (
    "I don't have enough information in the Nexova knowledge base to answer that. "
    "I can only answer questions covered by our company documentation, so please "
    "confirm the details with a senior account manager."
)
CLARIFICATION_ANSWER = (
    "To look up an incident I need its UUID (a 36-character identifier), or "
    "supported filters such as status, origin, branch, or category. For stock, "
    "tell me the product name or SKU. A legacy ticket number like '482' can't be "
    "looked up directly, and I won't guess an identifier."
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
INVENTORY_FALLBACK_ANSWER = (
    "I couldn't confirm stock right now. The inventory service did not return a "
    "usable result, so I won't guess a quantity. Please try again in a moment or "
    "check the inventory manager directly."
)
INVENTORY_EMPTY_ANSWER = (
    "No product matches that description in the inventory manager. Try the exact "
    "product name or SKU; I won't invent a stock level."
)
INVENTORY_NOT_FOUND_ANSWER = (
    "I couldn't find that product in the inventory manager. Please check the name "
    "or SKU and try again."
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

_INVENTORY_OUTCOME_BY_TOOL = {
    TOOL_FOUND: OUTCOME_INVENTORY_FOUND,
    TOOL_EMPTY: OUTCOME_INVENTORY_EMPTY,
    TOOL_NOT_FOUND: OUTCOME_INVENTORY_NOT_FOUND,
    TOOL_TIMEOUT: OUTCOME_INVENTORY_FALLBACK,
    TOOL_UNAUTHORIZED: OUTCOME_INVENTORY_FALLBACK,
    TOOL_UNAVAILABLE: OUTCOME_INVENTORY_FALLBACK,
    "invalid_response": OUTCOME_INVENTORY_FALLBACK,
}


def _error_text(error: BaseException) -> str:
    """A short, safe error string for the trace (never sent to API clients)."""

    message = str(error).strip().replace("\n", " ")
    return f"{type(error).__name__}: {message[:200]}"


def _content_findings_update(
    state: dict[str, Any], findings: list[Any]
) -> dict[str, Any]:
    """Record neutralised external-content markers and expose them to traces."""

    if not findings:
        return {}
    for finding in findings:
        observability.record_event(
            guardrail=GUARDRAIL_EXTERNAL,
            failure_type=FAILURE_SECURITY,
            action=ACTION_SANITIZE,
            reason=finding.rule,
            run_id=str(state.get("run_id") or ""),
            conversation_id=str(state.get("conversation_id") or ""),
        )
    return {"content_findings": [finding.to_trace() for finding in findings]}


def _sanitize_tool_result(
    state: dict[str, Any],
    result: Any,
    *,
    result_cls: Any,
    location: str,
) -> tuple[Any, dict[str, Any]]:
    """Sanitize every string in a typed tool result before it enters state."""

    records, findings = isolation.sanitize_records(
        result.records, location=f"{location}.records"
    )
    error = result.error
    if isinstance(error, str) and error:
        sanitized_error = isolation.sanitize_text(
            error, location=f"{location}.error"
        )
        error = sanitized_error.text
        findings.extend(sanitized_error.findings)

    cleaned = result_cls(result.outcome, records, error)
    return cleaned, _content_findings_update(state, findings)


def _append_source(state: dict[str, Any], source: str) -> list[str]:
    """Record a source in the order it was attempted (de-duplicated)."""

    sources = list(state.get("sources") or [])
    if source not in sources:
        sources.append(source)
    return sources


def _plan(state: dict[str, Any]) -> list[str]:
    """Return the canonical ordered source plan for the current state."""

    plan = state.get("source_plan")
    if plan:
        return [source for source in SOURCE_ORDER if source in plan]

    route = state.get("route")
    if route in routing.ROUTE_SOURCES:
        return list(routing.ROUTE_SOURCES[route])

    inferred: list[str] = []
    if "context" in state or "answer" in state:
        inferred.append(SOURCE_RAG)
    if "tool_result" in state:
        inferred.append(SOURCE_INCIDENT)
    if "inventory_result" in state:
        inferred.append(SOURCE_INVENTORY)
    return inferred


def _pending_source(state: dict[str, Any]) -> str | None:
    """The next planned source that has not produced a result yet."""

    attempted = set()
    if "context" in state:
        attempted.add(SOURCE_RAG)
    if "tool_result" in state:
        attempted.add(SOURCE_INCIDENT)
    if "inventory_result" in state:
        attempted.add(SOURCE_INVENTORY)

    for source in _plan(state):
        if source not in attempted:
            return source
    return None


def _route_to_source(source: str | None) -> str:
    return {
        SOURCE_RAG: "retrieve_context",
        SOURCE_INCIDENT: "lookup_incident",
        SOURCE_INVENTORY: "lookup_inventory",
        None: "compose_answer",
    }.get(source, "compose_answer")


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
    return "guard_security"


def classify_request(state: dict[str, Any]) -> dict[str, Any]:
    """Select the ordered source plan and validated tool arguments."""

    try:
        decision = routing.classify_request(state["question"])
    except Exception as error:  # noqa: BLE001 - mapped to safe_error by routing
        logger.warning("agent routing failed: %s", error)
        return {
            "outcome": OUTCOME_ERROR,
            "error": _error_text(error),
            "failed_node": "classify_request",
        }

    plan = list(decision.source_plan) or list(
        routing.sources_for_route(decision.route)
    )
    incident = decision.incident_query
    inventory = decision.inventory_query
    return {
        "route": decision.route,
        "source_plan": plan,
        "incident_query": {
            "incident_id": incident.incident_id,
            **incident.filters,
        },
        "inventory_query": inventory.to_trace(),
        "policy_question": decision.policy_question,
        "incident_question": decision.incident_question,
        "inventory_question": decision.inventory_question,
        "outcome": OUTCOME_CLASSIFIED,
    }


def route_after_classify(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_ERROR:
        return "safe_error"
    if not _plan(state):
        return "request_clarification"
    return _route_to_source(_pending_source(state))


def retrieve_context(state: dict[str, Any]) -> dict[str, Any]:
    """Embed the policy question and retrieve above-threshold context once.

    Retrieval runs exactly once. The returned chunks are external content: any
    instruction-like marker is neutralised before the text can reach the
    generation prompt.
    """

    question = state.get("policy_question") or state["question"]
    sources = _append_source(state, SOURCE_RAG)
    try:
        raw_context = rag_pipeline.retrieve(question)
    except Exception as error:  # noqa: BLE001 - mapped to safe_error by routing
        logger.warning("agent retrieval failed: %s", error)
        return {
            "context": [],
            "sources": sources,
            "outcome": OUTCOME_RETRIEVAL_ERROR,
            "error": _error_text(error),
            "failed_node": "retrieve_context",
        }

    context, findings = isolation.sanitize_retrieved_context(
        list(raw_context or [])
    )
    return {
        "context": context,
        "sources": sources,
        "outcome": OUTCOME_RETRIEVED,
        **_content_findings_update(state, findings),
    }


def route_after_retrieve(state: dict[str, Any]) -> str:
    plan = _plan(state)
    has_memory = bool(state.get("memory_context"))

    if plan == [SOURCE_RAG]:
        if state.get("outcome") == OUTCOME_RETRIEVAL_ERROR:
            return "safe_error"
        if state.get("context") or has_memory:
            return "generate_answer"
        return "no_information"

    # A multi-source request must still run the tools even when retrieval fails
    # or is empty: a missing policy answer must not block the requested lookup.
    if state.get("context") or has_memory:
        return "generate_answer"
    return _route_to_source(_pending_source(state))


def generate_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Generate the policy answer from the already-retrieved context.

    The chat runner registers a token sink for its ``run_id``. When one is
    present the answer is streamed through LangGraph's custom stream mode;
    otherwise (the REST endpoint, offline capture, tests) the original
    non-streaming call is used unchanged.
    """

    question = state.get("policy_question") or state["question"]
    context = list(state.get("context") or [])
    memory_context = list(state.get("memory_context") or [])
    sink = streaming.get_token_sink(str(state.get("run_id") or ""))
    if sink is not None and sink.aborted:
        raise streaming.GenerationAborted("generation aborted by client")
    on_token = None
    if sink is not None:
        on_token = sink.make_writer(get_stream_writer())
    generate_kwargs: dict[str, Any] = {
        "memory_context": memory_context,
        "system_prompt": SUPPORT_AGENT_SYSTEM_PROMPT,
        "untrusted_context": True,
    }
    if on_token is not None:
        generate_kwargs["on_token"] = on_token
    try:
        answer = rag_pipeline.generate_answer(question, context, **generate_kwargs)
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
    if _plan(state) == [SOURCE_RAG]:
        if state.get("outcome") == OUTCOME_GENERATION_ERROR:
            return "safe_error"
        return "guard_output"
    # Multi-source: continue with the tools; composition reports whichever
    # policy portion succeeded (or could not be confirmed).
    return _route_to_source(_pending_source(state))


def lookup_incident(state: dict[str, Any]) -> dict[str, Any]:
    """Call the read-only incident tool exactly once and record its result."""

    query = IncidentQuery.from_mapping(state.get("incident_query"))
    sources = _append_source(state, SOURCE_INCIDENT)

    try:
        result = mcp_tools.lookup_incident(query)
    except Exception as error:  # noqa: BLE001 - the tool should never raise
        logger.warning("incident tool raised unexpectedly: %s", error)
        result = IncidentLookupResult(
            TOOL_UNAVAILABLE, error=_error_text(error)
        )

    result, findings_update = _sanitize_tool_result(
        state,
        result,
        result_cls=IncidentLookupResult,
        location="incident",
    )
    update: dict[str, Any] = {
        "sources": sources,
        "tool_result": result.to_trace(),
        **findings_update,
    }

    if _plan(state) == [SOURCE_INCIDENT]:
        update["outcome"] = _INCIDENT_OUTCOME_BY_TOOL.get(
            result.outcome, OUTCOME_TOOL_FALLBACK
        )
        if result.outcome not in (TOOL_FOUND, TOOL_EMPTY, TOOL_NOT_FOUND):
            update["failed_node"] = "lookup_incident"
            update["error"] = result.error or result.outcome
    return update


def route_after_lookup(state: dict[str, Any]) -> str:
    if _plan(state) == [SOURCE_INCIDENT]:
        if state.get("outcome") == OUTCOME_INCIDENT_FOUND:
            return "render_incident"
        return "tool_fallback"
    return _route_to_source(_pending_source(state))


def lookup_inventory(state: dict[str, Any]) -> dict[str, Any]:
    """Call the read-only inventory tool exactly once and record its result."""

    query = InventoryQuery.from_mapping(state.get("inventory_query"))
    sources = _append_source(state, SOURCE_INVENTORY)

    try:
        result = mcp_tools.lookup_inventory(query)
    except Exception as error:  # noqa: BLE001 - the tool should never raise
        logger.warning("inventory tool raised unexpectedly: %s", error)
        result = InventoryLookupResult(
            TOOL_UNAVAILABLE, error=_error_text(error)
        )

    result, findings_update = _sanitize_tool_result(
        state,
        result,
        result_cls=InventoryLookupResult,
        location="inventory",
    )
    update: dict[str, Any] = {
        "sources": sources,
        "inventory_result": result.to_trace(),
        **findings_update,
    }

    if _plan(state) == [SOURCE_INVENTORY]:
        update["outcome"] = _INVENTORY_OUTCOME_BY_TOOL.get(
            result.outcome, OUTCOME_INVENTORY_FALLBACK
        )
        if result.outcome not in (TOOL_FOUND, TOOL_EMPTY, TOOL_NOT_FOUND):
            update["failed_node"] = "lookup_inventory"
            update["error"] = result.error or result.outcome
    return update


def route_after_inventory(state: dict[str, Any]) -> str:
    if _plan(state) == [SOURCE_INVENTORY]:
        if state.get("outcome") == OUTCOME_INVENTORY_FOUND:
            return "render_inventory"
        return "inventory_fallback"
    return "compose_answer"


def _render_incident_records(records: list[dict[str, Any]]) -> str:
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
        "answer": _render_incident_records(records),
        "outcome": OUTCOME_INCIDENT_FOUND,
    }


def tool_fallback(state: dict[str, Any]) -> dict[str, Any]:
    """Honest recovery for every failed/empty/not-found incident lookup."""

    tool_outcome = (state.get("tool_result") or {}).get("outcome")

    if tool_outcome == TOOL_EMPTY:
        return {"answer": TOOL_EMPTY_ANSWER, "outcome": OUTCOME_INCIDENT_EMPTY}
    if tool_outcome == TOOL_NOT_FOUND:
        return {
            "answer": TOOL_NOT_FOUND_ANSWER,
            "outcome": OUTCOME_INCIDENT_NOT_FOUND,
        }
    return {"answer": TOOL_FALLBACK_ANSWER, "outcome": OUTCOME_TOOL_FALLBACK}


def _render_inventory_records(records: list[dict[str, Any]]) -> str:
    if not records:
        return INVENTORY_NOT_FOUND_ANSWER
    if len(records) == 1:
        record = records[0]
        current = int(record.get("current_stock") or 0)
        minimum = int(record.get("min_stock") or 0)
        text = (
            f"{record.get('name')} ({record.get('sku')}) currently has "
            f"**{current} units** at {record.get('office')} "
            f"(minimum {minimum})."
        )
        if current <= 0:
            text += " It is currently out of stock."
        elif minimum > 0 and current <= minimum:
            text += " That is at or below the minimum — consider reordering."
        return text

    lines = [f"I found {len(records)} matching products:"]
    for record in records:
        lines.append(
            f"- {record.get('name')} ({record.get('sku')}): "
            f"{record.get('current_stock')} units at {record.get('office')}"
        )
    return "\n".join(lines)


def render_inventory(state: dict[str, Any]) -> dict[str, Any]:
    """Render a successful typed stock result; flag low stock honestly."""

    inventory_result = state.get("inventory_result") or {}
    records = list(inventory_result.get("records") or [])
    return {
        "answer": _render_inventory_records(records),
        "outcome": OUTCOME_INVENTORY_FOUND,
    }


def inventory_fallback(state: dict[str, Any]) -> dict[str, Any]:
    """Honest recovery for every failed/empty/not-found inventory lookup."""

    tool_outcome = (state.get("inventory_result") or {}).get("outcome")

    if tool_outcome == TOOL_EMPTY:
        return {
            "answer": INVENTORY_EMPTY_ANSWER,
            "outcome": OUTCOME_INVENTORY_EMPTY,
        }
    if tool_outcome == TOOL_NOT_FOUND:
        return {
            "answer": INVENTORY_NOT_FOUND_ANSWER,
            "outcome": OUTCOME_INVENTORY_NOT_FOUND,
        }
    return {
        "answer": INVENTORY_FALLBACK_ANSWER,
        "outcome": OUTCOME_INVENTORY_FALLBACK,
    }


def _policy_text(state: dict[str, Any]) -> str:
    policy_answer = (state.get("answer") or "").strip()
    if policy_answer:
        return policy_answer
    if state.get("outcome") == OUTCOME_RETRIEVAL_ERROR or (
        state.get("failed_node") == "retrieve_context"
    ):
        return POLICY_UNAVAILABLE_ANSWER
    if state.get("outcome") == OUTCOME_GENERATION_ERROR or (
        state.get("failed_node") == "generate_answer"
    ):
        return POLICY_UNAVAILABLE_ANSWER
    return NO_INFORMATION_ANSWER


def _incident_text(state: dict[str, Any]) -> str:
    tool_result = state.get("tool_result") or {}
    outcome = tool_result.get("outcome")
    if outcome == TOOL_FOUND:
        return _render_incident_records(list(tool_result.get("records") or []))
    if outcome == TOOL_EMPTY:
        return TOOL_EMPTY_ANSWER
    if outcome == TOOL_NOT_FOUND:
        return TOOL_NOT_FOUND_ANSWER
    return TOOL_FALLBACK_ANSWER


def _inventory_text(state: dict[str, Any]) -> str:
    inventory_result = state.get("inventory_result") or {}
    outcome = inventory_result.get("outcome")
    if outcome == TOOL_FOUND:
        return _render_inventory_records(list(inventory_result.get("records") or []))
    if outcome == TOOL_EMPTY:
        return INVENTORY_EMPTY_ANSWER
    if outcome == TOOL_NOT_FOUND:
        return INVENTORY_NOT_FOUND_ANSWER
    return INVENTORY_FALLBACK_ANSWER


def compose_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Compose every requested source outcome into one honest answer.

    Both tool outcomes and the policy outcome stay explicit: if a part failed,
    the answer says what could not be confirmed instead of guessing.
    """

    plan = _plan(state)
    parts: list[str] = []
    if SOURCE_RAG in plan:
        parts.append(_policy_text(state))
    if SOURCE_INCIDENT in plan:
        parts.append(_incident_text(state))
    if SOURCE_INVENTORY in plan:
        parts.append(_inventory_text(state))

    if not parts:
        parts.append(SAFE_ERROR_ANSWER)

    return {
        "answer": "\n\n".join(part for part in parts if part),
        "outcome": OUTCOME_COMPOSED,
    }


def request_clarification(state: dict[str, Any]) -> dict[str, Any]:
    """Ask for a valid identifier/product instead of guessing one."""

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
