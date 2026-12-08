"""Dedicated ``nexova_rfp_intake`` graph; separate from the support-agent graph."""

from __future__ import annotations

import logging
from collections import defaultdict
from functools import wraps
from typing import Any, Callable, Iterable, Mapping

from langgraph.graph import END, START, StateGraph

from data.pipelines.rfp_intake import nodes
from data.pipelines.rfp_intake.llm import get_llm
from data.pipelines.rfp_intake.state import IntakeState, validate_state_update

GRAPH_NAME = "nexova_rfp_intake"

logger = logging.getLogger("nexova.rfp.intake.graph")

NODE_NAMES: tuple[str, ...] = (
    "classify",
    "discard",
    "extract_metadata",
    "orchestrate",
    "department_worker",
    "synthesize",
)

STATIC_EDGES: dict[str, tuple[str, ...]] = {
    START: ("classify",),
    "discard": (END,),
    "extract_metadata": ("orchestrate",),
    "department_worker": ("synthesize",),
    "synthesize": (END,),
}

CONDITIONAL_TARGETS: dict[str, dict[str, str]] = {
    "classify": {
        "discard": "discard",
        "extract_metadata": "extract_metadata",
    },
    "orchestrate": {
        "department_worker": "department_worker",
        "synthesize": "synthesize",
    },
}


class GraphContractError(ValueError):
    """Raised when the declared graph topology is malformed."""


def validate_topology(
    node_names: Iterable[str],
    conditional_targets: Mapping[str, Mapping[str, str]],
    static_edges: Mapping[str, Iterable[str]] | None = None,
) -> None:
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
    @wraps(fn)
    def wrapper(state: dict[str, Any]) -> dict[str, Any]:
        update = fn(state)
        validate_state_update(node_name, update)
        return update

    return wrapper


def _with_valid_rfp_notification(
    orchestrate: Callable[[dict[str, Any]], dict[str, Any]],
    on_valid_rfp: Callable[[dict[str, Any]], None],
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Wrap ``orchestrate`` so a valid RFP is announced before the workers run.

    The callback is best-effort: a notification outage must never fail intake,
    so every exception is logged and swallowed.
    """

    @wraps(orchestrate)
    def wrapper(state: dict[str, Any]) -> dict[str, Any]:
        update = orchestrate(state)
        try:
            on_valid_rfp(
                {
                    "classification": dict(state.get("classification") or {}),
                    "metadata": dict(update.get("metadata") or {}),
                    "routing_plan": dict(update.get("routing_plan") or {}),
                }
            )
        except Exception:  # noqa: BLE001 - notifications are best-effort
            logger.exception("Realtime RFP notification callback failed")
        return update

    return wrapper


def build_graph(
    llm: Any | None = None,
    on_valid_rfp: Callable[[dict[str, Any]], None] | None = None,
) -> Any:
    """Build and compile the DB-free intake graph (no checkpointer).

    When ``on_valid_rfp`` is provided, it fires once after classification and
    metadata extraction (``orchestrate``), before the department workers fan
    out. The callback receives classification, metadata (including
    ``departments_needed``) and the routing plan.
    """

    validate_topology(NODE_NAMES, CONDITIONAL_TARGETS, STATIC_EDGES)
    node_fns = nodes.make_nodes(llm if llm is not None else get_llm())
    if on_valid_rfp is not None:
        node_fns["orchestrate"] = _with_valid_rfp_notification(
            node_fns["orchestrate"], on_valid_rfp
        )

    builder = StateGraph(IntakeState)
    for name in NODE_NAMES:
        builder.add_node(name, checked_node(name, node_fns[name]))

    builder.add_edge(START, "classify")
    builder.add_conditional_edges(
        "classify",
        nodes.route_after_classify,
        CONDITIONAL_TARGETS["classify"],
    )
    builder.add_edge("discard", END)
    builder.add_edge("extract_metadata", "orchestrate")
    builder.add_conditional_edges(
        "orchestrate",
        nodes.fan_out_departments,
        CONDITIONAL_TARGETS["orchestrate"],
    )
    builder.add_edge("department_worker", "synthesize")
    builder.add_edge("synthesize", END)

    return builder.compile(name=GRAPH_NAME)
