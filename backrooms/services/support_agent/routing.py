"""Automatic source selection for the support agent.

The classifier decides, from the question alone, which sources are needed:
documentation (``rag``), the live incident tool (``incident``), the live
inventory tool (``inventory``), any ordered combination, or a clarification. It
returns a *structured, validated* plan, never hidden model reasoning:

1. Ask the configured generation LLM for strict JSON.
2. Validate every field; a malformed or unsupported answer is discarded.
3. Fall back to deterministic UUID/keyword rules.
4. Drop a tool that was requested without valid arguments; if nothing remains,
   ask for a clarification.

The classifier never fabricates an incident identifier or product.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from .tools.contracts import IncidentQuery
from .tools.contracts import InventoryQuery

SOURCE_RAG = "rag"
SOURCE_INCIDENT = "incident"
SOURCE_INVENTORY = "inventory"
SOURCE_ORDER = (SOURCE_RAG, SOURCE_INCIDENT, SOURCE_INVENTORY)

# Derived route labels. Existing labels (rag/incident/both/clarify) are kept so
# traces and earlier evals stay stable; combinations get explicit labels.
ROUTE_RAG = "rag"
ROUTE_INCIDENT = "incident"
ROUTE_INVENTORY = "inventory"
ROUTE_BOTH = "both"
ROUTE_RAG_INVENTORY = "rag+inventory"
ROUTE_INCIDENT_INVENTORY = "incident+inventory"
ROUTE_ALL = "all"
ROUTE_CLARIFY = "clarify"

ROUTES = frozenset(
    {
        ROUTE_RAG,
        ROUTE_INCIDENT,
        ROUTE_INVENTORY,
        ROUTE_BOTH,
        ROUTE_RAG_INVENTORY,
        ROUTE_INCIDENT_INVENTORY,
        ROUTE_ALL,
        ROUTE_CLARIFY,
    }
)

ROUTE_SOURCES: dict[str, tuple[str, ...]] = {
    ROUTE_RAG: (SOURCE_RAG,),
    ROUTE_INCIDENT: (SOURCE_INCIDENT,),
    ROUTE_INVENTORY: (SOURCE_INVENTORY,),
    ROUTE_BOTH: (SOURCE_RAG, SOURCE_INCIDENT),
    ROUTE_RAG_INVENTORY: (SOURCE_RAG, SOURCE_INVENTORY),
    ROUTE_INCIDENT_INVENTORY: (SOURCE_INCIDENT, SOURCE_INVENTORY),
    ROUTE_ALL: (SOURCE_RAG, SOURCE_INCIDENT, SOURCE_INVENTORY),
    ROUTE_CLARIFY: (),
}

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
    "discarded",
    "in progress",
)

_INVENTORY_KEYWORDS = (
    "stock",
    "inventory",
    "in stock",
    "out of stock",
    "do we have",
    "available",
    "availability",
    "quantity on hand",
    "units left",
    "reorder",
    "supplies",
)

# Intent that justifies a clarification when a tool was requested without a
# valid identifier/product. Deliberately narrower than the keyword lists above:
# a general "how many ..." question must fall back to RAG, not clarify.
_TOOL_INTENT_KEYWORDS = _TICKET_KEYWORDS + (
    "stock",
    "inventory",
    "in stock",
    "out of stock",
    "do we have",
    "available",
    "availability",
    "quantity on hand",
    "units left",
    "reorder",
    "supplies",
)

SYSTEM_PROMPT = (
    "You are the routing component of the Nexova support agent. Decide which "
    "source(s) answer the user's question.\n\n"
    "Sources (return them in this order: rag, incident, inventory):\n"
    "- rag: stable company knowledge (policies, pricing, training, SLA, "
    "objections).\n"
    "- incident: live incident/ticket data. Requires a real UUID from the "
    "question or supported filters.\n"
    "- inventory: live stock data. Requires a product name/SKU (or category/"
    "office filters).\n\n"
    "Return every source the question needs, e.g. ['rag','inventory'] for a "
    "policy + stock question. For any normal company or off-topic question that "
    "is not a ticket/product lookup, prefer ['rag'] so the knowledge base can "
    "answer or refuse honestly. Return [] only when the user is clearly asking "
    "about a ticket or product but omitted the identifier/product.\n\n"
    "Hard rules:\n"
    "1. Never invent, guess, or transform an incident identifier. Only use a "
    "UUID that literally appears in the question.\n"
    "2. A legacy ticket number (e.g. 'ticket 482') is NOT a UUID: clarify.\n"
    "3. Only extract a product name/SKU that literally appears in the question.\n"
    "4. Incident filters may only use status, origin, branch, category with: "
    "status=open|in_progress|resolved|discarded; origin=customer|branch|internal; "
    "branch=central|valencia_operations|miami_office|remote; category="
    "technical_failure|process_error|client_complaint|candidate_issue|"
    "staff_issue|sla_breach|data_quality|other.\n"
    "5. Inventory category must be training_kit|certification|"
    "onboarding_equipment; office must be Valencia|Miami.\n"
    "6. Do not send a policy question to a tool, or a tool question to RAG.\n\n"
    "Respond with JSON ONLY, no markdown:\n"
    '{"sources": ["rag"|"incident"|"inventory", ...], '
    '"incident_id": "<uuid or null>", '
    '"filters": {"status": null, "origin": null, "branch": null, '
    '"category": null}, '
    '"inventory": {"product": null, "sku": null, "category": null, '
    '"office": null}, '
    '"policy_question": "<subquestion or the original question>", '
    '"incident_question": "<subquestion or the original question>", '
    '"inventory_question": "<subquestion or the original question>"}'
)


@dataclass(frozen=True)
class RouteDecision:
    """Validated routing output consumed by the graph."""

    route: str
    incident_query: IncidentQuery = field(default_factory=IncidentQuery)
    policy_question: str = ""
    incident_question: str = ""
    reason: str = ""
    source_plan: tuple[str, ...] = ()
    inventory_query: InventoryQuery = field(default_factory=InventoryQuery)
    inventory_question: str = ""

    def to_trace(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "source_plan": list(self.source_plan),
            "incident_query": self.incident_query.to_trace(),
            "inventory_query": self.inventory_query.to_trace(),
            "policy_question": self.policy_question,
            "incident_question": self.incident_question,
            "inventory_question": self.inventory_question,
            "reason": self.reason,
        }


def sources_for_route(route: str | None) -> tuple[str, ...]:
    """Return the canonical source plan for a route label."""

    return ROUTE_SOURCES.get(route or "", ())


def _route_from_sources(sources: tuple[str, ...]) -> str:
    for route, plan in ROUTE_SOURCES.items():
        if plan == sources:
            return route
    return ROUTE_CLARIFY


def _canonical_sources(values: Any) -> tuple[str, ...] | None:
    if not isinstance(values, (list, tuple)):
        return None
    cleaned = []
    for value in values:
        source = str(value).strip().lower()
        if source not in SOURCE_ORDER:
            return None
        if source not in cleaned:
            cleaned.append(source)
    return tuple(source for source in SOURCE_ORDER if source in cleaned)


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


def _extract_product_phrase(text: str) -> str | None:
    """Best-effort product phrase for the deterministic fallback only."""

    patterns = (
        r"stock of (?:the )?(.+?)(?:[?.!,]|$)",
        r"(?:do|does) we have (?:any |the )?(.+?)(?: in stock)?(?:[?.!,]|$)",
        r"how many (.+?) (?:do we have|are (?:in stock|available))",
        r"(?:is|are) (?:the )?(.+?) in stock",
    )
    for pattern in patterns:
        match = re.search(pattern, text or "", re.IGNORECASE)
        if not match:
            continue
        phrase = re.sub(r"\s+in stock$", "", match.group(1).strip(), flags=re.I)
        phrase = phrase.strip(" .?!,")
        if phrase and phrase.lower() not in {"stock", "it", "them", "any", "we"}:
            return phrase
    return None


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

    if "sources" in payload:
        sources = _canonical_sources(payload.get("sources"))
        if sources is None:
            return None
    else:
        route = _clean(payload.get("route"))
        if route not in ROUTES:
            return None
        sources = sources_for_route(route)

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

    raw_inventory = payload.get("inventory")
    inventory = raw_inventory if isinstance(raw_inventory, dict) else {}
    inventory_query = InventoryQuery.from_mapping(inventory)

    # Drop a tool that was requested but has no valid arguments. If that leaves
    # nothing, the honest outcome is a clarification, never a guessed lookup.
    validated = tuple(
        source
        for source in sources
        if source == SOURCE_RAG
        or (source == SOURCE_INCIDENT and incident_query.has_lookup)
        or (source == SOURCE_INVENTORY and inventory_query.has_lookup)
    )
    if not validated:
        validated = ()

    # A spurious clarification on a general question is worse than a RAG miss:
    # the RAG refuses honestly. Only accept ``clarify`` when the question shows
    # real ticket/product intent; otherwise let the heuristic route it (default
    # RAG).
    if not validated and not (
        _has_any(question, _TOOL_INTENT_KEYWORDS)
        or _NUMERIC_TICKET_RE.search(question)
    ):
        return None

    route = _route_from_sources(validated)
    policy_question = _clean(payload.get("policy_question")) or question
    incident_question = _clean(payload.get("incident_question")) or question
    inventory_question = _clean(payload.get("inventory_question")) or question

    return RouteDecision(
        route=route,
        incident_query=incident_query,
        policy_question=policy_question,
        incident_question=incident_question,
        reason="llm",
        source_plan=validated,
        inventory_query=inventory_query,
        inventory_question=inventory_question,
    )


def _heuristic_route(question: str) -> RouteDecision:
    """Deterministic fallback: UUID, keyword, and product-phrase rules."""

    text = question or ""
    incident_id = _extract_uuid(text)
    looks_policy = _has_any(text, _POLICY_KEYWORDS)
    looks_ticket = _has_any(text, _TICKET_KEYWORDS) or bool(
        _NUMERIC_TICKET_RE.search(text)
    )
    looks_inventory = _has_any(text, _INVENTORY_KEYWORDS)

    inventory_query = InventoryQuery(
        name=_extract_product_phrase(text) if looks_inventory else None
    )

    if _NUMERIC_TICKET_RE.search(text) and not looks_inventory and not looks_policy:
        return RouteDecision(
            route=ROUTE_CLARIFY,
            policy_question=question,
            incident_question=question,
            inventory_question=question,
            reason="heuristic",
        )

    sources: list[str] = []
    if incident_id:
        sources.append(SOURCE_INCIDENT)
    if looks_policy:
        sources.append(SOURCE_RAG)
    if looks_inventory and inventory_query.has_lookup:
        sources.append(SOURCE_INVENTORY)

    if not sources and looks_inventory:
        # A stock question without a resolvable product: ask, don't guess.
        return RouteDecision(
            route=ROUTE_CLARIFY,
            policy_question=question,
            incident_question=question,
            inventory_question=question,
            reason="heuristic",
        )

    if not sources:
        if looks_ticket and not looks_policy:
            return RouteDecision(
                route=ROUTE_CLARIFY,
                policy_question=question,
                incident_question=question,
                inventory_question=question,
                reason="heuristic",
            )
        sources = [SOURCE_RAG]

    canonical = tuple(source for source in SOURCE_ORDER if source in sources)
    return RouteDecision(
        route=_route_from_sources(canonical),
        incident_query=IncidentQuery(
            incident_id=incident_id if SOURCE_INCIDENT in canonical else None
        ),
        policy_question=question,
        incident_question=question,
        reason="heuristic",
        source_plan=canonical,
        inventory_query=inventory_query,
        inventory_question=question,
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
    """Classify a question into an ordered source plan.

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
    "ROUTES",
    "ROUTE_ALL",
    "ROUTE_BOTH",
    "ROUTE_CLARIFY",
    "ROUTE_INCIDENT",
    "ROUTE_INCIDENT_INVENTORY",
    "ROUTE_INVENTORY",
    "ROUTE_RAG",
    "ROUTE_RAG_INVENTORY",
    "ROUTE_SOURCES",
    "ROUTING_LLM_DISABLED_ENV",
    "SOURCE_INCIDENT",
    "SOURCE_INVENTORY",
    "SOURCE_ORDER",
    "SOURCE_RAG",
    "RouteDecision",
    "classify_request",
    "sources_for_route",
]
