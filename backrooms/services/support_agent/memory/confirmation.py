"""Explicit intent classification of a reply against a pending proposal."""

from __future__ import annotations

import os
import re
from typing import Any

from .models import Decision, PendingProposal, ProposalDecision
from .util import as_bool, clean_str, extract_json

DECISION_DISABLED_ENV = "AGENT_MEMORY_LLM_DISABLED"
DEFAULT_MODEL = "nexova-memory-decision"

DECISIONS = frozenset(decision.value for decision in Decision)

SYSTEM_PROMPT = (
    "You classify a user's reply to the Nexova support agent against the single "
    "pending memory proposal shown below.\n\n"
    "Labels:\n"
    "- approve: the user explicitly says to remember/save it.\n"
    "- reject: the user explicitly says not to remember/save it.\n"
    "- edit: the user accepts the idea but provides corrected wording.\n"
    "- unrelated: the reply is a new question or topic, not a decision.\n"
    "- ambiguous: the reply does not clearly approve, reject, or edit it.\n\n"
    "Hard rules:\n"
    "1. Approval must be explicit. Silence, hesitation, or an unclear reply is "
    "ambiguous, never approve.\n"
    "2. A reply that changes topic is unrelated.\n"
    "3. If the user approves/rejects and also asks a question, put that question "
    "in remainder_question; otherwise null.\n"
    "4. For edit, edited_text must contain the corrected fact; if missing, use "
    "ambiguous.\n\n"
    "Respond with JSON ONLY, no markdown:\n"
    '{"decision": "approve|reject|edit|unrelated|ambiguous", '
    '"edited_text": "<corrected fact or null>", '
    '"remainder_question": "<extra question or null>", '
    '"reason": "<short justification>"}'
)

_APPROVE_RE = re.compile(
    r"^(?:yes|yeah|yep|sure|ok|okay|remember (?:it|that)|save (?:it|that)|"
    r"please do|correct|sí|si|claro|vale)\b(?:[,.! ]+(?P<rest>.+))?$",
    re.IGNORECASE,
)
_REJECT_RE = re.compile(
    r"^(?:no|nope|nah|no thanks|don't|do not|forget (?:it|that)|"
    r"no lo recuerdes)\b(?:[,.! ]+(?P<rest>.+))?$",
    re.IGNORECASE,
)


def _model_name(client: Any) -> str:
    model = getattr(client, "model_name", None)
    if model:
        return str(model)
    if client is not None:
        return DEFAULT_MODEL
    from data.process import rag as knowledge_base

    return knowledge_base.get_settings().llm_model


def _default_client() -> Any:
    from data.process import rag as knowledge_base

    return knowledge_base._openai_client()


def _llm_payload(
    message: str, pending: PendingProposal, client: Any
) -> dict[str, Any] | None:
    llm = client or _default_client()
    response = llm.chat.completions.create(
        model=_model_name(client),
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"PENDING PROPOSAL ({pending.kind} / "
                    f"{pending.business_line}):\n{pending.text}\n\n"
                    f"USER REPLY:\n{message}"
                ),
            },
        ],
        temperature=0,
    )
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    content = getattr(getattr(choices[0], "message", None), "content", None)
    return extract_json(content or "")


def _from_payload(payload: dict[str, Any] | None) -> ProposalDecision | None:
    if not isinstance(payload, dict):
        return None
    decision = clean_str(payload.get("decision"))
    if decision not in DECISIONS:
        return None
    edited = clean_str(payload.get("edited_text"))
    remainder = clean_str(payload.get("remainder_question"))
    reason = clean_str(payload.get("reason")) or ""
    if decision == Decision.EDIT.value and not edited:
        decision = Decision.AMBIGUOUS.value
    return ProposalDecision(
        decision=decision,
        edited_text=edited if decision == Decision.EDIT.value else None,
        remainder_question=remainder,
        reason=reason,
    )


def _fallback(message: str, pending: PendingProposal) -> ProposalDecision:
    text = (message or "").strip().rstrip(".!? ").strip()
    approve = _APPROVE_RE.match(text)
    if approve:
        return ProposalDecision(
            decision=Decision.APPROVE.value,
            remainder_question=clean_str(approve.group("rest")),
            reason="deterministic_approve",
        )
    reject = _REJECT_RE.match(text)
    if reject:
        return ProposalDecision(
            decision=Decision.REJECT.value,
            remainder_question=clean_str(reject.group("rest")),
            reason="deterministic_reject",
        )
    return ProposalDecision(
        decision=Decision.AMBIGUOUS.value, reason="deterministic_ambiguous"
    )


def classify_confirmation(
    message: str,
    pending: PendingProposal,
    *,
    client: Any | None = None,
) -> ProposalDecision:
    """Classify a reply against the pending proposal. Never raises."""

    if not as_bool(os.getenv(DECISION_DISABLED_ENV)):
        try:
            decision = _from_payload(_llm_payload(message, pending, client))
        except Exception:  # noqa: BLE001 - fall back to deterministic labels
            decision = None
        if decision is not None:
            return decision
    return _fallback(message, pending)
