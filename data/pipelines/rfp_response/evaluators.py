"""Section evaluators: readability, relevance, and compliance.

Readability and compliance are deterministic. Relevance combines deterministic
department-coverage checks with an LLM review; an unusable relevance verdict is
surfaced as ``evaluator_error`` instead of being treated as a content failure.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from data.pipelines.rfp_intake.json_utils import string_list
from data.pipelines.rfp_intake.llm import LLMOutputError
from data.pipelines.rfp_intake.pdf import compute_readability
from data.pipelines.rfp_intake.text_utils import word_count
from data.pipelines.rfp_response import settings
from data.pipelines.rfp_response.compliance import evaluate_compliance
from data.pipelines.rfp_response.models import draft_sha256
from data.pipelines.rfp_response.prompts import relevance_messages

logger = logging.getLogger("nexova.rfp.response.evaluators")

_SENTENCE_SPLIT = re.compile(r"[.!?¿¡\n]+")
_PENDING = re.compile(
    r"to be confirmed|pending confirmation|confirm(?:ed)? by|tbd|por confirmar|"
    r"pendiente de confirmaci[oó]n",
    re.IGNORECASE,
)

_DEPARTMENT_TOPICS: dict[str, tuple[tuple[str, tuple[str, ...], str], ...]] = {
    "seleccion": (
        (
            "the roles or positions requested",
            ("role", "position", "posici", "puesto", "candidate", "candidat", "shortlist"),
            "the roles or positions requested",
        ),
        (
            "the estimated time-to-close",
            ("time-to-close", "time to close", "close", "closing", "plazo", "cierre", "incorporaci", "weeks", "semanas", "shortlist"),
            "the estimated time-to-close",
        ),
        (
            "the consulting hours or search effort",
            ("hour", "hora", "dedicaci", "consulting", "consultor", "effort", "esfuerzo"),
            "the consulting hours or search effort",
        ),
        (
            "the pricing or fee basis",
            ("price", "pricing", "fee", "honorario", "precio", "tarifa", "%"),
            "the pricing or fee basis",
        ),
    ),
    "capacitacion": (
        (
            "the training programme",
            ("program", "programa", "course", "curso", "workshop", "taller"),
            "the training programme",
        ),
        (
            "the duration",
            ("duration", "duraci", "week", "semana", "session", "sesi"),
            "the duration",
        ),
        (
            "the delivery format",
            ("format", "formato", "delivery", "modalidad", "presencial", "virtual", "hybrid", "híbrido", "hibrido", "online"),
            "the delivery format",
        ),
        (
            "the participant count",
            ("participant", "participante", "people", "personas", "seats", "plazas"),
            "the participant count",
        ),
        (
            "the pricing or fee basis",
            ("price", "pricing", "fee", "honorario", "precio", "tarifa", "%"),
            "the pricing or fee basis",
        ),
    ),
    "soporte": (
        (
            "the agent headcount or staffing",
            ("agent", "agente", "headcount", "staff", "team", "equipo"),
            "the agent headcount or staffing",
        ),
        (
            "the shift coverage",
            ("shift", "turno", "coverage", "cobertura", "24/7", "24x7"),
            "the shift coverage",
        ),
        (
            "the response SLA",
            ("sla", "service level", "nivel de servicio", "response", "respuesta"),
            "the response SLA",
        ),
        (
            "the pricing or fee basis",
            ("price", "pricing", "fee", "honorario", "precio", "tarifa", "%"),
            "the pricing or fee basis",
        ),
    ),
}

_VOLUME_LABELS = {
    "roles": "roles",
    "agents": "agents",
    "training_participants": "participants",
}

_DEPARTMENT_VOLUME_KEYS = {
    "seleccion": ("roles",),
    "capacitacion": ("training_participants",),
    "soporte": ("agents",),
}


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text or "") if part.strip()]


def _sentence_stats(text: str) -> tuple[int, float]:
    sentences = _sentences(text)
    if not sentences:
        return 0, 0.0
    total_words = sum(len(sentence.split()) for sentence in sentences)
    return total_words, round(total_words / len(sentences), 1)


def evaluate_readability(
    text: str,
    *,
    metrics_fn: Any | None = None,
    language: str | None = None,
    min_words: int | None = None,
    max_sentence_words: int | None = None,
    min_flesch: float | None = None,
    max_grade: float | None = None,
) -> dict[str, Any]:
    """Deterministic readability verdict; never raises.

    Flesch/Flesch-Kincaid scores are English-language formulas. For non-English
    sections they are reported for information but the pass/fail decision uses
    the language-neutral proxies (word count and average sentence length).
    """

    min_words = settings.min_words() if min_words is None else min_words
    max_sentence_words = (
        settings.max_sentence_words() if max_sentence_words is None else max_sentence_words
    )
    min_flesch = settings.min_flesch_reading_ease() if min_flesch is None else min_flesch
    max_grade = (
        settings.max_flesch_kincaid_grade() if max_grade is None else max_grade
    )
    normalized_language = str(language or "").strip().lower()
    english = not normalized_language or normalized_language.startswith("en")

    try:
        metrics = (
            metrics_fn(text)
            if metrics_fn is not None
            else compute_readability(text)
        )
    except Exception:  # noqa: BLE001 - readability must never break the loop
        logger.exception("Readability metrics failed")
        metrics = {"metrics_available": False, "metrics_note": "metrics failed"}

    words = int(metrics.get("word_count") or word_count(text))
    _, avg_sentence_words = _sentence_stats(text)
    metrics_available = bool(metrics.get("metrics_available"))
    flesch = metrics.get("flesch_reading_ease")
    grade = metrics.get("flesch_kincaid_grade")

    reasons: list[str] = []
    if words < min_words:
        reasons.append(f"Section is {words} words (minimum {min_words}).")
    if avg_sentence_words > max_sentence_words:
        reasons.append(
            "Average sentence length is "
            f"{avg_sentence_words:g} words (maximum {max_sentence_words}); split long sentences."
        )
    if english:
        if metrics_available and isinstance(flesch, (int, float)) and flesch < min_flesch:
            reasons.append(
                f"Flesch Reading Ease is {flesch:g} (minimum {min_flesch:g})."
            )
        if metrics_available and isinstance(grade, (int, float)) and grade > max_grade:
            reasons.append(
                f"Flesch-Kincaid grade is {grade:g} (maximum {max_grade:g})."
            )

    note = metrics.get("metrics_note")
    if not english:
        note = (
            f"English readability scores skipped for language={normalized_language}; "
            "word-count and sentence-length proxies used."
        )
    elif not metrics_available and words >= min_words:
        note = note or "Advanced readability metrics unavailable; deterministic proxies used."

    details = {
        "message": " ".join(reasons) if reasons else "Readability checks passed.",
        "language": normalized_language or "undetermined",
        "word_count": words,
        "avg_sentence_words": avg_sentence_words,
        "flesch_reading_ease": flesch if isinstance(flesch, (int, float)) else None,
        "flesch_kincaid_grade": grade if isinstance(grade, (int, float)) else None,
        "gunning_fog": metrics.get("gunning_fog"),
        "metrics_available": metrics_available,
        "note": note,
        "thresholds": {
            "min_words": min_words,
            "max_sentence_words": max_sentence_words,
            "min_flesch_reading_ease": min_flesch,
            "max_flesch_kincaid_grade": max_grade,
            "english_metrics_applied": english,
        },
    }
    return {
        "pass": not reasons,
        "score": flesch if isinstance(flesch, (int, float)) else None,
        "details": details,
    }


def deterministic_missing_aspects(
    text: str,
    *,
    department_id: str,
    metadata: dict[str, Any] | None = None,
) -> list[str]:
    """Coverage checks that do not depend on a model verdict."""

    lowered = (text or "").lower()
    metadata = dict(metadata or {})
    missing: list[str] = []

    for _label, terms, aspect in _DEPARTMENT_TOPICS.get(department_id, ()):
        if any(term.lower() in lowered for term in terms):
            continue
        if "pricing" in aspect and _PENDING.search(lowered):
            # A pending-confirmation statement with an open question is an
            # honest answer, not a missing pricing aspect.
            continue
        missing.append(aspect)

    volume = metadata.get("volume") if isinstance(metadata.get("volume"), dict) else {}
    for key in _DEPARTMENT_VOLUME_KEYS.get(department_id, tuple(_VOLUME_LABELS)):
        noun = _VOLUME_LABELS[key]
        value = volume.get(key)
        if value is None or value == "":
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        rendered = int(number) if number.is_integer() else number
        if re.search(rf"\b{rendered}\b", text or ""):
            continue
        missing.append(f"the {rendered} {noun} stated in the RFP")

    return missing


def _normalize_llm_missing(data: Any) -> tuple[list[str], bool, str]:
    if not isinstance(data, dict):
        return [], True, "The relevance evaluator did not return a JSON object."
    missing = string_list(data.get("missing_aspects"))
    evaluator_pass = data.get("pass")
    if not isinstance(evaluator_pass, bool):
        return missing, True, "The relevance evaluator did not return a boolean pass verdict."
    if evaluator_pass is False and not missing:
        missing = ["an unaddressed RFP requirement flagged by the relevance evaluator"]
    return missing, False, str(data.get("notes") or "")


def evaluate_relevance(
    text: str,
    *,
    department_id: str,
    metadata: dict[str, Any] | None = None,
    department: dict[str, Any] | None = None,
    llm: Any | None = None,
) -> dict[str, Any]:
    """Deterministic coverage plus one LLM review; no generator retry on evaluator error."""

    metadata = dict(metadata or {})
    department = dict(department or {})
    missing = deterministic_missing_aspects(
        text, department_id=department_id, metadata=metadata
    )
    notes = ""
    evaluator_error = False

    if llm is not None:
        system, user = relevance_messages(
            text,
            department_id=department_id,
            metadata=metadata,
            department=department,
        )
        try:
            data = llm.complete_json(
                purpose=f"rfp_response_relevance:{department_id}",
                system=system,
                user=user,
                temperature=0.0,
                max_tokens=1_200,
            )
            llm_missing, error_flag, notes = _normalize_llm_missing(data)
            evaluator_error = evaluator_error or error_flag
            missing.extend(llm_missing)
        except LLMOutputError as error:
            logger.warning(
                "Relevance evaluator produced unusable output department=%s error=%s",
                department_id,
                error,
            )
            evaluator_error = True
            notes = "The relevance evaluator could not produce a usable verdict."
        except (TypeError, ValueError) as error:
            logger.warning(
                "Relevance evaluator schema error department=%s error=%s",
                department_id,
                error,
            )
            evaluator_error = True
            notes = "The relevance evaluator returned an invalid verdict."

    deduped: list[str] = []
    seen: set[str] = set()
    for aspect in missing:
        key = str(aspect).strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(str(aspect).strip())
    deduped = deduped[:5]

    return {
        "pass": not deduped and not evaluator_error,
        "missing_aspects": deduped,
        "details": notes or (
            "All department-relevant aspects are addressed."
            if not deduped
            else "Some department-relevant aspects are missing."
        ),
        "evaluator_error": evaluator_error,
    }


def evaluate_compliance_section(
    text: str,
    *,
    department_id: str,
    metadata: dict[str, Any] | None = None,
    department: dict[str, Any] | None = None,
) -> dict[str, Any]:
    department = dict(department or {})
    return evaluate_compliance(
        text,
        department_id=department_id,
        metadata=metadata,
        key_aspects=department.get("key_aspects") or {},
        open_questions=department.get("open_questions") or [],
    )


def compose_feedback(
    readability: dict[str, Any],
    relevance: dict[str, Any],
    compliance: dict[str, Any],
) -> str:
    lines: list[str] = []
    violations = compliance.get("violations") or []
    if violations:
        lines.append("Compliance:")
        for violation in violations:
            rule_id = violation.get("rule_id") or "rule"
            lines.append(f"- [{rule_id}] {violation.get('message') or ''}")
    if not relevance.get("pass"):
        lines.append("Relevance:")
        missing = relevance.get("missing_aspects") or []
        if missing:
            lines.extend(f"- Address {aspect}." for aspect in missing)
        else:
            lines.append("- The relevance evaluator could not produce a usable verdict.")
    if not readability.get("pass"):
        lines.append("Readability:")
        message = (readability.get("details") or {}).get("message")
        lines.append(f"- {message or 'Revise readability and sentence length.'}")
    feedback = "\n".join(lines).strip()
    limit = settings.max_feedback_chars()
    return feedback[:limit]


def compose_evaluation(
    *,
    ticket_id: str,
    department_id: str,
    attempt: int,
    max_attempts: int,
    draft: str,
    readability: dict[str, Any],
    relevance: dict[str, Any],
    compliance: dict[str, Any],
    language: str | None = None,
    review_status: str | None = None,
) -> dict[str, Any]:
    overall_pass = bool(
        readability.get("pass") and relevance.get("pass") and compliance.get("pass")
    )
    evaluator_error = bool(relevance.get("evaluator_error"))
    if overall_pass:
        review_status = "passed"
    elif review_status is None:
        review_status = "needs_human_review" if attempt >= max_attempts else "retrying"
    if evaluator_error and review_status == "retrying":
        review_status = "needs_human_review"
    return {
        "section_id": f"{ticket_id}:{department_id}",
        "department_id": department_id,
        "attempt": attempt,
        "max_attempts": max_attempts,
        "draft_sha256": draft_sha256(draft),
        "language": language,
        "readability": readability,
        "relevance": relevance,
        "compliance": compliance,
        "overall_pass": overall_pass,
        "evaluator_error": evaluator_error,
        "feedback_for_generator": (
            "" if overall_pass else compose_feedback(readability, relevance, compliance)
        ),
        "review_status": review_status,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }


__all__ = [
    "compose_evaluation",
    "compose_feedback",
    "deterministic_missing_aspects",
    "evaluate_compliance_section",
    "evaluate_readability",
    "evaluate_relevance",
]
