"""Status vocabulary for RFP intake tickets (Milestone 9, Part 1)."""

from __future__ import annotations

ANALYZING = "analyzing"
DISCARDED = "discarded"
INTAKE_COMPLETE = "intake_complete"
FAILED = "failed"

# ``failed`` is an operational escalation status, not a business outcome. It is
# documented in docs/rfp-intake/design.md; Part 1 never writes later-part
# statuses such as ``waiting_for_approval``.
ALL_STATUSES: tuple[str, ...] = (ANALYZING, DISCARDED, INTAKE_COMPLETE, FAILED)
TERMINAL_STATUSES = frozenset({DISCARDED, INTAKE_COMPLETE, FAILED})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    ANALYZING: frozenset({DISCARDED, INTAKE_COMPLETE, FAILED}),
    DISCARDED: frozenset({ANALYZING}),
    FAILED: frozenset({ANALYZING}),
    INTAKE_COMPLETE: frozenset(),
}


class InvalidStatusTransition(ValueError):
    """Raised when code attempts a status change the lifecycle forbids."""


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())
