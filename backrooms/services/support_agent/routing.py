"""Automatic source selection for the support agent (Sprint 2).

The classifier decides, from the question alone, whether the agent needs the
documentation (RAG), the live incident tool, both, or a clarification. It
returns a *structured, validated* decision, never hidden model reasoning:

1. Ask the configured generation LLM for strict JSON.
2. Validate every field; a malformed or unsupported answer is discarded.
3. Fall back to deterministic UUID/keyword rules.
4. Default to clarification when a ticket is referenced without a valid UUID.

The classifier never fabricates an incident identifier.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from .tools.incidents import IncidentQuery

ROUTE_RAG = "rag"
ROUTE_INCIDENT = "incident"
ROUTE_BOTH = "both"
ROUTE_CLARIFY = "clarify"
ROUTES = frozenset({ROUTE_RAG, ROUTE_INCIDENT, ROUTE_BOTH, ROUTE_CLARIFY})

ROUTING_LLM_DISABLED_ENV = "AGENT_ROUTING_LLM_DISABLED"

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_NUMERIC_TICKET_RE = re.compile(r"\bticket\s+(?:number\s+)?#?\s*\d+\b", re.IGNORECASE)

_POLICY_KEYWORDS = (
    "cost",
    "price",
    "pricing",
    "fee",
    "fees",
    "policy",
    "policies",
    "contract",
    "contracts",
    "guarantee",
    "guarantees",
    "discount",
    "discounts",
    "sla",
    "headhunting",
    "training programme",
    "training program",
    "outsourcing",
    "minimum",
    "standard",
    "replacement",
    "objection",
    "competitor",
    "how much",
)

_TICKET_KEYWORDS = (
    "incident",
    "incidents",
    "ticket",
    "tickets",
    "case status",
    "status of",
    "current status",
    "logged",
    "opened",
    "resolved",
    "discarded",
    "in progress",
)

SYSTEM_PROMPT = (
    "You are the routing component of the Nexova support agent. Decide which "
    "source(s) answer the user's question.\n\n"
    "Routes:\n"
    "- rag: stable company knowledge (policies, pricing, training, SLA, "
    "objections). No live ticket lookup.\n"
    "- incident: live incident/ticket data. Requires a real UUID from the "
    "question or supported filters.\n"
    "- both: the question needs a policy answer AND a live incident lookup.\n"
    "- clarify: a ticket is referenced but no valid UUID/filters are present.\n\n"
    "Hard rules:\n"
    "1. Never invent, guess, or transform an incident identifier. Only use a "
    "UUID that literally appears in the question.\n"
    "2. A legacy ticket number (e.g. 'ticket 482') is NOT a UUID: route clarify.\n"
    "3. Filters may only use: status, origin, branch, category, and only with "
    "these values: status=open|in_progress|resolved|discarded; "
    "origin=customer|branch|internal; branch=central|valencia_operations|"
    "miami_office|remote; category=technical_failure|process_error|"
    "client_complaint|candidate_issue|staff_issue|sla_breach|data_quality|other.\n"
    "4. Policy questions and ticket questions are different bug classes: do not "
    "send a policy question to the incident tool, and do not send a ticket "
    "question to RAG.\n\n"
    "Respond with JSON ONLY, no markdown:\n"
    '{"route": "rag|incident|both|clarify", '
    '"incident_id": "<uuid or null>", '
    '"filters": {"status": null, "origin": null, "branch": null, '
    '"category": null}, '
    '"policy_question": "<subquestion or the original question>", '
    '"incident_question": "<subquestion or the original question>"}'
)


@dataclass(frozen=True)
class RouteDecision:
    """Validated routing output consumed by the graph."""

    route: str
    incident_query: IncidentQuery
    policy_question: str
    incident_question: str
    reason: str = ""

    def to_trace(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "incident_query": self.incident_query.to_trace(),
            "policy_question": self.policy_question,
            "incident_question": self.incident_question,
            "reason": self.reason,
        }


def _as_bool(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _extract_uuid(question: str) -> str | None:
    match = _UUID_RE.search(question or "")
    return match.group(0) if match else None


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    lowered = (text or "").lower()
    return any(keyword in lowered for keyword in keywords)


def _default_client() -> Any:
    from data.process import rag as knowledge_base

    return knowledge_base._openai_client()


def _default_model() -> str:
    from data.process import rag as knowledge_base

    return knowledge_base.get_settings().llm_model


def _extract_json(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```$", "", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        payload = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _decision_from_payload(
    payload: dict[str, Any] | None, question: str
) -> RouteDecision | None:
    """Validate raw classifier output; ``None`` means fall back to heuristics."""

    if not isinstance(payload, dict):
        return None

    route = _clean(payload.get("route"))
    if route not in ROUTES:
        return None

    incident_id = _clean(payload.get("incident_id"))
    if incident_id is not None and not _UUID_RE.fullmatch(incident_id):
        # The model must never invent or coerce an identifier.
        return None

    raw_filters = payload.get("filters")
    filters = raw_filters if isinstance(raw_filters, dict) else {}
    incident_query = IncidentQuery.from_mapping(
        {
            "incident_id": incident_id,
            "status": filters.get("status"),
            "origin": filters.get("origin"),
            "branch": filters.get("branch"),
            "category": filters.get("category"),
        }
    )

    if route in (ROUTE_INCIDENT, ROUTE_BOTH) and not incident_query.has_lookup:
        # A lookup route without a valid identifier/filter is a clarification.
        route = ROUTE_CLARIFY

    policy_question = _clean(payload.get("policy_question")) or question
    incident_question = _clean(payload.get("incident_question")) or question

    return RouteDecision(
        route=route,
        incident_query=incident_query,
        policy_question=policy_question,
        incident_question=incident_question,
        reason="llm",
    )


def _heuristic_route(question: str) -> RouteDecision:
    """Deterministic fallback: UUID and keyword rules, then clarify/rag."""

    text = question or ""
    incident_id = _extract_uuid(text)
    looks_policy = _has_any(text, _POLICY_KEYWORDS)
    looks_ticket = _has_any(text, _TICKET_KEYWORDS) or bool(
        _NUMERIC_TICKET_RE.search(text)
    )

    if incident_id and looks_policy:
        route = ROUTE_BOTH
    elif incident_id:
        route = ROUTE_INCIDENT
    elif _NUMERIC_TICKET_RE.search(text) or (looks_ticket and not looks_policy):
        route = ROUTE_CLARIFY
    else:
        route = ROUTE_RAG

    query = IncidentQuery(
        incident_id=incident_id if route in (ROUTE_INCIDENT, ROUTE_BOTH) else None
    )
    return RouteDecision(
        route=route,
        incident_query=query,
        policy_question=question,
        incident_question=question,
        reason="heuristic",
    )


def _llm_route(question: str, client: Any | None) -> RouteDecision | None:
    llm = client or _default_client()
    model = getattr(llm, "model_name", None) or _default_model()
    response = llm.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        temperature=0,
    )
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    content = getattr(getattr(choices[0], "message", None), "content", None)
    return _decision_from_payload(_extract_json(content or ""), question)


def classify_request(
    question: str, *, client: Any | None = None
) -> RouteDecision:
    """Classify a question into rag / incident / both / clarify.

    The LLM is tried first (unless disabled), then a deterministic fallback.
    This function never raises for a normal question.
    """

    if not _as_bool(os.getenv(ROUTING_LLM_DISABLED_ENV)):
        try:
            decision = _llm_route(question, client)
        except Exception:  # noqa: BLE001 - fall back to deterministic routing
            decision = None
        if decision is not None:
            return decision
    return _heuristic_route(question)


__all__ = [
    "ROUTE_BOTH",
    "ROUTE_CLARIFY",
    "ROUTE_INCIDENT",
    "ROUTE_RAG",
    "ROUTES",
    "ROUTING_LLM_DISABLED_ENV",
    "RouteDecision",
    "classify_request",
]
