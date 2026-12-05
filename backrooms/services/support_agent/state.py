"""Minimal typed state for the Nexova support-agent graph.

The state intentionally carries only what a node needs to decide the next step:
the question, the retrieved context, the answer, and an explicit outcome/error
pair. There is no conversation history.
"""

from __future__ import annotations

from typing import Any, TypedDict


OUTCOME_RECEIVED = "received"
OUTCOME_INVALID_INPUT = "invalid_input"
OUTCOME_RETRIEVED = "retrieved"
OUTCOME_RETRIEVAL_ERROR = "retrieval_error"
OUTCOME_ANSWERED = "answered"
OUTCOME_GENERATION_ERROR = "generation_error"
OUTCOME_NO_INFORMATION = "no_information"
OUTCOME_ERROR = "error"


class StateContractError(ValueError):
    """Raised when a node writes outside the declared state schema."""


class AgentState(TypedDict, total=False):
    """The complete graph state. ``total=False`` lets each node return a patch."""

    question: str
    context: list[dict[str, Any]]
    answer: str
    outcome: str
    error: str
    failed_node: str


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
