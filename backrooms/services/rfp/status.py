"""Status vocabulary for RFP tickets (Milestone 9, Parts 1–3)."""

from __future__ import annotations

ANALYZING = "analyzing"
DISCARDED = "discarded"
INTAKE_COMPLETE = "intake_complete"
DRAFTING = "drafting"
UNDER_EVALUATION = "under_evaluation"
NEEDS_HUMAN_REVIEW = "needs_human_review"
WAITING_FOR_APPROVAL = "waiting_for_approval"
DONE = "done"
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
    WAITING_FOR_APPROVAL,
    DONE,
    FAILED,
)

# ``under_evaluation`` can mean "the evaluator loop is running" or "Part 2
# finished and every section passed". A persisted response run/handoff
# disambiguates the two; ticket status alone is not enough.
TERMINAL_STATUSES = frozenset(
    {DISCARDED, INTAKE_COMPLETE, UNDER_EVALUATION, NEEDS_HUMAN_REVIEW, DONE, FAILED}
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

# Part 3 approval run states (stored on rfp_approval_runs).
APPROVAL_QUEUED = "queued"
APPROVAL_RUNNING = "running"
APPROVAL_AWAITING = "awaiting_approval"
APPROVAL_RESUMING = "resuming"
APPROVAL_SUCCEEDED = "succeeded"
APPROVAL_NEEDS_REVIEW = "needs_review"
APPROVAL_FAILED = "failed"

ALL_APPROVAL_STATES: tuple[str, ...] = (
    APPROVAL_QUEUED,
    APPROVAL_RUNNING,
    APPROVAL_AWAITING,
    APPROVAL_RESUMING,
    APPROVAL_SUCCEEDED,
    APPROVAL_NEEDS_REVIEW,
    APPROVAL_FAILED,
)
ACTIVE_APPROVAL_RUN_STATES = frozenset(
    {APPROVAL_QUEUED, APPROVAL_RUNNING, APPROVAL_AWAITING, APPROVAL_RESUMING}
)
APPROVAL_PENDING_STATES = frozenset({APPROVAL_QUEUED, APPROVAL_RUNNING, APPROVAL_AWAITING})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    ANALYZING: frozenset({DISCARDED, INTAKE_COMPLETE, FAILED}),
    DISCARDED: frozenset({ANALYZING}),
    # ``failed -> drafting`` is only legal when a valid intake handoff exists;
    # the service layer enforces that business condition.
    FAILED: frozenset({ANALYZING, DRAFTING, WAITING_FOR_APPROVAL}),
    INTAKE_COMPLETE: frozenset({DRAFTING}),
    DRAFTING: frozenset({UNDER_EVALUATION, NEEDS_HUMAN_REVIEW, FAILED}),
    UNDER_EVALUATION: frozenset({DRAFTING, NEEDS_HUMAN_REVIEW, WAITING_FOR_APPROVAL, FAILED}),
    # A business result is never downgraded to failed by a late operational
    # error; a re-run transitions to ``drafting`` first. Part 3 may start
    # approvals from either Part 2 completion state.
    NEEDS_HUMAN_REVIEW: frozenset({DRAFTING, WAITING_FOR_APPROVAL}),
    WAITING_FOR_APPROVAL: frozenset({DONE, NEEDS_HUMAN_REVIEW, FAILED}),
    DONE: frozenset(),
}


class InvalidStatusTransition(ValueError):
    """Raised when code attempts a status change the lifecycle forbids."""


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())
