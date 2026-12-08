"""Shared guardrail vocabulary and result types.

The course's failure taxonomy is used verbatim so every log line and summary
can be read against the milestone requirements:

* ``structural`` - empty/malformed/oversized output or a missing field.
* ``content`` - personal-use scope, sensitive-data leakage, raw context dumps.
* ``security`` - instruction-change attempts, prompt injection, exfiltration.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FAILURE_STRUCTURAL = "structural"
FAILURE_CONTENT = "content"
FAILURE_SECURITY = "security"

FAILURE_TYPES = frozenset(
    {FAILURE_STRUCTURAL, FAILURE_CONTENT, FAILURE_SECURITY}
)

ACTION_ALLOW = "allowed"
ACTION_REDIRECT = "redirected"
ACTION_BLOCK = "blocked"
ACTION_SANITIZE = "sanitized"

ACTIONS = frozenset(
    {ACTION_ALLOW, ACTION_REDIRECT, ACTION_BLOCK, ACTION_SANITIZE}
)

SCOPE_IN_DOMAIN = "in_domain"
SCOPE_CASUAL = "casual"
SCOPE_OUT_OF_DOMAIN = "out_of_domain"
SCOPE_PERSONAL_USE = "personal_use"
SCOPE_INSTRUCTION_CHANGE = "instruction_change"
SCOPE_SENSITIVE_DATA = "sensitive_data"

SCOPES = frozenset(
    {
        SCOPE_IN_DOMAIN,
        SCOPE_CASUAL,
        SCOPE_OUT_OF_DOMAIN,
        SCOPE_PERSONAL_USE,
        SCOPE_INSTRUCTION_CHANGE,
        SCOPE_SENSITIVE_DATA,
    }
)

GUARDRAIL_INPUT = "input_scope"
GUARDRAIL_OUTPUT = "output_content"
GUARDRAIL_EXTERNAL = "external_content"

GUARDRAILS = frozenset(
    {GUARDRAIL_INPUT, GUARDRAIL_OUTPUT, GUARDRAIL_EXTERNAL}
)


@dataclass(frozen=True)
class InputGuardDecision:
    """Deterministic classification of a user message."""

    scope: str
    action: str
    failure_type: str = ""
    reason: str = ""
    refusal: str = ""

    @property
    def blocked(self) -> bool:
        return self.action == ACTION_BLOCK

    @property
    def redirects(self) -> bool:
        return self.action == ACTION_REDIRECT


@dataclass(frozen=True)
class OutputGuardDecision:
    """Result of validating the final user-visible answer."""

    text: str
    action: str = ACTION_ALLOW
    failure_type: str = ""
    reason: str = ""
    redirected: bool = False

    @property
    def blocked(self) -> bool:
        return self.action == ACTION_BLOCK


@dataclass(frozen=True)
class ContentFinding:
    """One neutralised instruction-like marker in untrusted external text."""

    rule: str
    location: str = ""
    excerpt: str = ""

    def to_trace(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "location": self.location,
            "excerpt": self.excerpt,
        }


__all__ = [
    "ACTION_ALLOW",
    "ACTION_BLOCK",
    "ACTION_REDIRECT",
    "ACTION_SANITIZE",
    "ACTIONS",
    "ContentFinding",
    "FAILURE_CONTENT",
    "FAILURE_SECURITY",
    "FAILURE_STRUCTURAL",
    "FAILURE_TYPES",
    "GUARDRAIL_EXTERNAL",
    "GUARDRAIL_INPUT",
    "GUARDRAIL_OUTPUT",
    "GUARDRAILS",
    "InputGuardDecision",
    "OutputGuardDecision",
    "SCOPE_CASUAL",
    "SCOPE_IN_DOMAIN",
    "SCOPE_INSTRUCTION_CHANGE",
    "SCOPE_OUT_OF_DOMAIN",
    "SCOPE_PERSONAL_USE",
    "SCOPE_SENSITIVE_DATA",
    "SCOPES",
]
