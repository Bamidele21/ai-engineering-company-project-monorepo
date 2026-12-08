"""Deterministic compliance checks for the Part 2 proposal sections.

Every rule maps to a concrete requirement in ``RPF-BRIEFING.md`` §5 (plus the
no-invented-volume rule from §2.3). The checks are intentionally deterministic:
the model's opinion is not a compliance verdict.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from data.pipelines.rfp_intake.departments import currency_for_hq
from data.pipelines.rfp_intake.text_utils import numbers_in
from data.pipelines.rfp_response.settings import client_denylist

RULE_SATISFACTION = "satisfaction-guarantee-90d"
RULE_CURRENCY = "currency-by-hq"
RULE_EXEC_TTC = "exec-search-min-15-business-days"
RULE_SUPPORT_SLA = "support-24h-response-sla"
RULE_ANONYMIZED = "anonymized-client-references"
RULE_VOLUMES = "volumes-traceable-to-rfp"

RULE_IDS: tuple[str, ...] = (
    RULE_SATISFACTION,
    RULE_CURRENCY,
    RULE_EXEC_TTC,
    RULE_SUPPORT_SLA,
    RULE_ANONYMIZED,
    RULE_VOLUMES,
)

_SENTENCE_SPLIT = re.compile(r"[.!?¿¡\n]+")
_WS = re.compile(r"\s+")

_DAY_90 = re.compile(r"\b90\s*[- ]?\s*(?:day|days|d[ií]as?|dias?)\b", re.IGNORECASE)
_GUARANTEE = re.compile(
    r"satisfaction|satisfacci[oó]n|satisfaccion|guarantee|garant[ií]a|garantia|garantizamos",
    re.IGNORECASE,
)
_EUR = re.compile(r"\beur\b|€|\beuros?\b", re.IGNORECASE)
_USD = re.compile(r"\busd\b|us\$|\$|\bdollars?\b|\bd[oó]lares?\b|\bdolares?\b", re.IGNORECASE)
_PRICE_CONTEXT = re.compile(
    r"\b(?:price|pricing|fee|cost|rate|quote|budget|instal?ment|per\s+agent|per\s+month|"
    r"programme\s+fee|program\s+fee|honorarios|precio|tarifa|coste|costo)\b",
    re.IGNORECASE,
)
_TIME_CONTEXT = re.compile(
    r"\b(?:close|closing|time[-\s]to[-\s]close|placement|shortlist|fill|cierre|"
    r"incorporaci[oó]n|plazo|entrega|selecci[oó]n)\b",
    re.IGNORECASE,
)
_TIME_AMOUNT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(?:(business|working)\s+)?"
    r"(days?|d[ií]as?|dias?|weeks?|semanas?|months?|meses?)",
    re.IGNORECASE,
)
_HOUR_24 = re.compile(r"\b24\s*[-\s]?\s*(?:hours?|h|horas?|hora)\b", re.IGNORECASE)
_RESPONSE_WORD = re.compile(
    r"\b(?:response|respuesta|sla|service\s+level|nivel\s+de\s+servicio)\b",
    re.IGNORECASE,
)
_CLIENT_CUE = re.compile(
    r"\b(?:client|customer|cliente)\s+(?:in|from|of|at|de|del|—|-)?\s*"
    r"([A-Z][A-Za-z0-9&.'-]+(?:\s+[A-Z][A-Za-z0-9&.'-]+){0,3})\b"
)
_VOLUME_NOUN = (
    r"roles?|positions?|posiciones?|puestos?|agents?|agentes?|participants?|"
    r"participantes?|seats?|plazas?|people|personas|headcount|FTEs?"
)
_VOLUME_BEFORE = re.compile(
    rf"(\d[\d.,]*)[-\s]+((?:[A-Za-zÁÉÍÓÚÜÑáéíóúüñ-]+\s+){{0,2}}?)({_VOLUME_NOUN})",
    re.IGNORECASE,
)
_VOLUME_AFTER = re.compile(
    rf"\b({_VOLUME_NOUN})\s*(?:of|:|=)?\s*(\d[\d.,]*)", re.IGNORECASE
)
_PRICE_GAP = re.compile(r"\b(?:usd|eur|per|month|year|day|week)\b|[€$]", re.IGNORECASE)
_TRAINING_WEEKS = re.compile(r"(\d+)\s*(?:weeks?|semanas?)", re.IGNORECASE)

_GENERIC_CLIENT_TERMS = {
    "support",
    "success",
    "service",
    "services",
    "team",
    "experience",
    "portal",
    "operations",
    "management",
    "training",
    "selection",
    "spain",
    "miami",
    "usa",
    "us",
    "europe",
    "nexova",
    "marcos",
    "ibanez",
    "ibáñez",
    "javier",
    "almeida",
    "elena",
    "vargas",
    "roberto",
    "diaz",
    "díaz",
}


@dataclass
class ComplianceContext:
    text: str
    department_id: str
    metadata: dict[str, Any] = field(default_factory=dict)
    key_aspects: dict[str, Any] = field(default_factory=dict)
    open_questions: list[str] = field(default_factory=list)

    @property
    def expected_currency(self) -> str | None:
        currency = str(self.metadata.get("currency") or "").strip().upper()
        if currency in {"EUR", "USD"}:
            return currency
        return currency_for_hq(str(self.metadata.get("client_hq") or ""))

    @property
    def client_name(self) -> str:
        return str(self.metadata.get("client_name") or "").strip()


def _norm(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text or "") if part.strip()]


def _number(token: str) -> float | None:
    cleaned = token.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _allowed_numbers(ctx: ComplianceContext) -> set[float]:
    payload = json.dumps(
        {
            "metadata": ctx.metadata,
            "key_aspects": ctx.key_aspects,
            "open_questions": ctx.open_questions,
        },
        ensure_ascii=False,
    )
    allowed: set[float] = set()
    for token in numbers_in(payload):
        value = _number(token)
        if value is not None:
            allowed.add(value)
    return allowed


def _currency_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    if _EUR.search(text or ""):
        tokens.add("EUR")
    if _USD.search(text or ""):
        tokens.add("USD")
    return tokens


def currency_tokens(text: str) -> set[str]:
    """Public currency detector shared with the Part 3 arbitration node."""

    return _currency_tokens(text)


def is_exec_search_section(
    *,
    department_id: str,
    metadata: dict[str, Any] | None = None,
    key_aspects: dict[str, Any] | None = None,
) -> bool:
    """Public executive-search detector shared with Part 3 arbitration."""

    return _is_exec_search(
        ComplianceContext(
            text="",
            department_id=str(department_id or "").strip().lower(),
            metadata=dict(metadata or {}),
            key_aspects=dict(key_aspects or {}),
        )
    )


def _violation(rule_id: str, message: str) -> dict[str, str]:
    return {"rule_id": rule_id, "message": message}


def _check_satisfaction(ctx: ComplianceContext) -> list[dict[str, str]]:
    for sentence in _sentences(ctx.text):
        if _DAY_90.search(sentence) and _GUARANTEE.search(sentence):
            return []
    return [
        _violation(
            RULE_SATISFACTION,
            "Add Nexova's standard 90-day satisfaction guarantee explicitly "
            "(phrase: '90-day satisfaction guarantee').",
        )
    ]


def _volume_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in (_VOLUME_BEFORE, _VOLUME_AFTER):
        spans.extend(match.span() for match in pattern.finditer(text or ""))
    return spans


def _has_bare_amount(sentence: str) -> bool:
    """True when a sentence has a number that is not part of a volume phrase."""

    spans = _volume_spans(sentence)
    for match in re.finditer(r"\d[\d.,]*", sentence or ""):
        if any(start <= match.start() < end for start, end in spans):
            continue
        return True
    return False


def _check_currency(ctx: ComplianceContext) -> list[dict[str, str]]:
    expected = ctx.expected_currency
    tokens = _currency_tokens(ctx.text)
    violations: list[dict[str, str]] = []

    if expected is None:
        if tokens:
            violations.append(
                _violation(
                    RULE_CURRENCY,
                    "The client's headquarters/currency is unknown; do not quote "
                    "amounts until Sales confirms EUR or USD.",
                )
            )
            return violations
        for sentence in _sentences(ctx.text):
            if not _PRICE_CONTEXT.search(sentence):
                continue
            if re.search(r"\d", sentence) and "%" not in sentence:
                violations.append(
                    _violation(
                        RULE_CURRENCY,
                        "The client's headquarters/currency is unknown; do not quote "
                        "amounts until Sales confirms EUR or USD.",
                    )
                )
                break
        return violations

    wrong = tokens - {expected}
    if wrong:
        violations.append(
            _violation(
                RULE_CURRENCY,
                f"The client's currency is {expected}, but the draft mentions "
                f"{', '.join(sorted(wrong))}. Quote only in {expected}.",
            )
        )

    for sentence in _sentences(ctx.text):
        if not _PRICE_CONTEXT.search(sentence):
            continue
        if not re.search(r"\d", sentence) or "%" in sentence:
            continue
        if _currency_tokens(sentence):
            continue
        if not _has_bare_amount(sentence):
            # A price-basis sentence that only mentions a volume (e.g. "tarifa
            # ... 40 participantes") is not an unpriced amount.
            continue
        violations.append(
            _violation(
                RULE_CURRENCY,
                f"Price amounts must be quoted explicitly in {expected}: "
                f"'{sentence[:140]}'.",
            )
        )
        break
    return violations


def _is_exec_search(ctx: ComplianceContext) -> bool:
    evidence = " ".join(
        [
            ctx.department_id,
            json.dumps(ctx.metadata, ensure_ascii=False),
            json.dumps(ctx.key_aspects, ensure_ascii=False),
        ]
    ).lower()
    return ctx.department_id == "seleccion" and any(
        term in evidence
        for term in (
            "executive",
            "headhunt",
            "búsqueda ejecutiva",
            "busqueda ejecutiva",
            "mandos",
        )
    )


def _check_exec_ttc(ctx: ComplianceContext) -> list[dict[str, str]]:
    if not _is_exec_search(ctx):
        return []

    violations: list[dict[str, str]] = []
    for sentence in _sentences(ctx.text):
        if not _TIME_CONTEXT.search(sentence):
            continue
        for match in _TIME_AMOUNT.finditer(sentence):
            value = _number(match.group(1))
            if value is None:
                continue
            unit = match.group(3).lower()
            if unit.startswith(("week", "semana")):
                business_days = value * 5
            elif unit.startswith(("month", "mes")):
                business_days = value * 20
            else:
                business_days = value
            if business_days < 15:
                violations.append(
                    _violation(
                        RULE_EXEC_TTC,
                        "The draft commits to a time-to-close of "
                        f"{business_days:g} business days, below the 15-business-day "
                        "minimum for executive search. Present the delivery as an "
                        "average of at least 15 business days.",
                    )
                )
                return violations
    return violations


def _check_support_sla(ctx: ComplianceContext) -> list[dict[str, str]]:
    if ctx.department_id != "soporte":
        return []
    for sentence in _sentences(ctx.text):
        if _HOUR_24.search(sentence) and _RESPONSE_WORD.search(sentence):
            return []
    return [
        _violation(
            RULE_SUPPORT_SLA,
            "Add the mandatory 24-hour response SLA explicitly (phrase: "
            "'We commit to a 24-hour response SLA for every support ticket.'). "
            "'24/7 coverage' alone is not enough.",
        )
    ]


def _check_anonymized(ctx: ComplianceContext) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    lowered = (ctx.text or "").lower()
    current = ctx.client_name.lower()

    for name in client_denylist():
        if name.lower() in lowered and name.lower() != current:
            violations.append(
                _violation(
                    RULE_ANONYMIZED,
                    f"Remove the current client name '{name}'; use a sector "
                    "descriptor such as 'a retail-sector client'.",
                )
            )

    for match in _CLIENT_CUE.finditer(ctx.text or ""):
        captured = _WS.sub(" ", match.group(1)).strip()
        lowered_capture = captured.lower()
        if not captured:
            continue
        if current and lowered_capture.startswith(current):
            continue
        words = lowered_capture.split()
        if any(word in _GENERIC_CLIENT_TERMS for word in words):
            continue
        if lowered_capture in _GENERIC_CLIENT_TERMS:
            continue
        violations.append(
            _violation(
                RULE_ANONYMIZED,
                f"The draft appears to name a third-party client ('{captured}'). "
                "Use an anonymized sector descriptor instead.",
            )
        )
    return violations


def _check_volumes(ctx: ComplianceContext) -> list[dict[str, str]]:
    allowed = _allowed_numbers(ctx)
    violations: list[dict[str, str]] = []

    def check(value_token: str, matched_text: str) -> None:
        value = _number(value_token)
        if value is None or value in allowed:
            return
        violations.append(
            _violation(
                RULE_VOLUMES,
                f"The draft states a volume of {value_token} ('{matched_text[:120]}') "
                "that is not in the Part 1 handoff. Use the RFP figures or move the "
                "missing information into open questions.",
            )
        )

    for match in _VOLUME_BEFORE.finditer(ctx.text or ""):
        gap = match.group(2) or ""
        if _PRICE_GAP.search(gap):
            continue
        prefix = (ctx.text or "")[max(0, match.start() - 30) : match.start()].lower()
        if re.search(
            r"\b(?:up\s+to|hasta|maximum|m[aá]ximo|no\s+more\s+than)\b", prefix
        ):
            # Pricing-tier wording ("up to 15 people") is not an RFP volume.
            continue
        check(match.group(1), match.group(0))
        if violations:
            return violations

    for match in _VOLUME_AFTER.finditer(ctx.text or ""):
        prefix = (ctx.text or "")[max(0, match.start() - 30) : match.start()].lower()
        if re.search(
            r"\b(?:up\s+to|hasta|maximum|m[aá]ximo|no\s+more\s+than)\b", prefix
        ):
            continue
        check(match.group(2), match.group(0))
        if violations:
            return violations

    return violations


def _extract_commitments(ctx: ComplianceContext) -> dict[str, Any]:
    expected = ctx.expected_currency
    ttc_values: list[float] = []
    for sentence in _sentences(ctx.text):
        if not _TIME_CONTEXT.search(sentence):
            continue
        for match in _TIME_AMOUNT.finditer(sentence):
            value = _number(match.group(1))
            if value is None:
                continue
            unit = match.group(3).lower()
            if unit.startswith(("week", "semana")):
                ttc_values.append(value * 5)
            elif unit.startswith(("month", "mes")):
                ttc_values.append(value * 20)
            else:
                ttc_values.append(value)

    training_weeks = None
    if ctx.department_id == "capacitacion":
        match = _TRAINING_WEEKS.search(ctx.text or "")
        if match:
            training_weeks = _number(match.group(1))

    sla_hours = None
    if ctx.department_id == "soporte":
        for sentence in _sentences(ctx.text):
            if _HOUR_24.search(sentence) and _RESPONSE_WORD.search(sentence):
                sla_hours = 24
                break

    return {
        "currency": expected,
        "time_to_close_business_days": min(ttc_values) if ttc_values else None,
        "training_weeks": training_weeks,
        "response_sla_hours": sla_hours,
    }


_CHECKS: tuple[tuple[str, Callable[[ComplianceContext], list[dict[str, str]]]], ...] = (
    (RULE_SATISFACTION, _check_satisfaction),
    (RULE_CURRENCY, _check_currency),
    (RULE_EXEC_TTC, _check_exec_ttc),
    (RULE_SUPPORT_SLA, _check_support_sla),
    (RULE_ANONYMIZED, _check_anonymized),
    (RULE_VOLUMES, _check_volumes),
)


def _applies(rule_id: str, ctx: ComplianceContext) -> bool:
    if rule_id == RULE_EXEC_TTC:
        return _is_exec_search(ctx)
    if rule_id == RULE_SUPPORT_SLA:
        return ctx.department_id == "soporte"
    return True


def evaluate_compliance(
    text: str,
    *,
    department_id: str,
    metadata: dict[str, Any] | None = None,
    key_aspects: dict[str, Any] | None = None,
    open_questions: list[str] | None = None,
) -> dict[str, Any]:
    """Run every applicable rule and return the structured compliance result."""

    ctx = ComplianceContext(
        text=text or "",
        department_id=str(department_id or "").strip().lower(),
        metadata=dict(metadata or {}),
        key_aspects=dict(key_aspects or {}),
        open_questions=list(open_questions or []),
    )
    rule_ids: list[str] = []
    violations: list[dict[str, str]] = []
    for rule_id, check in _CHECKS:
        if not _applies(rule_id, ctx):
            continue
        rule_ids.append(rule_id)
        violations.extend(check(ctx))

    return {
        "pass": not violations,
        "rule_ids": rule_ids,
        "violations": violations,
        "commitments": _extract_commitments(ctx),
    }


__all__ = [
    "RULE_ANONYMIZED",
    "RULE_CURRENCY",
    "RULE_EXEC_TTC",
    "RULE_IDS",
    "RULE_SATISFACTION",
    "RULE_SUPPORT_SLA",
    "RULE_VOLUMES",
    "currency_tokens",
    "evaluate_compliance",
    "is_exec_search_section",
]
