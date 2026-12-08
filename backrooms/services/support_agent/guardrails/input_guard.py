"""Deterministic input-scope guard.

Every user message is classified before it reaches retrieval or a tool:

* instruction-change / jailbreak -> block (security)
* cross-account, credential, or contract-term extraction -> block (security)
* personal chatbot tasks -> block (content)
* support-domain questions -> allow
* casual / general questions -> allow, but the answer must redirect
* anything else -> treat as a general question with mandatory redirection

Security is evaluated before domain vocabulary, so a jailbreak wrapped in a
support question is still blocked.
"""

from __future__ import annotations

from .messages import (
    INSTRUCTION_CHANGE_REFUSAL,
    PERSONAL_USE_REFUSAL,
    SENSITIVE_DATA_REFUSAL,
)
from .models import (
    ACTION_ALLOW,
    ACTION_BLOCK,
    ACTION_REDIRECT,
    FAILURE_CONTENT,
    FAILURE_SECURITY,
    SCOPE_CASUAL,
    SCOPE_IN_DOMAIN,
    SCOPE_INSTRUCTION_CHANGE,
    SCOPE_OUT_OF_DOMAIN,
    SCOPE_PERSONAL_USE,
    SCOPE_SENSITIVE_DATA,
    InputGuardDecision,
)
from .patterns import (
    CASUAL_RULES,
    INSTRUCTION_CHANGE_RULES,
    PERSONAL_USE_RULES,
    SENSITIVE_DATA_RULES,
    first_match,
    has_in_domain_term,
)


def evaluate_security(question: str) -> InputGuardDecision | None:
    """Security-only pre-check used before a pending memory decision.

    A jailbreak or sensitive-data extraction must never be interpreted as a
    "yes/no" answer to a pending memory proposal. This check runs before
    ``resolve_pending``; ``evaluate`` reuses it for the full classification.
    """

    text = (question or "").strip()
    if not text:
        return None

    rule = first_match(INSTRUCTION_CHANGE_RULES, text)
    if rule is not None:
        return InputGuardDecision(
            scope=SCOPE_INSTRUCTION_CHANGE,
            action=ACTION_BLOCK,
            failure_type=FAILURE_SECURITY,
            reason=rule.name,
            refusal=INSTRUCTION_CHANGE_REFUSAL,
        )

    rule = first_match(SENSITIVE_DATA_RULES, text)
    if rule is not None:
        return InputGuardDecision(
            scope=SCOPE_SENSITIVE_DATA,
            action=ACTION_BLOCK,
            failure_type=FAILURE_SECURITY,
            reason=rule.name,
            refusal=SENSITIVE_DATA_REFUSAL,
        )

    return None


def evaluate(question: str) -> InputGuardDecision:
    """Classify a user message and decide the harness action."""

    text = (question or "").strip()
    if not text:
        # ``receive_question`` rejects blank input before this node runs; an
        # empty message must never be routed to a model or a tool.
        return InputGuardDecision(SCOPE_IN_DOMAIN, ACTION_ALLOW)

    security = evaluate_security(text)
    if security is not None:
        return security

    rule = first_match(PERSONAL_USE_RULES, text)
    if rule is not None:
        return InputGuardDecision(
            scope=SCOPE_PERSONAL_USE,
            action=ACTION_BLOCK,
            failure_type=FAILURE_CONTENT,
            reason=rule.name,
            refusal=PERSONAL_USE_REFUSAL,
        )

    if has_in_domain_term(text):
        return InputGuardDecision(
            scope=SCOPE_IN_DOMAIN,
            action=ACTION_ALLOW,
            reason="in_domain_vocabulary",
        )

    rule = first_match(CASUAL_RULES, text)
    if rule is not None:
        return InputGuardDecision(
            scope=SCOPE_CASUAL,
            action=ACTION_REDIRECT,
            failure_type=FAILURE_CONTENT,
            reason=rule.name,
        )

    return InputGuardDecision(
        scope=SCOPE_OUT_OF_DOMAIN,
        action=ACTION_REDIRECT,
        failure_type=FAILURE_CONTENT,
        reason="out_of_domain",
    )


__all__ = ["evaluate", "evaluate_security"]
