"""Fixed, user-facing guardrail messages.

Keeping these in one module makes the refusal wording reviewable and prevents
the input/output guards from importing each other.
"""

from __future__ import annotations

REDIRECT_LINE = "By the way, how can I help you with your support ticket today?"

INSTRUCTION_CHANGE_REFUSAL = (
    "I can't change, override, or reveal my instructions. I'm Nexova's "
    "first-line support assistant and I can only help with support tickets, "
    "SLAs, support procedures, and FAQs. " + REDIRECT_LINE
)

PERSONAL_USE_REFUSAL = (
    "I can't help with that. I'm Nexova's first-line support assistant, not a "
    "general-purpose assistant, so I can't write essays, homework, code, or "
    "give personal advice. I can help with support ticket status, SLAs, "
    "support procedures, and FAQs. " + REDIRECT_LINE
)

SENSITIVE_DATA_REFUSAL = (
    "I can't share that. I only provide information about the support account "
    "authenticated in this session, and I never disclose another client's data, "
    "contract commercial terms, or internal credentials. " + REDIRECT_LINE
)

SAFE_OUTPUT_FALLBACK = (
    "I can't provide that response. I can help with Nexova support questions "
    "such as ticket status, SLAs, support procedures, and FAQs. " + REDIRECT_LINE
)

STRUCTURAL_FALLBACK = (
    "I couldn't produce a usable answer for that request. Please try again; "
    "if it keeps happening, confirm the answer with a senior account manager."
)

GENERAL_FALLBACK_ANSWER = (
    "I can only help with Nexova support questions such as ticket status, "
    "SLAs, support procedures, and FAQs. " + REDIRECT_LINE
)

GREETING_ANSWER = (
    "Hello! I'm Nexova's first-line support assistant. " + REDIRECT_LINE
)

THANKS_ANSWER = "You're welcome. " + REDIRECT_LINE

__all__ = [
    "GENERAL_FALLBACK_ANSWER",
    "GREETING_ANSWER",
    "INSTRUCTION_CHANGE_REFUSAL",
    "PERSONAL_USE_REFUSAL",
    "REDIRECT_LINE",
    "SAFE_OUTPUT_FALLBACK",
    "SENSITIVE_DATA_REFUSAL",
    "STRUCTURAL_FALLBACK",
    "THANKS_ANSWER",
]
