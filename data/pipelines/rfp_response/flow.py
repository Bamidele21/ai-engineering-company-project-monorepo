"""Public entrypoint for the DB-free RFP response pipeline."""

from __future__ import annotations

import time
from typing import Any

from data.pipelines.rfp_intake.departments import DEPARTMENT_IDS
from data.pipelines.rfp_intake.llm import get_llm
from data.pipelines.rfp_response import settings
from data.pipelines.rfp_response.graph import (
    ResponseInputError,
    ResponseResultError,
    build_graph,
)

INTAKE_HANDOFF_SCHEMA = "rfp_intake.handoff.v1"


def validate_intake_handoff(handoff: Any) -> dict[str, Any]:
    """Validate the Part 1 contract before any agent runs."""

    if not isinstance(handoff, dict):
        raise ResponseInputError("The Part 1 handoff is not an object")
    if handoff.get("schema") != INTAKE_HANDOFF_SCHEMA:
        raise ResponseInputError(
            "Unsupported intake handoff schema: "
            f"{handoff.get('schema')!r}; expected {INTAKE_HANDOFF_SCHEMA!r}"
        )
    ticket_id = str(handoff.get("ticket_id") or "").strip()
    if not ticket_id:
        raise ResponseInputError("The Part 1 handoff has no ticket_id")
    metadata = handoff.get("metadata")
    if not isinstance(metadata, dict) or not metadata:
        raise ResponseInputError("The Part 1 handoff has no metadata")
    entries = handoff.get("departments")
    if not isinstance(entries, list):
        raise ResponseInputError("The Part 1 handoff has no departments list")

    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ResponseInputError("The Part 1 handoff has a malformed department entry")
        department_id = str(entry.get("department_id") or "").strip().lower()
        if department_id not in DEPARTMENT_IDS:
            raise ResponseInputError(f"Unknown department id: {department_id}")
        if department_id in seen:
            raise ResponseInputError(f"Duplicate department: {department_id}")
        seen.add(department_id)
        normalized.append(
            {
                "department_id": department_id,
                "owner": str(entry.get("owner") or ""),
                "key_aspects": dict(entry.get("key_aspects") or {}),
                "open_questions": list(entry.get("open_questions") or []),
            }
        )

    return {
        "schema": INTAKE_HANDOFF_SCHEMA,
        "ticket_id": ticket_id,
        "rfp_id": str(handoff.get("rfp_id") or ""),
        "metadata": dict(metadata),
        "departments": normalized,
    }


def _validate_result(
    result: Any, expected_departments: list[str]
) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ResponseResultError("The response graph produced no result")
    sections = result.get("sections")
    if not isinstance(sections, list):
        raise ResponseResultError("The response graph produced no sections list")

    actual = [str(section.get("department_id") or "") for section in sections]
    expected_ordered = [d for d in DEPARTMENT_IDS if d in expected_departments]
    if actual != expected_ordered:
        raise ResponseResultError(
            "Response sections do not match the active departments: "
            f"expected {expected_ordered}, got {actual}"
        )
    for section in sections:
        if not isinstance(section, dict):
            raise ResponseResultError("The response graph produced a malformed section")
        if not isinstance(section.get("evaluation_result"), dict):
            raise ResponseResultError(
                f"Section {section.get('department_id')} has no EvaluationResult"
            )
        if section.get("review_status") not in {"passed", "needs_human_review"}:
            raise ResponseResultError(
                f"Section {section.get('department_id')} has an invalid review_status"
            )
    return result


def run_response_pipeline(
    intake_handoff: dict[str, Any],
    *,
    llm: Any | None = None,
    progress: Any | None = None,
    retrieve_fn: Any | None = None,
    max_attempts: int | None = None,
    deadline_seconds: int | None = None,
) -> dict[str, Any]:
    """Run prepare -> per-section generator/evaluator loops -> collect."""

    handoff = validate_intake_handoff(intake_handoff)
    resolved_llm = llm if llm is not None else get_llm()
    attempts = settings.max_attempts() if max_attempts is None else max(1, int(max_attempts))
    budget = settings.deadline_seconds() if deadline_seconds is None else max(1, int(deadline_seconds))
    deadline_at = time.monotonic() + budget

    initial = {
        "ticket_id": handoff["ticket_id"],
        "rfp_id": handoff["rfp_id"],
        "handoff": dict(handoff),
        "metadata": dict(handoff["metadata"]),
        "departments": [],
        "max_attempts": attempts,
        "deadline_at": deadline_at,
    }
    graph = build_graph(resolved_llm, progress=progress, retrieve_fn=retrieve_fn)
    final = graph.invoke(
        initial,
        config={
            "recursion_limit": 20,
            "max_concurrency": settings.max_concurrency(),
        },
    )
    expected = [entry["department_id"] for entry in handoff["departments"]]
    return _validate_result(final.get("result"), expected)


__all__ = [
    "INTAKE_HANDOFF_SCHEMA",
    "ResponseInputError",
    "ResponseResultError",
    "run_response_pipeline",
    "validate_intake_handoff",
]
