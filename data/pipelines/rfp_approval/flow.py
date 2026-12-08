"""Public entrypoint helpers for the Part 3 approval graph.

The backend runner owns persistence; this module provides the handoff
validation, initial state, thread-id convention, and small invoke/resume
helpers used by the runner, tests, and the reproducible E2E script.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from langgraph.types import Command

from data.pipelines.rfp_approval import settings
from data.pipelines.rfp_approval.graph import (
    ApprovalInputError,
    ApprovalResultError,
    build_graph,
)

RESPONSE_HANDOFF_SCHEMA = "rfp_response.handoff.v1"

DecisionProvider = Callable[[dict[str, Any]], dict[str, Any] | None]


def validate_response_handoff(handoff: Any) -> dict[str, Any]:
    """Validate the Part 2 handoff before any graph run."""

    from data.pipelines.rfp_approval.graph import _validate_handoff

    return _validate_handoff(handoff)


def thread_id_for(ticket_id: str, approval_run_id: str) -> str:
    return f"rfp-{ticket_id}:approval:{approval_run_id}"


def initial_state(
    handoff: dict[str, Any],
    *,
    max_iterations: int | None = None,
    deadline_seconds: int | None = None,
) -> dict[str, Any]:
    validated = validate_response_handoff(handoff)
    iterations = (
        settings.max_iterations()
        if max_iterations is None
        else max(1, int(max_iterations))
    )
    budget = (
        settings.deadline_seconds()
        if deadline_seconds is None
        else max(1, int(deadline_seconds))
    )
    return {
        "ticket_id": str(validated.get("ticket_id") or ""),
        "rfp_id": str(validated.get("rfp_id") or ""),
        "handoff": dict(validated),
        "metadata": dict(validated.get("metadata") or {}),
        "departments": [],
        "max_iterations": iterations,
        "deadline_at": time.monotonic() + budget,
        "results": {},
        "trace": [],
    }


def build_config(thread_id: str, *, max_concurrency: int | None = None) -> dict[str, Any]:
    return {
        "configurable": {
            "thread_id": thread_id,
            # LangGraph 1.2.25's strict-resume check; rejects stale/unknown
            # interrupt ids before they can be applied to a different round.
            "__pregel_strict_resume": True,
        },
        "recursion_limit": 50,
        "max_concurrency": max_concurrency or settings.max_concurrency(),
    }


def pending_interrupts(graph: Any, config: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the currently pending interrupts with stable ids and payloads."""

    snapshot = graph.get_state(config)
    pending: list[dict[str, Any]] = []
    for task in snapshot.tasks:
        for intr in task.interrupts:
            value = intr.value if isinstance(intr.value, dict) else {}
            pending.append({"id": intr.id, "value": dict(value)})
    return pending


def resume_command(
    interrupt_id: str, decision: dict[str, Any]
) -> Command:
    return Command(resume={interrupt_id: dict(decision)})


def invoke_initial(
    graph: Any,
    handoff: dict[str, Any],
    *,
    thread_id: str,
    config: dict[str, Any] | None = None,
    max_iterations: int | None = None,
    deadline_seconds: int | None = None,
) -> dict[str, Any]:
    run_config = config or build_config(thread_id)
    return graph.invoke(
        initial_state(
            handoff,
            max_iterations=max_iterations,
            deadline_seconds=deadline_seconds,
        ),
        config=run_config,
    )


def resume_interrupt(
    graph: Any,
    interrupt_id: str,
    decision: dict[str, Any],
    *,
    config: dict[str, Any],
) -> dict[str, Any]:
    return graph.invoke(resume_command(interrupt_id, decision), config=config)


def _decision_for(
    provider: DecisionProvider | dict[str, Any] | None,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    if provider is None:
        return None
    if isinstance(provider, dict):
        department_id = str(payload.get("department_id") or "")
        return provider.get(department_id)
    return provider(payload)


def run_approval_pipeline(
    handoff: dict[str, Any],
    *,
    llm: Any | None = None,
    checkpointer: Any,
    thread_id: str,
    decisions: DecisionProvider | dict[str, Any] | None = None,
    max_iterations: int | None = None,
    deadline_seconds: int | None = None,
    max_steps: int = 50,
) -> dict[str, Any]:
    """Drive the graph with simulated/programmatic approvals.

    Intended for tests and the reproducible E2E script. Production uses the
    backend runner plus the API/Celery resume path. A mapping provider supplies
    one decision per department; a callable receives the interrupt payload and
    can return a fresh decision for each revision round.
    """

    graph = build_graph(llm, checkpointer=checkpointer)
    config = build_config(thread_id)
    state = graph.invoke(
        initial_state(
            handoff,
            max_iterations=max_iterations,
            deadline_seconds=deadline_seconds,
        ),
        config=config,
    )
    for _ in range(max_steps):
        pending = pending_interrupts(graph, config)
        if not pending:
            break
        progressed = False
        for interrupt in pending:
            decision = _decision_for(decisions, interrupt["value"])
            if decision is None:
                continue
            state = graph.invoke(
                resume_command(interrupt["id"], decision), config=config
            )
            progressed = True
            break
        if not progressed:
            break
    result = state.get("result")
    if not isinstance(result, dict):
        raise ApprovalResultError("The approval graph produced no result")
    return result


__all__ = [
    "DecisionProvider",
    "RESPONSE_HANDOFF_SCHEMA",
    "build_config",
    "initial_state",
    "invoke_initial",
    "pending_interrupts",
    "resume_command",
    "resume_interrupt",
    "run_approval_pipeline",
    "thread_id_for",
    "validate_response_handoff",
]
