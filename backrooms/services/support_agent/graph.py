"""Graph construction, explicit contracts, and startup compilation.

The graph is compiled before any execution. ``build_graph`` also validates its
own topology contract because LangGraph does not runtime-type-check
``TypedDict`` state or verify every declared destination for us.

Sprint 2 adds automatic source selection and two read-only tool nodes (incident
and inventory) while keeping the Part 1 RAG path intact.
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache, wraps
from typing import Any, Callable, Iterable, Mapping

from langgraph.graph import END, START, StateGraph

from . import guard_nodes, memory_nodes, nodes
from .checkpoints import get_checkpointer
from .state import AgentState, validate_state_update

GRAPH_NAME = "nexova_support_agent"

NODE_NAMES: tuple[str, ...] = (
    "receive_question",
    "guard_security",
    "resolve_pending",
    "guard_input",
    "guard_block",
    "general_answer",
    "recall_memory",
    "classify_request",
    "retrieve_context",
    "generate_answer",
    "lookup_incident",
    "render_incident",
    "tool_fallback",
    "lookup_inventory",
    "render_inventory",
    "inventory_fallback",
    "compose_answer",
    "request_clarification",
    "invalid_input",
    "no_information",
    "proposal_ack",
    "guard_output",
    "self_evaluate",
    "safe_error",
)

STATIC_EDGES: dict[str, tuple[str, ...]] = {
    START: ("receive_question",),
    "general_answer": ("guard_output",),
    "recall_memory": ("classify_request",),
    "render_incident": ("guard_output",),
    "tool_fallback": ("guard_output",),
    "render_inventory": ("guard_output",),
    "inventory_fallback": ("guard_output",),
    "compose_answer": ("guard_output",),
    "request_clarification": ("guard_output",),
    "no_information": ("guard_output",),
    "guard_output": ("self_evaluate",),
    "guard_block": (END,),
    "proposal_ack": (END,),
    "invalid_input": (END,),
    "safe_error": (END,),
    "self_evaluate": (END,),
}

CONDITIONAL_TARGETS: dict[str, dict[str, str]] = {
    "receive_question": {
        "invalid_input": "invalid_input",
        "guard_security": "guard_security",
    },
    "guard_security": {
        "guard_block": "guard_block",
        "resolve_pending": "resolve_pending",
    },
    "resolve_pending": {
        "proposal_ack": "proposal_ack",
        "guard_input": "guard_input",
    },
    "guard_input": {
        "guard_block": "guard_block",
        "general_answer": "general_answer",
        "recall_memory": "recall_memory",
    },
    "classify_request": {
        "safe_error": "safe_error",
        "retrieve_context": "retrieve_context",
        "lookup_incident": "lookup_incident",
        "lookup_inventory": "lookup_inventory",
        "request_clarification": "request_clarification",
    },
    "retrieve_context": {
        "safe_error": "safe_error",
        "generate_answer": "generate_answer",
        "no_information": "no_information",
        "lookup_incident": "lookup_incident",
        "lookup_inventory": "lookup_inventory",
        "compose_answer": "compose_answer",
    },
    "generate_answer": {
        "safe_error": "safe_error",
        "guard_output": "guard_output",
        "lookup_incident": "lookup_incident",
        "lookup_inventory": "lookup_inventory",
        "compose_answer": "compose_answer",
    },
    "lookup_incident": {
        "render_incident": "render_incident",
        "tool_fallback": "tool_fallback",
        "lookup_inventory": "lookup_inventory",
        "compose_answer": "compose_answer",
    },
    "lookup_inventory": {
        "render_inventory": "render_inventory",
        "inventory_fallback": "inventory_fallback",
        "compose_answer": "compose_answer",
    },
}


class GraphContractError(ValueError):
    """Raised when the declared graph topology is malformed."""


def validate_topology(
    node_names: Iterable[str],
    conditional_targets: Mapping[str, Mapping[str, str]],
    static_edges: Mapping[str, Iterable[str]] | None = None,
) -> None:
    """Reject unknown destinations and unreachable nodes before compiling."""

    known = set(node_names)
    for source, targets in conditional_targets.items():
        if source not in known:
            raise GraphContractError(
                f"conditional edge source is not a node: {source}"
            )
        for key, target in targets.items():
            if target != END and target not in known:
                raise GraphContractError(
                    f"edge {source}.{key} points at unknown node: {target}"
                )

    if static_edges is None:
        return

    adjacency: dict[str, set[str]] = defaultdict(set)
    for source, targets in static_edges.items():
        adjacency[source].update(targets)
    for source, targets in conditional_targets.items():
        adjacency[source].update(targets.values())

    reached: set[str] = set()
    stack = [START]
    while stack:
        current = stack.pop()
        if current in reached:
            continue
        reached.add(current)
        for neighbour in adjacency.get(current, ()):
            if neighbour != END and neighbour not in reached:
                stack.append(neighbour)

    unreachable = known - reached
    if unreachable:
        raise GraphContractError(
            "unreachable node(s): " + ", ".join(sorted(unreachable))
        )


def checked_node(
    node_name: str, fn: Callable[[dict[str, Any]], dict[str, Any]]
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Wrap a node so an out-of-schema state update fails clearly."""

    @wraps(fn)
    def wrapper(state: dict[str, Any]) -> dict[str, Any]:
        update = fn(state)
        validate_state_update(node_name, update)
        return update

    return wrapper


