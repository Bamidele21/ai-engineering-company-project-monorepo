"""Validation and routing for a human approval decision.

The API validates the authenticated approver and persisted task; the graph
validates the resume value again before acting on it. Both use this module so
the accepted shape cannot drift between transport and graph.
"""

from __future__ import annotations

from typing import Any

from data.pipelines.rfp_approval import settings

ACTION_APPROVE = "approve"
ACTION_REJECT = "reject"
ACTION_REQUEST_CHANGES = "request_changes"

ACTIONS: tuple[str, ...] = (ACTION_APPROVE, ACTION_REJECT, ACTION_REQUEST_CHANGES)
FEEDBACK_ACTIONS = frozenset({ACTION_REJECT, ACTION_REQUEST_CHANGES})

STEP_APPROVED = "approved"
STEP_REVISE = "revise"
STEP_ESCALATE = "escalate"


class DecisionError(ValueError):
    """The human decision is not a valid approval response."""


def normalize_decision(raw: Any) -> dict[str, Any]:
    """Validate and normalize ``approve`` / ``reject`` / ``request_changes``."""

    if not isinstance(raw, dict):
        raise DecisionError("The approval decision must be an object")
    action = str(raw.get("action") or "").strip().lower()
    if action not in ACTIONS:
        raise DecisionError(
            "action must be one of: " + ", ".join(ACTIONS)
        )

    feedback = " ".join(str(raw.get("feedback") or "").split()).strip()
    if action in FEEDBACK_ACTIONS:
        minimum = settings.min_feedback_chars()
        if len(feedback) < minimum:
            raise DecisionError(
                f"{action} requires concrete feedback of at least {minimum} characters"
            )
    feedback = feedback[: settings.max_feedback_chars()]

    actor = raw.get("actor") if isinstance(raw.get("actor"), dict) else {}
    return {
        "action": action,
        "feedback": feedback,
        "approver": str(raw.get("approver") or actor.get("name") or "").strip()[:200],
        "approver_user_id": str(
            raw.get("approver_user_id") or actor.get("user_id") or ""
        ).strip()[:100],
        "approver_email": str(
            raw.get("approver_email") or actor.get("email") or ""
        ).strip()[:320],
        "decided_at": str(raw.get("decided_at") or "").strip()[:64],
        "arbiter": bool(raw.get("arbiter", False)),
    }


def next_step(action: str, revision_round: int, max_iterations: int) -> str:
    """Return ``approved``, ``revise`` (another generation round) or ``escalate``.

    ``revision_round`` is the number of revisions already completed; the initial
    Part 2 draft is round 0. Reject and request-changes both regenerate.
    """

    if action == ACTION_APPROVE:
        return STEP_APPROVED
    if action not in FEEDBACK_ACTIONS:
        raise DecisionError(f"Unsupported approval action: {action}")
    round_number = max(0, int(revision_round))
    cap = max(1, int(max_iterations))
    return STEP_REVISE if round_number < cap else STEP_ESCALATE


def decision_label(action: str) -> str:
    return {
        ACTION_APPROVE: "Approved",
        ACTION_REJECT: "Rejected",
        ACTION_REQUEST_CHANGES: "Changes requested",
    }.get(action, action.replace("_", " ").title())


__all__ = [
    "ACTION_APPROVE",
    "ACTION_REJECT",
    "ACTION_REQUEST_CHANGES",
    "ACTIONS",
    "DecisionError",
    "FEEDBACK_ACTIONS",
    "STEP_APPROVED",
    "STEP_ESCALATE",
    "STEP_REVISE",
    "decision_label",
    "next_step",
    "normalize_decision",
]
