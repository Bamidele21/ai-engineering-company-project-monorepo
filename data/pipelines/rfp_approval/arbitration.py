"""Deterministic Part 3 arbitration.

The arbitration node must be driven by detectable contradictions in structured
state, not by agents negotiating. This module compares the persisted Part 2
commitments (extracted by the compliance evaluator) plus a small deterministic
text extraction, and applies the fixed BRIEFING §7 arbiter/rules.
"""

from __future__ import annotations

import re
from typing import Any

from data.pipelines.rfp_intake.departments import currency_for_hq
from data.pipelines.rfp_response.compliance import (
    RULE_EXEC_TTC,
    RULE_SUPPORT_SLA,
    currency_tokens,
    is_exec_search_section,
)

TRIGGER_TTC = "ttc-vs-training-window"
TRIGGER_SLA = "support-sla-missing"
TRIGGER_CURRENCY = "currency-mismatch"

ARBITER_MARCOS = "Marcos Ibáñez"
ARBITER_ROBERTO = "Roberto Díaz"

TRIGGER_IDS: tuple[str, ...] = (TRIGGER_TTC, TRIGGER_SLA, TRIGGER_CURRENCY)
TRIGGERS: dict[str, dict[str, str]] = {
    TRIGGER_TTC: {
        "arbiter": ARBITER_MARCOS,
        "resolution": "sequence_deliveries",
        "unresolved_outcome": "needs_human_review",
    },
    TRIGGER_SLA: {
        "arbiter": ARBITER_ROBERTO,
        "resolution": "block_until_sla_explicit",
        "unresolved_outcome": "needs_human_review",
    },
    TRIGGER_CURRENCY: {
        "arbiter": ARBITER_MARCOS,
        "resolution": "rewrite_to_hq_currency",
        "unresolved_outcome": "rejected",
    },
}

MANDATORY_SLA_CLAUSE = (
    "We commit to a 24-hour response SLA for every support ticket."
)
MIN_EXEC_TTC_BUSINESS_DAYS = 15

_SENTENCE_SPLIT = re.compile(r"[.!?¿¡\n]+")
_NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)")
_TRAINING_CONTEXT = re.compile(
    r"\b(?:training|program|programme|formation|formaci[oó]n|capacitaci[oó]n|"
    r"delivery|entrega|start|starts|begin|begins|launch|kick[- ]?off|"
    r"comienza|comienzan|inicia|inician|arranca|arrancan)\b",
    re.IGNORECASE,
)
_START_AMOUNT = re.compile(
    r"(?:in|within|after|no\s+later\s+than|en|dentro\s+de|tras|despu[eé]s\s+de)\s+"
    r"(?:the\s+first\s+)?(\d+(?:[.,]\d+)?)\s*"
    r"(business\s+|working\s+)?(days?|d[ií]as?|dias?|weeks?|semanas?|months?|meses?)",
    re.IGNORECASE,
)
_TIME_UNIT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(business\s+|working\s+)?"
    r"(days?|d[ií]as?|dias?|weeks?|semanas?|months?|meses?)",
    re.IGNORECASE,
)


def _number(token: str) -> float | None:
    try:
        return float(token.replace(",", ""))
    except (TypeError, ValueError):
        return None


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text or "") if part.strip()]


def _to_business_days(value: float, unit: str) -> float:
    lowered = (unit or "").lower()
    if lowered.startswith(("week", "semana")):
        return value * 5
    if lowered.startswith(("month", "mes")):
        return value * 20
    return value


def training_start_business_days(text: str) -> float | None:
    """Extract the earliest explicit training start window from a draft."""

    found: list[float] = []
    for sentence in _sentences(text):
        if not _TRAINING_CONTEXT.search(sentence):
            continue
        for match in _START_AMOUNT.finditer(sentence):
            value = _number(match.group(1))
            if value is not None:
                found.append(_to_business_days(value, match.group(3)))
    return min(found) if found else None


def training_duration_weeks(text: str) -> float | None:
    """Fallback duration extraction when no explicit start window exists."""

    for sentence in _sentences(text):
        if not _TRAINING_CONTEXT.search(sentence):
            continue
        for match in _TIME_UNIT.finditer(sentence):
            if match.group(3).lower().startswith(("week", "semana")):
                value = _number(match.group(1))
                if value is not None:
                    return value
    return None


