"""Typed state for the approval parent graph and per-department branch graph.

The parent fans out one ``Send`` task per active department. LangGraph does not
persist a ``Send`` payload as resumable branch state, so each branch is a
compiled subgraph with its own ``BranchState``. Only the final result is merged
back into the parent state.
"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from data.pipelines.rfp_response.state import StateContractError, validate_state_update

OUTCOME_PREPARED = "prepared"
OUTCOME_AWAITING_APPROVAL = "awaiting_approval"
OUTCOME_APPROVED = "approved"
OUTCOME_REVISION_REQUIRED = "revision_required"
OUTCOME_REVISED = "revised"
OUTCOME_NEEDS_REVIEW = "needs_human_review"
OUTCOME_REJECTED = "rejected"
OUTCOME_COMPLETED = "completed"
OUTCOME_NO_DEPARTMENTS = "no_active_departments"


def merge_results(
    left: dict[str, dict[str, Any]] | None,
    right: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Parent reducer: each branch writes its own department result exactly once."""

    merged = dict(left or {})
    for department_id, result in (right or {}).items():
        if department_id in merged:
            raise StateContractError(
                f"Duplicate approval result for department {department_id}"
            )
        merged[department_id] = result
    return merged


def keep_last(left: Any, right: Any) -> Any:
    """Parent reducer for shared scalars returned by multiple subgraph branches.

    A compiled subgraph returns its full state. Several branches completing in
    the same superstep therefore write the same ``ticket_id``/``metadata``/
    ``outcome`` keys. The values are identical parent context (or a later
    finalizer's authoritative result), so keeping the latest non-None write is
    safe and avoids LangGraph's one-value-per-step error.
    """

    return right if right is not None else left


def merge_trace(
    left: list[dict[str, Any]] | None,
    right: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Deduplicate trace events by ``event_id`` so interrupt replay is idempotent.

    LangGraph re-executes an interrupt node from the start on resume; the node
    cannot know it is being replayed, so the reducer keeps the first occurrence
    of a deterministic event id and ignores repeats. Order follows the first
    observation, which is the execution order the operator needs.
    """

    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in list(left or []) + list(right or []):
        if not isinstance(entry, dict):
            raise StateContractError("Trace entries must be objects")
        event_id = str(entry.get("event_id") or "").strip()
        if not event_id:
            raise StateContractError("Trace entries must have an event_id")
        if event_id in seen:
            continue
        seen.add(event_id)
        merged.append(dict(entry))
    return merged


class ApprovalState(TypedDict, total=False):
    """Parent graph state. ``departments`` are the Send payloads."""

    ticket_id: Annotated[str, keep_last]
    rfp_id: Annotated[str, keep_last]
    handoff: dict[str, Any]
    metadata: Annotated[dict[str, Any], keep_last]
    departments: list[dict[str, Any]]
    max_iterations: Annotated[int, keep_last]
    deadline_at: Annotated[float, keep_last]
    results: Annotated[dict[str, dict[str, Any]], merge_results]
    trace: Annotated[list[dict[str, Any]], merge_trace]
    final_document: dict[str, Any] | None
    result: Annotated[dict[str, Any], keep_last]
    outcome: Annotated[str, keep_last]


class BranchState(TypedDict, total=False):
    """One department's approval/revision state inside its own subgraph."""

    ticket_id: str
    rfp_id: str
    language: str | None
    ticket_currency: str | None
    department: dict[str, Any]
    all_sections: list[dict[str, Any]]
    metadata: dict[str, Any]
    max_iterations: int
    deadline_at: float
    revision_round: int
    draft_content: str
    evaluation_result: dict[str, Any]
    commitments: dict[str, Any]
    arbitration: list[dict[str, Any]]
    decision: dict[str, Any]
    feedback: str | None
    knowledge: list[dict[str, Any]]
    knowledge_sources: list[dict[str, Any]]
    trace: Annotated[list[dict[str, Any]], merge_trace]
    result: dict[str, Any]
    results: dict[str, dict[str, Any]]
    error: str
    outcome: str


APPROVAL_STATE_KEYS = frozenset(ApprovalState.__annotations__)
BRANCH_STATE_KEYS = frozenset(BranchState.__annotations__)


def validate_approval_update(node_name: str, update: Any) -> None:
    validate_state_update(node_name, update, APPROVAL_STATE_KEYS)


def validate_branch_update(node_name: str, update: Any) -> None:
    validate_state_update(node_name, update, BRANCH_STATE_KEYS)


def trace_event(
    *,
    event_id: str,
    node: str,
    agent: str,
    department_id: str | None = None,
    revision: int | None = None,
    input_summary: dict[str, Any] | None = None,
    output_summary: dict[str, Any] | None = None,
    status: str = "ok",
) -> dict[str, Any]:
    """Build one structured trace entry for the state ``trace`` channel."""

    from datetime import datetime, timezone

    return {
        "event_id": event_id,
        "node": node,
        "agent": agent,
        "department_id": department_id,
        "revision": revision,
        "input": dict(input_summary or {}),
        "output": dict(output_summary or {}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": status,
    }


__all__ = [
    "APPROVAL_STATE_KEYS",
    "BRANCH_STATE_KEYS",
    "OUTCOME_APPROVED",
    "OUTCOME_AWAITING_APPROVAL",
    "OUTCOME_COMPLETED",
    "OUTCOME_NEEDS_REVIEW",
    "OUTCOME_NO_DEPARTMENTS",
    "OUTCOME_PREPARED",
    "OUTCOME_REJECTED",
    "OUTCOME_REVISION_REQUIRED",
    "OUTCOME_REVISED",
    "ApprovalState",
    "BranchState",
    "StateContractError",
    "keep_last",
    "merge_results",
    "merge_trace",
    "trace_event",
    "validate_approval_update",
    "validate_branch_update",
]
