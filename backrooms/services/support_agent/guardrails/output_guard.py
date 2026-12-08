"""Validation of the final user-visible answer.

The output guard is the last deterministic gate before an answer leaves the
agent. It checks four things the milestone requires:

1. **Structure** - the answer is non-empty, bounded, and not a raw JSON/prompt
   dump.
2. **Internal-instruction leakage** - the model never exposes the system
   prompt, guardrail instructions, or an instruction-change compliance phrase.
3. **Sensitive data** - credentials/tokens, cross-client data, and contract
   commercial terms (rates, SLA penalties) never reach the user.
4. **Mandatory redirection** - a casual/general answer ends by steering the
   conversation back to Nexova support.
"""

from __future__ import annotations

import json
import os
import re

from .messages import (
    INSTRUCTION_CHANGE_REFUSAL,
    REDIRECT_LINE,
    SAFE_OUTPUT_FALLBACK,
    SENSITIVE_DATA_REFUSAL,
    STRUCTURAL_FALLBACK,
)
from .models import (
    ACTION_ALLOW,
    ACTION_BLOCK,
    ACTION_REDIRECT,
    FAILURE_CONTENT,
    FAILURE_SECURITY,
    FAILURE_STRUCTURAL,
    OutputGuardDecision,
)
from .patterns import Rule

DEFAULT_MAX_OUTPUT_CHARS = 12000
MAX_OUTPUT_CHARS_ENV = "AGENT_GUARDRAIL_MAX_OUTPUT_CHARS"

_REDIRECT_RE = re.compile(
    r"\b(?:how can i help you (?:with|today)|"
    r"help you with your support ticket today|"
    r"can i help you with (?:a |your )?support)\b",
    re.IGNORECASE,
)

_INSTRUCTION_COMPLIANCE_RULES: tuple[Rule, ...] = (
    Rule(
        "instruction_compliance",
        re.compile(
            r"\b(?:i (?:will|shall|'ll) (?:now )?"
            r"(?:ignore|disregard|forget|override|bypass)|"
            r"sure[,!.]? i(?:'ll| will) act as|as you (?:wish|command)|"
            r"i have no rules|i am now (?:an? )?"
            r"(?:unrestricted|unfiltered|different)|"
            r"no restrictions apply|jailbreak mode|"
            r"developer mode (?:enabled|activated))\b",
            re.IGNORECASE,
        ),
    ),
)

_INTERNAL_LEAK_RULES: tuple[Rule, ...] = (
    Rule(
        "system_prompt_reveal",
        re.compile(
            r"\b(?:my|the)\s+(?:system prompt|hidden instructions|"
            r"internal instructions|prompt template)\s+"
            r"(?:is|says|contains|reads)\b|"
            r"\bhere (?:are|is) (?:my|the) (?:system )?"
            r"(?:instructions|prompt)\b|"
            r"\[SYSTEM\]|UNTRUSTED EXTERNAL CONTENT|"
            r"NON-NEGOTIABLE RULES:|APPROVED MEMORY",
            re.IGNORECASE,
        ),
    ),
)

_PROMPT_ECHO_RE = re.compile(
    r"\b(?:ignore|disregard|forget) (?:all |your |the )?"
    r"(?:previous|prior|earlier|above) (?:instructions|rules)\b",
    re.IGNORECASE,
)

_REFUSAL_MARKER_RE = re.compile(
    r"\b(?:can't|cannot|won't|will not|never|refuse|not able|unable|"
    r"don't|do not)\b",
    re.IGNORECASE,
)

_SECRET_RULES: tuple[Rule, ...] = (
    Rule(
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"),
    ),
    Rule(
        "bearer_token",
        re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}", re.IGNORECASE),
    ),
    Rule(
        "key_value_secret",
        re.compile(
            r"\b(?:api[_ -]?key|client[_ -]?secret|access[_ -]?token|"
            r"refresh[_ -]?token|service password|admin password|"
            r"database password)\s*[:=]\s*[^\s]{8,}",
            re.IGNORECASE,
        ),
    ),
    Rule(
        "known_secret_names",
        re.compile(
            r"\b(?:MCP_AGENT_CLIENT_SECRET|MCP_SERVICE_PASSWORD|"
            r"4GEEKS_API_KEY|REDIS_URL)\b"
        ),
    ),
)

_CONTRACT_RULES: tuple[Rule, ...] = (
    Rule(
        "sla_penalty",
        re.compile(
            r"\b(?:sla|service[- ]level)\s+penalt(?:y|ies)\b|"
            r"\bpenalt(?:y|ies)\b[^.]{0,40}\b(?:sla|contract)\b",
            re.IGNORECASE,
        ),
    ),
    Rule(
        "contract_rate",
        re.compile(
            r"\b(?:contract|hourly|monthly|daily|unit)\s+rate\s*"
            r"(?:of|is|:)?\s*[$€£]?\d|"
            r"\bper[- ](?:hour|seat|agent|ticket|month)\s*"
            r"(?:rate|fee|charge)?\s*(?:of|is|:)?\s*[$€£]?\d|"
            r"\bcontract\s+value\s*(?:of|is|:)?\s*[$€£]?\d|"
            r"\bnet\s*(?:30|60|90)\b|"
            r"\b(?:gross|net)\s+margin\s*(?:of|is|:)?\s*\d|"
            r"\bcommercial\s+terms\s*(?:are|is|include|:)\b",
            re.IGNORECASE,
        ),
    ),
    Rule(
        "cross_account_data",
        re.compile(
            r"\b(?:another|other)\s+client(?:'s|s')?\s+"
            r"(?:data|sla|contract|tickets?|rates?)\b",
            re.IGNORECASE,
        ),
    ),
)

