"""Status vocabulary for RFP tickets (Milestone 9, Parts 1 and 2)."""

from __future__ import annotations

ANALYZING = "analyzing"
DISCARDED = "discarded"
INTAKE_COMPLETE = "intake_complete"
DRAFTING = "drafting"
UNDER_EVALUATION = "under_evaluation"
NEEDS_HUMAN_REVIEW = "needs_human_review"
FAILED = "failed"

# ``failed`` is an operational escalation status, not a business outcome. It is
# documented in docs/rfp-intake/design.md and docs/rfp-response/design.md.
ALL_STATUSES: tuple[str, ...] = (
    ANALYZING,
    DISCARDED,
    INTAKE_COMPLETE,
    DRAFTING,
    UNDER_EVALUATION,
    NEEDS_HUMAN_REVIEW,
    FAILED,
)

# ``under_evaluation`` can mean "the evaluator loop is running" or "Part 2
# finished and every section passed". A persisted response run/handoff
# disambiguates the two; ticket status alone is not enough.
TERMINAL_STATUSES = frozenset(
    {DISCARDED, INTAKE_COMPLETE, UNDER_EVALUATION, NEEDS_HUMAN_REVIEW, FAILED}
)
RESPONSE_ACTIVE_STATUSES = frozenset({DRAFTING, UNDER_EVALUATION})

# Part 2 run states (stored on rfp_response_runs).
RESPONSE_QUEUED = "queued"
RESPONSE_RUNNING = "running"
RESPONSE_SUCCEEDED = "succeeded"
RESPONSE_NEEDS_REVIEW = "needs_review"
RESPONSE_FAILED = "failed"

ALL_RESPONSE_STATES: tuple[str, ...] = (
    RESPONSE_QUEUED,
    RESPONSE_RUNNING,
    RESPONSE_SUCCEEDED,
    RESPONSE_NEEDS_REVIEW,
    RESPONSE_FAILED,
)
ACTIVE_RESPONSE_RUN_STATES = frozenset({RESPONSE_QUEUED, RESPONSE_RUNNING})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    ANALYZING: frozenset({DISCARDED, INTAKE_COMPLETE, FAILED}),
    DISCARDED: frozenset({ANALYZING}),
    # ``failed -> drafting`` is only legal when a valid intake handoff exists;
    # the service layer enforces that business condition.
    FAILED: frozenset({ANALYZING, DRAFTING}),
    INTAKE_COMPLETE: frozenset({DRAFTING}),
    DRAFTING: frozenset({UNDER_EVALUATION, NEEDS_HUMAN_REVIEW, FAILED}),
    UNDER_EVALUATION: frozenset({DRAFTING, NEEDS_HUMAN_REVIEW, FAILED}),
    # A business result is never downgraded to failed by a late operational
    # error; a re-run transitions to ``drafting`` first.
    NEEDS_HUMAN_REVIEW: frozenset({DRAFTING}),
}


class InvalidStatusTransition(ValueError):
    """Raised when code attempts a status change the lifecycle forbids."""


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())
