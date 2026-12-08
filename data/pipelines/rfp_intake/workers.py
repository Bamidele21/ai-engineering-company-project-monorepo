"""Per-department worker agent: key aspects from metadata + relevant extracts."""

from __future__ import annotations

import json
from typing import Any

from data.pipelines.rfp_intake.departments import department_owner
from data.pipelines.rfp_intake.json_utils import string_list
from data.pipelines.rfp_intake.prompts import worker_messages
from data.pipelines.rfp_intake.text_utils import numbers_in


class WorkerOutputError(ValueError):
    """The worker returned a section that violates the contract."""


class InventedFigureError(WorkerOutputError):
    """The worker introduced a figure absent from its metadata and extracts."""


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _volume_figures(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    figures: dict[str, Any] = {}
    for label, raw in value.items():
        if raw is None or raw == "" or isinstance(raw, bool):
            continue
        if isinstance(raw, (int, float, str)):
            figures[str(label).strip()] = raw
    return figures


def _normalize(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise WorkerOutputError("Worker response was not a JSON object")
    summary = _clean_text(data.get("summary"))
    if not summary:
        raise WorkerOutputError("Worker response has no summary")
    return {
        "summary": summary,
        "what_nexova_needs": string_list(data.get("what_nexova_needs")),
        "volume_figures": _volume_figures(data.get("volume_figures")),
        "estimated_effort": _clean_text(data.get("estimated_effort")) or None,
        "open_questions": string_list(data.get("open_questions")),
        "source_quotes": string_list(data.get("source_quotes")),
    }


def _verbatim_quotes(quotes: list[str], extracts: list[str]) -> list[str]:
    haystack = " ".join(" ".join(extract.split()) for extract in extracts).lower()
    kept: list[str] = []
    for quote in quotes:
        normalized = " ".join(quote.split())
        if normalized and normalized.lower() in haystack and normalized not in kept:
            kept.append(normalized)
    return kept


def _figure_feedback(
    normalized: dict[str, Any],
    metadata: dict[str, Any],
    extracts: list[str],
) -> str | None:
    allowed = numbers_in(json.dumps(metadata, ensure_ascii=False))
    allowed |= numbers_in(" ".join(extracts))
    emitted_payload = {
        "summary": normalized["summary"],
        "what_nexova_needs": normalized["what_nexova_needs"],
        "volume_figures": normalized["volume_figures"],
        "estimated_effort": normalized["estimated_effort"],
        "open_questions": normalized["open_questions"],
    }
    emitted = numbers_in(json.dumps(emitted_payload, ensure_ascii=False))
    invented = sorted(emitted - allowed)
    if not invented:
        return None
    return (
        "These figures were not present in the metadata or extracts: "
        + ", ".join(invented)
        + ". Remove them or move the missing information into open_questions. "
        "Never invent figures."
    )


def run_department_worker(
    task: dict[str, Any],
    metadata: dict[str, Any],
    llm: Any,
) -> dict[str, Any]:
    """Return one department section. Raises after a failed correction retry."""

    department_id = str(task.get("department_id") or "").strip().lower()
    if department_id not in {"seleccion", "capacitacion", "soporte"}:
        raise WorkerOutputError(f"Unknown department id: {department_id}")

    extracts = [str(part) for part in task.get("extracts") or []]
    system, user = worker_messages(
        department_id,
        metadata,
        extracts,
        focus=task.get("focus"),
        question_for_owner=task.get("question_for_owner"),
    )

    data = llm.complete_json(
        purpose=f"department_worker:{department_id}",
        system=system,
        user=user,
        temperature=0.0,
        max_tokens=1_800,
    )
    normalized = _normalize(data)

    problem = _figure_feedback(normalized, metadata, extracts)
    if problem:
        data = llm.complete_json(
            purpose=f"department_worker:{department_id}",
            system=system,
            user=user,
            temperature=0.0,
            max_tokens=1_800,
            feedback=problem,
        )
        normalized = _normalize(data)
        problem = _figure_feedback(normalized, metadata, extracts)
        if problem:
            raise InventedFigureError(problem)

    return {
        "department_id": department_id,
        "owner": str(task.get("owner") or department_owner(department_id)),
        "key_aspects": {
            "summary": normalized["summary"],
            "what_nexova_needs": normalized["what_nexova_needs"],
            "volume_figures": normalized["volume_figures"],
            "estimated_effort": normalized["estimated_effort"],
            "source_quotes": _verbatim_quotes(
                normalized["source_quotes"], extracts
            ),
        },
        "open_questions": normalized["open_questions"],
        "relevant_extracts": extracts,
        "rationale": _clean_text(task.get("focus")) or None,
    }
