"""Typed state for the dedicated ``nexova_rfp_intake`` graph."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

OUTCOME_CLASSIFIED = "classified"
OUTCOME_DISCARDED = "discarded"
OUTCOME_METADATA = "metadata_extracted"
OUTCOME_ORCHESTRATED = "orchestrated"
OUTCOME_SYNTHESIZED = "synthesized"


class StateContractError(ValueError):
    """Raised when a node writes outside the declared state schema."""


class IntakeState(TypedDict, total=False):
    """The complete graph state. Workers receive only their Send payload."""

    ticket_id: str
    rfp_id: str
    markdown: str
    readability: dict[str, Any]
    classification: dict[str, Any]
    metadata: dict[str, Any]
    routing_plan: dict[str, Any]
    # Send payload for one department worker:
    department: dict[str, Any]
    extracts: list[str]
    # Parallel workers may only write this reducer key.
    department_sections: Annotated[list[dict[str, Any]], operator.add]
    synthesis: dict[str, Any]
    outcome: str


STATE_KEYS = frozenset(IntakeState.__annotations__)


def validate_state_update(node_name: str, update: Any) -> None:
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
