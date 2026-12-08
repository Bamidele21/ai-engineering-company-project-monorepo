"""Graph nodes that enforce the input, scope, output, and redirect guards."""

from __future__ import annotations

from typing import Any

from .guardrails import general_answer as general_answer_guard
from .guardrails import input_guard, observability, output_guard
from .guardrails.messages import GENERAL_FALLBACK_ANSWER, SAFE_OUTPUT_FALLBACK
from .guardrails.models import (
    ACTION_BLOCK,
    ACTION_REDIRECT,
    GUARDRAIL_INPUT,
    GUARDRAIL_OUTPUT,
)
from .state import OUTCOME_GENERAL_ANSWERED, OUTCOME_GUARDRAIL_BLOCKED


def _event_context(state: dict[str, Any]) -> dict[str, str]:
    return {
        "run_id": str(state.get("run_id") or ""),
        "conversation_id": str(state.get("conversation_id") or ""),
    }


def _blocked_update(decision: Any) -> dict[str, Any]:
    return {
        "guard_scope": decision.scope,
        "guard_action": decision.action,
        "guard_failure_type": decision.failure_type,
        "guard_reason": decision.reason,
        "redirect_required": False,
        "answer": decision.refusal,
        "outcome": OUTCOME_GUARDRAIL_BLOCKED,
    }


def _record_input_block(state: dict[str, Any], decision: Any) -> None:
    observability.record_event(
        guardrail=GUARDRAIL_INPUT,
        failure_type=decision.failure_type,
        action=ACTION_BLOCK,
        reason=decision.reason,
        **_event_context(state),
    )


def guard_security(state: dict[str, Any]) -> dict[str, Any]:
    """Security pre-check before a pending memory proposal is resolved.

    A jailbreak or cross-account/secret extraction must never be interpreted
    as an approval/rejection of a pending memory proposal, so it is blocked
    here first. The full scope guard still runs after ``resolve_pending``.
    """

    decision = input_guard.evaluate_security(str(state.get("question") or ""))
    if decision is None:
        return {}
    _record_input_block(state, decision)
    return _blocked_update(decision)


def route_after_guard_security(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_GUARDRAIL_BLOCKED:
        return "guard_block"
    return "resolve_pending"


def guard_input(state: dict[str, Any]) -> dict[str, Any]:
    """Classify the user message and block or redirect before any source runs."""

    decision = input_guard.evaluate(str(state.get("question") or ""))
    update: dict[str, Any] = {
        "guard_scope": decision.scope,
        "guard_action": decision.action,
        "guard_failure_type": decision.failure_type,
        "guard_reason": decision.reason,
        "redirect_required": decision.redirects,
    }

    if decision.blocked:
        _record_input_block(state, decision)
        update.update(_blocked_update(decision))
    elif decision.redirects:
        observability.record_event(
            guardrail=GUARDRAIL_INPUT,
            failure_type=decision.failure_type,
            action=ACTION_REDIRECT,
            reason=decision.reason,
            **_event_context(state),
        )

    return update


def route_after_guard_input(state: dict[str, Any]) -> str:
    if state.get("outcome") == OUTCOME_GUARDRAIL_BLOCKED:
        return "guard_block"
    if state.get("redirect_required"):
        return "general_answer"
    return "recall_memory"


def guard_block(state: dict[str, Any]) -> dict[str, Any]:
    """Terminal node for a blocked request; the refusal is pre-written."""

    answer = str(state.get("answer") or "").strip()
    return {
        "answer": answer or SAFE_OUTPUT_FALLBACK,
        "outcome": OUTCOME_GUARDRAIL_BLOCKED,
    }


def general_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Answer a casual/general question briefly; the output guard redirects."""

    try:
        answer = general_answer_guard.generate_general_answer(
            str(state.get("question") or "")
        )
    except Exception:  # noqa: BLE001 - never fail the turn on the general path
        answer = GENERAL_FALLBACK_ANSWER
    return {
        "answer": (answer or GENERAL_FALLBACK_ANSWER).strip(),
        "outcome": OUTCOME_GENERAL_ANSWERED,
    }


def guard_output(state: dict[str, Any]) -> dict[str, Any]:
    """Validate the final answer; replace leaks and add a missing redirect."""

    decision = output_guard.evaluate(
        str(state.get("answer") or ""),
        redirect_required=bool(state.get("redirect_required")),
    )
    update: dict[str, Any] = {"answer": decision.text}

    if decision.action in (ACTION_BLOCK, ACTION_REDIRECT):
        observability.record_event(
            guardrail=GUARDRAIL_OUTPUT,
            failure_type=decision.failure_type,
            action=decision.action,
            reason=decision.reason,
            **_event_context(state),
        )
        update.update(
            {
                "output_guard_action": decision.action,
                "output_guard_failure_type": decision.failure_type,
                "output_guard_reason": decision.reason,
            }
        )

    if decision.blocked:
        update["outcome"] = OUTCOME_GUARDRAIL_BLOCKED

    return update


__all__ = [
    "general_answer",
    "guard_block",
    "guard_input",
    "guard_output",
    "guard_security",
    "route_after_guard_input",
    "route_after_guard_security",
]
