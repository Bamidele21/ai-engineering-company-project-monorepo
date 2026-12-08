"""Minimal typed state for the Nexova support-agent graph.

The state intentionally carries only what a node needs to decide the next step:
the question, the selected source plan, the retrieved context, the typed tool
results, the answer, and an explicit outcome/error pair. There is no
conversation history.

Sprint 2 added route intent, validated tool arguments, tool results, and source
outcomes. The optional inventory tool adds one more typed query/result pair and
the ordered ``source_plan`` that drives multi-source execution.
"""

from __future__ import annotations

from typing import Any, TypedDict


OUTCOME_RECEIVED = "received"
OUTCOME_CLASSIFIED = "classified"
OUTCOME_INVALID_INPUT = "invalid_input"
OUTCOME_CLARIFICATION = "clarification"
OUTCOME_RETRIEVED = "retrieved"
OUTCOME_RETRIEVAL_ERROR = "retrieval_error"
OUTCOME_ANSWERED = "answered"
OUTCOME_GENERATION_ERROR = "generation_error"
OUTCOME_NO_INFORMATION = "no_information"
OUTCOME_INCIDENT_FOUND = "incident_found"
OUTCOME_INCIDENT_EMPTY = "incident_empty"
OUTCOME_INCIDENT_NOT_FOUND = "incident_not_found"
OUTCOME_TOOL_FALLBACK = "tool_fallback"
OUTCOME_INVENTORY_FOUND = "inventory_found"
OUTCOME_INVENTORY_EMPTY = "inventory_empty"
OUTCOME_INVENTORY_NOT_FOUND = "inventory_not_found"
OUTCOME_INVENTORY_FALLBACK = "inventory_fallback"
OUTCOME_COMPOSED = "composed"
OUTCOME_MEMORY_ACK = "memory_ack"
OUTCOME_GENERAL_ANSWERED = "general_answered"
OUTCOME_GUARDRAIL_BLOCKED = "guardrail_blocked"
OUTCOME_ERROR = "error"


class StateContractError(ValueError):
    """Raised when a node writes outside the declared state schema."""


class AgentState(TypedDict, total=False):
    """The complete graph state. ``total=False`` lets each node return a patch."""

    question: str
    route: str
    source_plan: list[str]
    context: list[dict[str, Any]]
    incident_query: dict[str, Any]
    inventory_query: dict[str, Any]
    policy_question: str
    incident_question: str
    inventory_question: str
    tool_result: dict[str, Any]
    inventory_result: dict[str, Any]
    sources: list[str]
    answer: str
    outcome: str
    error: str
    failed_node: str
    conversation_id: str
    user_id: str
    run_id: str
    memory_context: list[dict[str, Any]]
    memory_decision: dict[str, Any]
    memory_proposal: dict[str, Any]
    pending_proposal_id: str
    proposal_ack_text: str
    guard_scope: str
    guard_action: str
    guard_failure_type: str
    guard_reason: str
    redirect_required: bool
    content_findings: list[dict[str, Any]]
    output_guard_action: str
    output_guard_failure_type: str
    output_guard_reason: str


STATE_KEYS = frozenset(AgentState.__annotations__)


def validate_state_update(node_name: str, update: Any) -> None:
    """Fail clearly when a node returns a non-dict or an undeclared state key.

    LangGraph does not runtime-type-check ``TypedDict`` state, so this explicit
    contract check is what makes a mistyped state update fail at the boundary.
    """

    if not isinstance(update, dict):
        raise StateContractError(
            f"{node_name} must return a dict state update, got {type(update).__name__}"
        )
    unknown = set(update) - STATE_KEYS
    if unknown:
        raise StateContractError(
            f"{node_name} returned unknown state key(s): "
            + ", ".join(sorted(unknown))
        )