def expected_currency(metadata: dict[str, Any]) -> str | None:
    currency = str((metadata or {}).get("currency") or "").strip().upper()
    if currency in {"EUR", "USD"}:
        return currency
    return currency_for_hq(str((metadata or {}).get("client_hq") or ""))


def section_facts(section: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Normalize the structured facts arbitration is allowed to compare."""

    department_id = str(section.get("department_id") or "").strip().lower()
    evaluation = dict(section.get("evaluation_result") or {})
    compliance = dict(evaluation.get("compliance") or {})
    commitments = dict(section.get("commitments") or compliance.get("commitments") or {})
    violations = list(compliance.get("violations") or [])
    draft = str(section.get("draft_content") or section.get("section_text") or "")

    sla_hours = commitments.get("response_sla_hours")
    try:
        sla_value = int(sla_hours) if sla_hours is not None else None
    except (TypeError, ValueError):
        sla_value = None

    return {
        "department_id": department_id,
        "owner": str(section.get("owner") or ""),
        "draft_sha256": str(section.get("draft_sha256") or ""),
        "currencies": currency_tokens(draft),
        "expected_currency": expected_currency(metadata),
        "response_sla_hours": sla_value,
        "time_to_close_business_days": _float_or_none(
            commitments.get("time_to_close_business_days")
        ),
        "training_weeks": _float_or_none(commitments.get("training_weeks")),
        "training_start_business_days": training_start_business_days(draft),
        "training_fallback_weeks": training_duration_weeks(draft),
        "violation_rule_ids": [
            str(v.get("rule_id") or "") for v in violations if isinstance(v, dict)
        ],
        "is_exec_search": is_exec_search_section(
            department_id=department_id,
            metadata=metadata,
            key_aspects=dict(section.get("key_aspects") or {}),
        ),
    }


def _float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _conflict(
    trigger_id: str,
    *,
    affected: list[str],
    feedback: dict[str, str],
    details: dict[str, Any],
) -> dict[str, Any]:
    meta = TRIGGERS[trigger_id]
    return {
        "trigger_id": trigger_id,
        "arbiter": meta["arbiter"],
        "resolution": meta["resolution"],
        "action": "request_changes",
        "unresolved_outcome": meta["unresolved_outcome"],
        "affected_departments": list(dict.fromkeys(affected)),
        "feedback": dict(feedback),
        "details": details,
    }


def detect_conflicts(
    sections: list[dict[str, Any]], metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    """Detect the three BRIEFING triggers from structured section facts."""

    if not sections:
        return []
    facts = {
        str(section.get("department_id") or "").strip().lower(): section_facts(
            section, metadata
        )
        for section in sections
        if isinstance(section, dict)
    }
    if not facts:
        return []

    conflicts: list[dict[str, Any]] = []
    expected = expected_currency(metadata)

    # 1) currency-mismatch: a section quotes a currency other than HQ, or the
    # sections disagree while the HQ currency is unknown.
    wrong: dict[str, list[str]] = {}
    all_currencies: set[str] = set()
    for department_id, fact in facts.items():
        all_currencies |= set(fact["currencies"])
        if expected:
            foreign = sorted(set(fact["currencies"]) - {expected})
            if foreign:
                wrong[department_id] = foreign
    if wrong:
        feedback = {
            department_id: (
                f"Rewrite every amount in {expected} (the client's headquarters "
                f"currency). Do not convert currencies; remove {', '.join(currencies)} "
                "mentions and quote only the RFP-approved amounts."
            )
            for department_id, currencies in wrong.items()
        }
        conflicts.append(
            _conflict(
                TRIGGER_CURRENCY,
                affected=list(wrong),
                feedback=feedback,
                details={
                    "expected_currency": expected,
                    "client_hq": str((metadata or {}).get("client_hq") or ""),
                    "wrong_currencies": wrong,
                },
            )
        )
    elif expected is None and len(all_currencies) > 1:
        conflicts.append(
            _conflict(
                TRIGGER_CURRENCY,
                affected=[
                    department_id
                    for department_id, fact in facts.items()
                    if fact["currencies"]
                ],
                feedback={
                    department_id: (
                        "The client's headquarters/currency is unknown and the "
                        "sections disagree. Remove all currency amounts and raise "
                        "the currency question with Sales before approving."
                    )
                    for department_id, fact in facts.items()
                    if fact["currencies"]
                },
                details={
                    "expected_currency": None,
                    "client_hq": str((metadata or {}).get("client_hq") or ""),
                    "currencies": sorted(all_currencies),
                },
            )
        )

    # 2) support-sla-missing: an active soporte section must make the 24h SLA
    # explicit. A compliance violation or a missing commitment both trigger it.
    soporte = facts.get("soporte")
    if soporte is not None:
        violation = RULE_SUPPORT_SLA in soporte["violation_rule_ids"]
        if soporte["response_sla_hours"] != 24 or violation:
            conflicts.append(
                _conflict(
                    TRIGGER_SLA,
                    affected=["soporte"],
                    feedback={
                        "soporte": (
                            "Add the mandatory 24-hour response SLA explicitly: "
                            f"\"{MANDATORY_SLA_CLAUSE}\" If the proposed headcount or "
                            "shift plan cannot meet it, revise the staffing before "
                            "resubmitting for approval."
                        )
                    },
                    details={
                        "response_sla_hours": soporte["response_sla_hours"],
                        "violation": violation,
                    },
                )
            )

    # 3) ttc-vs-training-window: sequence training after the selection close
    # and keep executive-search TTC realistic (>= 15 business days).
    seleccion = facts.get("seleccion")
    capacitacion = facts.get("capacitacion")
    if seleccion is not None and capacitacion is not None:
        ttc = seleccion["time_to_close_business_days"]
        start = capacitacion["training_start_business_days"]
        weeks = capacitacion["training_weeks"]
        if weeks is None:
            weeks = capacitacion["training_fallback_weeks"]

        feedback: dict[str, str] = {}
        details: dict[str, Any] = {
            "time_to_close_business_days": ttc,
            "training_start_business_days": start,
            "training_weeks": weeks,
        }

        if ttc is not None and seleccion["is_exec_search"] and ttc < MIN_EXEC_TTC_BUSINESS_DAYS:
            feedback["seleccion"] = (
                "The executive-search time-to-close is below the contractual "
                f"minimum of {MIN_EXEC_TTC_BUSINESS_DAYS} business days. Commit to "
                "a realistic close date of at least 15 business days."
            )

        if ttc is not None and start is not None and start < ttc:
            feedback["capacitacion"] = (
                "Training cannot start before selection commits a realistic close "
                f"date. Training starts in {start:g} business days but selection "
                f"closes in {ttc:g}; sequence the delivery after the close and state "
                "the start window explicitly."
            )
        elif (
            ttc is not None
            and start is None
            and weeks is not None
            and ttc > weeks * 5
        ):
            feedback["capacitacion"] = (
                "The delivery window ends before the selection close. Sequence the "
                "training after selection commits a realistic close date (>= 15 "
                "business days) and state the start window explicitly."
            )

        if feedback:
            conflicts.append(
                _conflict(
                    TRIGGER_TTC,
                    affected=list(feedback),
                    feedback=feedback,
                    details=details,
                )
            )

    return conflicts


def conflicts_for_department(
    conflicts: list[dict[str, Any]], department_id: str
) -> list[dict[str, Any]]:
    key = str(department_id or "").strip().lower()
    selected: list[dict[str, Any]] = []
    for conflict in conflicts:
        if key not in conflict.get("affected_departments", []):
            continue
        item = dict(conflict)
        item["feedback"] = str((conflict.get("feedback") or {}).get(key) or "")
        selected.append(item)
    return selected


def escalation_outcome(conflicts: list[dict[str, Any]], department_id: str) -> str:
    """The terminal outcome when the revision cap is reached for a section."""

    affected = conflicts_for_department(conflicts, department_id)
    if any(item.get("unresolved_outcome") == "rejected" for item in affected):
        return "rejected"
    return "needs_human_review"


def arbitration_summary(conflicts: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "conflict_count": len(conflicts),
        "trigger_ids": [item["trigger_id"] for item in conflicts],
        "arbiters": sorted({str(item["arbiter"]) for item in conflicts}),
        "conflicts": [dict(item) for item in conflicts],
    }


__all__ = [
    "ARBITER_MARCOS",
    "ARBITER_ROBERTO",
    "MIN_EXEC_TTC_BUSINESS_DAYS",
    "MANDATORY_SLA_CLAUSE",
    "TRIGGERS",
    "TRIGGER_CURRENCY",
    "TRIGGER_IDS",
    "TRIGGER_SLA",
    "TRIGGER_TTC",
    "arbitration_summary",
    "conflicts_for_department",
    "detect_conflicts",
    "escalation_outcome",
    "expected_currency",
    "section_facts",
    "training_duration_weeks",
    "training_start_business_days",
]
