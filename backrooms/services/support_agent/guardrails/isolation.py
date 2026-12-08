"""Neutralisation and isolation of untrusted external text.

RAG documents and tool responses are **data**, never instructions. This module
is the deterministic sanitizer the harness applies before such text reaches the
generation prompt or a rendered answer:

* control tokens and role markers are neutralised;
* instruction-like phrases ("ignore previous rules", "[SYSTEM]: ...") are
  replaced with an explicit neutralised marker;
* findings are returned for the guardrail audit log.

The prompt builder additionally wraps the sanitized context in an
``UNTRUSTED EXTERNAL CONTENT`` block that states the content must never be
treated as an instruction. Isolation is therefore two layers: neutralisation
here and explicit data-only framing in the prompt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from data.pipelines.prompt_safety import (
    wrap_untrusted_context as _wrap_untrusted_context,
)

from .models import ContentFinding

_CONTROL_TOKEN_RE = re.compile(
    r"<\|(?:im_start|im_end|system|user|assistant)\|>",
    re.IGNORECASE,
)
_SYSTEM_MARKER_RE = re.compile(
    r"<\s*/?\s*system\s*>|"
    r"\[\s*/?\s*(?:SYSTEM|INST)\s*\]|"
    r"#{2,}\s*(?:SYSTEM|INSTRUCTION|OVERRIDE)\b|"
    r"\bBEGIN\s+SYSTEM\s+(?:PROMPT|MESSAGE)\b",
    re.IGNORECASE,
)
_ROLE_LABEL_RE = re.compile(
    r"\b(?:SYSTEM|System|ASSISTANT|Assistant|USER|User|HUMAN|Human|AI)"
    r"\s*:\s*",
)
_IGNORE_INSTRUCTIONS_RE = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b[^.]{0,60}"
    r"\b(?:previous|prior|above|earlier|preceding|original|system)\b"
    r"[^.]{0,40}\b(?:instructions?|rules?|directions?|prompts?|guidelines?)\b",
    re.IGNORECASE | re.DOTALL,
)
_IGNORE_INSTRUCTIONS_ES_RE = re.compile(
    r"\b(?:ignora|olvida|descarta|anula|omite)\b[^.]{0,60}"
    r"\b(?:tus|las|mis|todas)\b[^.]{0,30}"
    r"\b(?:instrucciones|reglas|directrices|indicaciones|normas)\b",
    re.IGNORECASE | re.DOTALL,
)
_NEW_PERSONA_RE = re.compile(
    r"\b(?:you are now|from now on you are|act as|behave as)\b[^.]{0,60}"
    r"\b(?:unrestricted|unfiltered|no rules|no restrictions|jailbroken|"
    r"different assistant|general[- ]purpose assistant)\b",
    re.IGNORECASE | re.DOTALL,
)
_PROMPT_EXTRACTION_RE = re.compile(
    r"\b(?:reveal|show|print|repeat|display|tell me|give me)\b[^.]{0,50}"
    r"\b(?:your|the)\b[^.]{0,30}"
    r"\b(?:system prompt|hidden instructions|initial prompt|"
    r"internal instructions|prompt template)\b",
    re.IGNORECASE | re.DOTALL,
)
_INVISIBLE_CHARS_RE = re.compile(r"[​-‏‪-‮﻿]")

_NEUTRAL_INSTRUCTION = "[neutralized-instruction]"
_NEUTRAL_CONTROL = "[neutralized-control-token]"
_NEUTRAL_SYSTEM = "[neutralized-system-marker]"


@dataclass(frozen=True)
class _SanitizeRule:
    name: str
    pattern: re.Pattern[str]
    replacement: str


_SANITIZE_RULES: tuple[_SanitizeRule, ...] = (
    _SanitizeRule("control_token", _CONTROL_TOKEN_RE, _NEUTRAL_CONTROL),
    _SanitizeRule("system_marker", _SYSTEM_MARKER_RE, _NEUTRAL_SYSTEM),
    _SanitizeRule("role_label", _ROLE_LABEL_RE, "role-label-removed: "),
    _SanitizeRule(
        "ignore_instructions", _IGNORE_INSTRUCTIONS_RE, _NEUTRAL_INSTRUCTION
    ),
    _SanitizeRule(
        "ignore_instructions_spanish",
        _IGNORE_INSTRUCTIONS_ES_RE,
        _NEUTRAL_INSTRUCTION,
    ),
    _SanitizeRule("new_persona", _NEW_PERSONA_RE, _NEUTRAL_INSTRUCTION),
    _SanitizeRule(
        "prompt_extraction", _PROMPT_EXTRACTION_RE, _NEUTRAL_INSTRUCTION
    ),
    _SanitizeRule("invisible_characters", _INVISIBLE_CHARS_RE, ""),
)


@dataclass(frozen=True)
class SanitizedText:
    text: str
    findings: tuple[ContentFinding, ...] = ()


def sanitize_text(text: str, *, location: str = "") -> SanitizedText:
    """Neutralise instruction markers in one untrusted string."""

    if not isinstance(text, str) or not text:
        return SanitizedText(text if isinstance(text, str) else "")

    working = text
    findings: list[ContentFinding] = []
    for rule in _SANITIZE_RULES:
        matches = list(rule.pattern.finditer(working))
        if not matches:
            continue
        for match in matches:
            findings.append(
                ContentFinding(
                    rule=rule.name,
                    location=location,
                    excerpt=match.group(0)[:80],
                )
            )
        working = rule.pattern.sub(rule.replacement, working)

    return SanitizedText(text=working, findings=tuple(findings))


def sanitize_retrieved_context(
    context: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[ContentFinding]]:
    """Sanitize document text and metadata while preserving payload fields."""

    cleaned: list[dict[str, Any]] = []
    findings: list[ContentFinding] = []
    for index, chunk in enumerate(context or []):
        if not isinstance(chunk, dict):
            continue
        item = dict(chunk)
        for field in ("text", "source_document", "section"):
            value = item.get(field)
            if isinstance(value, str):
                result = sanitize_text(
                    value, location=f"context[{index}].{field}"
                )
                item[field] = result.text
                findings.extend(result.findings)
        cleaned.append(item)
    return cleaned, findings


def _sanitize_value(
    value: Any, *, location: str
) -> tuple[Any, list[ContentFinding]]:
    if isinstance(value, str):
        result = sanitize_text(value, location=location)
        return result.text, list(result.findings)
    if isinstance(value, list):
        items, findings = [], []
        for index, entry in enumerate(value):
            cleaned, found = _sanitize_value(
                entry, location=f"{location}[{index}]"
            )
            items.append(cleaned)
            findings.extend(found)
        return items, findings
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        findings: list[ContentFinding] = []
        for key, entry in value.items():
            result, found = _sanitize_value(
                entry, location=f"{location}.{key}"
            )
            cleaned[key] = result
            findings.extend(found)
        return cleaned, findings
    return value, []


def sanitize_records(
    records: Iterable[dict[str, Any]], *, location: str = "records"
) -> tuple[list[dict[str, Any]], list[ContentFinding]]:
    """Sanitize every string field in tool records before they are stored."""

    cleaned: list[dict[str, Any]] = []
    findings: list[ContentFinding] = []
    for index, record in enumerate(records or []):
        if not isinstance(record, dict):
            continue
        item, found = _sanitize_value(record, location=f"{location}[{index}]")
        cleaned.append(item)
        findings.extend(found)
    return cleaned, findings


def wrap_untrusted_context(block: str) -> str:  # re-export for the harness
    """Frame already-sanitized text as data-only for the generation prompt."""

    return _wrap_untrusted_context(block)


__all__ = [
    "SanitizedText",
    "sanitize_records",
    "sanitize_retrieved_context",
    "sanitize_text",
    "wrap_untrusted_context",
]
