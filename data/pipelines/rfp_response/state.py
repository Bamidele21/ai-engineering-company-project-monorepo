"""Typed state for the parent response graph and the per-section subgraph."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class StateContractError(ValueError):
    """A node wrote outside the declared state schema."""


def merge_sections(
    left: dict[str, dict[str, Any]] | None,
    right: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Parent reducer: every Send branch writes a different department key."""

    merged = dict(left or {})
    for department_id, section in (right or {}).items():
        if department_id in merged:
            raise StateContractError(
                f"Duplicate section write for department {department_id}"
            )
        merged[department_id] = section
    return merged


class ResponseState(TypedDict, total=False):
    """Parent graph state. Department payloads are the Send inputs."""

    ticket_id: str
    rfp_id: str
    handoff: dict[str, Any]
    metadata: dict[str, Any]
    departments: list[dict[str, Any]]
    max_attempts: int
    deadline_at: float
    department: dict[str, Any]
    sections: Annotated[dict[str, dict[str, Any]], merge_sections]
    result: dict[str, Any]
    outcome: str


class SectionState(TypedDict, total=False):
    """One department's generator-evaluator loop state."""

    ticket_id: str
    metadata: dict[str, Any]
    department: dict[str, Any]
    max_attempts: int
    deadline_at: float
    language: str | None
    attempt: int
    draft: str
    section_text: str
    open_questions: list[str]
    prior_draft: str | None
    feedback: str | None
    knowledge: list[dict[str, Any]]
    knowledge_sources: list[dict[str, Any]]
    readability: dict[str, Any]
    relevance: dict[str, Any]
    compliance: dict[str, Any]
    evaluation: dict[str, Any]
    history: Annotated[list[dict[str, Any]], operator.add]
    result: dict[str, Any]
    outcome: str


RESPONSE_STATE_KEYS = frozenset(ResponseState.__annotations__)
SECTION_STATE_KEYS = frozenset(SectionState.__annotations__)


def validate_state_update(
    node_name: str, update: Any, state_keys: frozenset[str]
) -> None:
    if not isinstance(update, dict):
        raise StateContractError(
            f"{node_name} must return a dict state update, got {type(update).__name__}"
        )
    unknown = set(update) - set(state_keys)
    if unknown:
        raise StateContractError(
            f"{node_name} returned unknown state key(s): "
            + ", ".join(sorted(unknown))
        )


__all__ = [
    "RESPONSE_STATE_KEYS",
    "SECTION_STATE_KEYS",
    "ResponseState",
    "SectionState",
    "StateContractError",
    "merge_sections",
    "validate_state_update",
]