def build_graph(
    *,
    checkpointer: Any | None = None,
    interrupt_before: list[str] | None = None,
) -> Any:
    """Build, validate, and compile the agent graph."""

    validate_topology(NODE_NAMES, CONDITIONAL_TARGETS, STATIC_EDGES)

    builder = StateGraph(AgentState)

    node_fns = {
        "receive_question": nodes.receive_question,
        "guard_security": guard_nodes.guard_security,
        "resolve_pending": memory_nodes.resolve_pending,
        "guard_input": guard_nodes.guard_input,
        "guard_block": guard_nodes.guard_block,
        "general_answer": guard_nodes.general_answer,
        "recall_memory": memory_nodes.recall_memory,
        "classify_request": nodes.classify_request,
        "retrieve_context": nodes.retrieve_context,
        "generate_answer": nodes.generate_answer,
        "lookup_incident": nodes.lookup_incident,
        "render_incident": nodes.render_incident,
        "tool_fallback": nodes.tool_fallback,
        "lookup_inventory": nodes.lookup_inventory,
        "render_inventory": nodes.render_inventory,
        "inventory_fallback": nodes.inventory_fallback,
        "compose_answer": nodes.compose_answer,
        "request_clarification": nodes.request_clarification,
        "invalid_input": nodes.invalid_input,
        "no_information": nodes.no_information,
        "proposal_ack": memory_nodes.proposal_ack,
        "guard_output": guard_nodes.guard_output,
        "self_evaluate": memory_nodes.self_evaluate,
        "safe_error": nodes.safe_error,
    }
    for name, fn in node_fns.items():
        builder.add_node(name, checked_node(name, fn))

    builder.add_edge(START, "receive_question")
    builder.add_conditional_edges(
        "receive_question",
        nodes.route_after_receive,
        CONDITIONAL_TARGETS["receive_question"],
    )
    builder.add_conditional_edges(
        "guard_security",
        guard_nodes.route_after_guard_security,
        CONDITIONAL_TARGETS["guard_security"],
    )
    builder.add_conditional_edges(
        "resolve_pending",
        memory_nodes.route_after_resolve,
        CONDITIONAL_TARGETS["resolve_pending"],
    )
    builder.add_conditional_edges(
        "guard_input",
        guard_nodes.route_after_guard_input,
        CONDITIONAL_TARGETS["guard_input"],
    )
    builder.add_edge("general_answer", "guard_output")
    builder.add_edge("guard_block", END)
    builder.add_edge("recall_memory", "classify_request")
    builder.add_conditional_edges(
        "classify_request",
        nodes.route_after_classify,
        CONDITIONAL_TARGETS["classify_request"],
    )
    builder.add_conditional_edges(
        "retrieve_context",
        nodes.route_after_retrieve,
        CONDITIONAL_TARGETS["retrieve_context"],
    )
    builder.add_conditional_edges(
        "generate_answer",
        nodes.route_after_generate,
        CONDITIONAL_TARGETS["generate_answer"],
    )
    builder.add_conditional_edges(
        "lookup_incident",
        nodes.route_after_lookup,
        CONDITIONAL_TARGETS["lookup_incident"],
    )
    builder.add_conditional_edges(
        "lookup_inventory",
        nodes.route_after_inventory,
        CONDITIONAL_TARGETS["lookup_inventory"],
    )
    builder.add_edge("render_incident", "guard_output")
    builder.add_edge("tool_fallback", "guard_output")
    builder.add_edge("render_inventory", "guard_output")
    builder.add_edge("inventory_fallback", "guard_output")
    builder.add_edge("compose_answer", "guard_output")
    builder.add_edge("request_clarification", "guard_output")
    builder.add_edge("no_information", "guard_output")
    builder.add_edge("guard_output", "self_evaluate")
    builder.add_edge("proposal_ack", END)
    builder.add_edge("invalid_input", END)
    builder.add_edge("safe_error", END)
    builder.add_edge("self_evaluate", END)

    return builder.compile(
        checkpointer=checkpointer,
        interrupt_before=interrupt_before,
        name=GRAPH_NAME,
    )


@lru_cache(maxsize=1)
def get_compiled_graph() -> Any:
    """Compile the production graph once during application startup."""

    return build_graph(checkpointer=get_checkpointer())


def reset_compiled_graph() -> None:
    """Clear the startup graph cache (used by tests and after config changes)."""

    get_compiled_graph.cache_clear()
