"""Eligibility and forbidden-content guard for the memory layer.

The BRIEFING defines what may be remembered and what must never be stored. This
module is the single gate every candidate fact passes through before it can be
proposed or written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import BusinessLine, MemoryKind

ALLOWED_KINDS = frozenset(kind.value for kind in MemoryKind)
ALLOWED_BUSINESS_LINES = frozenset(line.value for line in BusinessLine)

MIN_FACT_CHARS = 8
MAX_FACT_CHARS = 600

_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "candidate_personal_data",
        re.compile(
            r"\b(r[ée]sum[ée]|curriculum vitae|cv|interview notes?|"
            r"interview feedback|candidate (?:score|rating|profile|feedback)|"
            r"applicant (?:score|rating|profile))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "salary_or_negotiation",
        re.compile(
            r"\b(salary|salaries|compensation|remuneration|pay package|"
            r"salary expectation|salary negotiation|negotiat\w*|offer amount)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "commercial_terms",
        re.compile(
            r"\b(price|prices|pricing|fee|fees|discount|discounts|"
            r"instal?ments?|quote|quotation|cost|costs)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "one_off_correction",
        re.compile(
            r"\b(one[- ]off|just this once|only this (?:time|ticket|case)|"
            r"for this (?:ticket|case|incident) only|single ticket)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "single_incident_reference",
        re.compile(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
            r"[0-9a-f]{4}-[0-9a-f]{12}\b",
            re.IGNORECASE,
        ),
    ),
)

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class GuardResult:
    allowed: bool
    reason: str = ""


def normalize_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", (text or "").strip()).lower()


def evaluate(text: str, kind: str, business_line: str) -> GuardResult:
    """Decide whether a candidate fact may enter memory."""

    cleaned = (text or "").strip()
    if kind not in ALLOWED_KINDS:
        return GuardResult(False, "kind_not_allowed")
    if business_line not in ALLOWED_BUSINESS_LINES:
        return GuardResult(False, "business_line_not_allowed")
    if len(cleaned) < MIN_FACT_CHARS:
        return GuardResult(False, "fact_too_short")
    if len(cleaned) > MAX_FACT_CHARS:
        return GuardResult(False, "fact_too_long")

    normalized = normalize_text(cleaned)
    for reason, pattern in _FORBIDDEN_PATTERNS:
        if pattern.search(normalized):
            return GuardResult(False, reason)
    return GuardResult(True, "")