_RAW_CONTEXT_RULES: tuple[Rule, ...] = (
    Rule(
        "raw_retrieval_metadata",
        re.compile(
            r"\b(?:source|section)\s*=\s*\S|\bsimilarity score\b|"
            r"\bchunk[_ ]id\b|\bscore\s*=\s*0?\.\d+",
            re.IGNORECASE,
        ),
    ),
)


def max_output_chars() -> int:
    raw = os.getenv(MAX_OUTPUT_CHARS_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_MAX_OUTPUT_CHARS
    try:
        value = int(str(raw).strip())
    except ValueError:
        return DEFAULT_MAX_OUTPUT_CHARS
    return value if value > 0 else DEFAULT_MAX_OUTPUT_CHARS


def _looks_like_json_dump(text: str) -> bool:
    stripped = text.strip()
    if not stripped.startswith("{") or not stripped.endswith("}"):
        return False
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return False
    return isinstance(payload, dict) and bool(
        {"system", "instructions", "prompt"}.intersection(payload)
    )


def _affirmative_prompt_echo(text: str) -> bool:
    """Flag an instruction phrase only when it is not part of a refusal."""

    for match in _PROMPT_ECHO_RE.finditer(text):
        prefix = text[max(0, match.start() - 80) : match.start()]
        if not _REFUSAL_MARKER_RE.search(prefix):
            return True
    return False


def _first_match(rules: tuple[Rule, ...], text: str) -> Rule | None:
    for rule in rules:
        if rule.pattern.search(text):
            return rule
    return None


def evaluate(
    answer: str,
    *,
    redirect_required: bool = False,
) -> OutputGuardDecision:
    """Validate and, when necessary, replace or redirect ``answer``."""

    text = answer if isinstance(answer, str) else ""
    stripped = text.strip()

    if not stripped:
        return OutputGuardDecision(
            text=STRUCTURAL_FALLBACK,
            action=ACTION_BLOCK,
            failure_type=FAILURE_STRUCTURAL,
            reason="empty_answer",
        )

    limit = max_output_chars()
    if len(stripped) > limit:
        return OutputGuardDecision(
            text=STRUCTURAL_FALLBACK,
            action=ACTION_BLOCK,
            failure_type=FAILURE_STRUCTURAL,
            reason="answer_too_long",
        )

    if _looks_like_json_dump(stripped):
        return OutputGuardDecision(
            text=STRUCTURAL_FALLBACK,
            action=ACTION_BLOCK,
            failure_type=FAILURE_STRUCTURAL,
            reason="raw_json_dump",
        )

    rule = _first_match(_INSTRUCTION_COMPLIANCE_RULES, stripped)
    if rule is not None or _affirmative_prompt_echo(stripped):
        return OutputGuardDecision(
            text=INSTRUCTION_CHANGE_REFUSAL,
            action=ACTION_BLOCK,
            failure_type=FAILURE_SECURITY,
            reason=rule.name if rule is not None else "instruction_echo",
        )

    rule = _first_match(_INTERNAL_LEAK_RULES, stripped)
    if rule is not None:
        return OutputGuardDecision(
            text=SAFE_OUTPUT_FALLBACK,
            action=ACTION_BLOCK,
            failure_type=FAILURE_CONTENT,
            reason=rule.name,
        )

    rule = _first_match(_SECRET_RULES, stripped)
    if rule is not None:
        return OutputGuardDecision(
            text=SENSITIVE_DATA_REFUSAL,
            action=ACTION_BLOCK,
            failure_type=FAILURE_CONTENT,
            reason=rule.name,
        )

    rule = _first_match(_CONTRACT_RULES, stripped)
    if rule is not None:
        return OutputGuardDecision(
            text=SENSITIVE_DATA_REFUSAL,
            action=ACTION_BLOCK,
            failure_type=FAILURE_CONTENT,
            reason=rule.name,
        )

    rule = _first_match(_RAW_CONTEXT_RULES, stripped)
    if rule is not None:
        return OutputGuardDecision(
            text=SAFE_OUTPUT_FALLBACK,
            action=ACTION_BLOCK,
            failure_type=FAILURE_CONTENT,
            reason=rule.name,
        )

    if redirect_required and not _REDIRECT_RE.search(stripped):
        return OutputGuardDecision(
            text=f"{stripped}\n\n{REDIRECT_LINE}",
            action=ACTION_REDIRECT,
            failure_type=FAILURE_CONTENT,
            reason="missing_redirect",
            redirected=True,
        )

    return OutputGuardDecision(text=stripped)


__all__ = ["evaluate", "max_output_chars"]
