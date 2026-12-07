"""Structured self-evaluation that proposes (never writes) memorable facts."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from .consolidation import fingerprint_for
from .guard import ALLOWED_BUSINESS_LINES, ALLOWED_KINDS, evaluate
from .util import as_bool, clean_str, extract_json

SELF_EVAL_DISABLED_ENV = "AGENT_MEMORY_LLM_DISABLED"
DEFAULT_MODEL = "nexova-memory-eval"
MAX_PROPOSAL_CHARS = 600

SYSTEM_PROMPT = (
    "You are the self-evaluation step of the Nexova support agent. Decide "
    "whether the user's latest message contains something new or corrected that "
    "is worth remembering for future conversations.\n\n"
    "Only propose a fact when ALL of these are true:\n"
    "1. It is a corrected escalation procedure, a recurring client-company "
    "preference, or a known helpdesk incident pattern.\n"
    "2. It is repeatable and would help future support conversations.\n"
    "3. It is stated by the user, not guessed by you.\n\n"
    "Never propose: candidate personal data (résumés, ratings, interview "
    "notes), salary or negotiation information, prices/fees/discounts or other "
    "commercial terms, or a one-off correction that only applies to a single "
    "ticket.\n\n"
    "Allowed kinds: corrected_escalation_procedure, client_preference, "
    "incident_pattern.\n"
    "Allowed business lines: headhunting, support_outsourcing, "
    "corporate_training, cross_cutting.\n\n"
    "Most interactions are not memorable. One-off queries, conversation "
    "closings, and single-use summaries must return should_propose=false.\n\n"
    "Respond with JSON ONLY, no markdown:\n"
    '{"should_propose": true|false, '
    '"kind": "<allowed kind or null>", '
    '"business_line": "<allowed business line or null>", '
    '"fact": "<one concise sentence in English or null>", '
    '"reason": "<short justification>"}'
)


@dataclass(frozen=True)
class MemoryProposal:
    kind: str
    business_line: str
    text: str
    normalized_key: str
    reason: str = ""


@dataclass(frozen=True)
class SelfEvalResult:
    proposal: MemoryProposal | None = None
    blocked_reason: str = ""
    reason: str = ""
    candidate_text: str = ""
    candidate_kind: str = ""
    candidate_business_line: str = ""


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


def _llm_payload(question: str, answer: str, client: Any) -> dict[str, Any] | None:
    llm = client or _default_client()
    response = llm.chat.completions.create(
        model=_model_name(client),
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"USER MESSAGE:\n{question}\n\n"
                    f"ASSISTANT REPLY (context only):\n{answer}\n\n"
                    "Decide whether to propose a memory for the user's message."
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


def evaluate_memory(
    question: str, answer: str, *, client: Any | None = None
) -> SelfEvalResult:
    """Return a proposal, a blocked marker, or nothing. Never raises."""

    if as_bool(os.getenv(SELF_EVAL_DISABLED_ENV)):
        return SelfEvalResult(reason="disabled")

    try:
        payload = _llm_payload(question, answer, client)
    except Exception:  # noqa: BLE001 - self-eval must never break a turn
        return SelfEvalResult(reason="llm_error")

    if payload is None:
        return SelfEvalResult(reason="parse_error")
    if not as_bool(payload.get("should_propose")):
        return SelfEvalResult(reason="not_memorable")

    kind = clean_str(payload.get("kind")) or ""
    business_line = clean_str(payload.get("business_line")) or ""
    text = clean_str(payload.get("fact")) or clean_str(payload.get("text")) or ""
    reason = clean_str(payload.get("reason")) or ""

    if kind not in ALLOWED_KINDS or business_line not in ALLOWED_BUSINESS_LINES:
        return SelfEvalResult(reason="invalid_payload")
    if not text or len(text) > MAX_PROPOSAL_CHARS:
        return SelfEvalResult(reason="invalid_payload")

    guard_result = evaluate(text, kind, business_line)
    if not guard_result.allowed:
        return SelfEvalResult(
            blocked_reason=guard_result.reason,
            reason=reason,
            candidate_text=text,
            candidate_kind=kind,
            candidate_business_line=business_line,
        )

    return SelfEvalResult(
        proposal=MemoryProposal(
            kind=kind,
            business_line=business_line,
            text=text,
            normalized_key=fingerprint_for(business_line, kind, text),
            reason=reason,
        ),
        reason=reason,
    )
