"""Pure tests for approval decision validation and iteration policy."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_approval.decisions import (
    ACTION_APPROVE,
    ACTION_REJECT,
    ACTION_REQUEST_CHANGES,
    STEP_APPROVED,
    STEP_ESCALATE,
    STEP_REVISE,
    DecisionError,
    next_step,
    normalize_decision,
)


def test_approve_needs_no_feedback() -> None:
    decision = normalize_decision({"action": "approve", "approver": "Javier Almeida"})
    assert decision["action"] == ACTION_APPROVE
    assert decision["feedback"] == ""
    assert decision["approver"] == "Javier Almeida"


def test_request_changes_requires_concrete_feedback() -> None:
    with pytest.raises(DecisionError):
        normalize_decision({"action": "request_changes", "feedback": ""})
    decision = normalize_decision(
        {"action": "request_changes", "feedback": "  Add the 24h SLA  "}
    )
    assert decision["action"] == ACTION_REQUEST_CHANGES
    assert decision["feedback"] == "Add the 24h SLA"


def test_reject_requires_feedback_and_normalizes_actor() -> None:
    with pytest.raises(DecisionError):
        normalize_decision({"action": "reject", "feedback": "x"})
    decision = normalize_decision(
        {
            "action": "reject",
            "feedback": "Currency is wrong for this client.",
            "actor": {
                "name": "Elena Vargas",
                "user_id": 7,
                "email": "elena@nexova.test",
            },
        }
    )
    assert decision["approver"] == "Elena Vargas"
    assert decision["approver_user_id"] == "7"
    assert decision["approver_email"] == "elena@nexova.test"


def test_invalid_action_is_rejected() -> None:
    with pytest.raises(DecisionError):
        normalize_decision({"action": "approve_with_changes"})
    with pytest.raises(DecisionError):
        normalize_decision("approve")


def test_feedback_is_capped() -> None:
    decision = normalize_decision(
        {"action": "reject", "feedback": "x" * 5_000}
    )
    assert len(decision["feedback"]) <= 2_000


def test_next_step_boundary_at_the_revision_cap() -> None:
    assert next_step(ACTION_APPROVE, revision_round=0, max_iterations=3) == STEP_APPROVED
    assert next_step(ACTION_REJECT, revision_round=0, max_iterations=3) == STEP_REVISE
    assert next_step(ACTION_REQUEST_CHANGES, revision_round=2, max_iterations=3) == STEP_REVISE
    assert next_step(ACTION_REJECT, revision_round=3, max_iterations=3) == STEP_ESCALATE
    assert next_step(ACTION_REQUEST_CHANGES, revision_round=4, max_iterations=3) == STEP_ESCALATE


def test_next_step_rejects_unknown_action() -> None:
    with pytest.raises(DecisionError):
        next_step("maybe", revision_round=1, max_iterations=3)
