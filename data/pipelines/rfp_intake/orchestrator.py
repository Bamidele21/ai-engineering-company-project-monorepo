"""Orchestrator agent: choose only the departments the RFP actually needs."""

from __future__ import annotations

from typing import Any

from data.pipelines.rfp_intake.departments import (
    DEPARTMENT_CATALOG,
    DEPARTMENT_IDS,
    department_keywords,
    ordered_department_ids,
    split_known,
)
from data.pipelines.rfp_intake.extract import (
    filter_unsupported_departments,
    keyword_hits,
    select_department_extracts,
)
from data.pipelines.rfp_intake.json_utils import string_list
from data.pipelines.rfp_intake.prompts import orchestrator_messages


class OrchestrationError(ValueError):
    """The orchestrator returned a plan that violates the contract."""


def infer_departments(
    markdown: str,
    metadata: dict[str, Any],
    classification: dict[str, Any],
) -> list[str]:
    """Deterministic fallback when the model returns no usable department id."""

    candidates: set[str] = set()
    for value in classification.get("detected_services") or []:
        value = str(value).strip().lower()
        if value in DEPARTMENT_IDS:
            candidates.add(value)

    labels = " ".join(str(item) for item in metadata.get("services_requested") or [])
    labels_lower = labels.lower()
    for department_id in DEPARTMENT_IDS:
        if keyword_hits(markdown, department_id) > 0:
            candidates.add(department_id)
        if any(keyword in labels_lower for keyword in department_keywords(department_id)):
            candidates.add(department_id)
    return ordered_department_ids(candidates)


def plan_departments(
    markdown: str,
    metadata: dict[str, Any],
    classification: dict[str, Any],
    llm: Any,
) -> dict[str, Any]:
    """Return routing_plan with one task per active department."""

    system, user = orchestrator_messages(markdown, metadata)
    data = llm.complete_json(
        purpose="orchestration",
        system=system,
        user=user,
        temperature=0.0,
        max_tokens=1_600,
    )

    raw_departments = data.get("departments")
    if not isinstance(raw_departments, list):
        raise OrchestrationError("Orchestrator response has no departments list")

    entry_map: dict[str, dict[str, Any]] = {}
    requested: list[str] = []
    for entry in raw_departments:
        if not isinstance(entry, dict):
            continue
        department_id = str(entry.get("department_id") or "").strip().lower()
        if department_id:
            requested.append(department_id)
            entry_map[department_id] = entry

    known, unknown = split_known(requested)
    unrecognized = string_list(data.get("unrecognized_departments")) + unknown

    if not known:
        known = infer_departments(markdown, metadata, classification)

    # Never activate all three purely by default: drop any department with no
    # keyword evidence in the document and record the adjustment.
    if set(known) == set(DEPARTMENT_IDS):
        kept, dropped = filter_unsupported_departments(markdown, known)
        if dropped:
            unrecognized.extend(
                f"no document evidence for department: {department_id}"
                for department_id in dropped
            )
            known = kept

    known = ordered_department_ids(known)
    extracts = select_department_extracts(markdown, known)

    tasks: list[dict[str, Any]] = []
    for department_id in known:
        entry = entry_map.get(department_id, {})
        catalog = DEPARTMENT_CATALOG[department_id]
        tasks.append(
            {
                "department_id": department_id,
                "name": catalog["name"],
                "owner": catalog["owner"],
                "focus": str(entry.get("focus") or catalog["contribution"]).strip(),
                "question_for_owner": str(
                    entry.get("question_for_owner") or ""
                ).strip(),
                "extracts": extracts.get(department_id, []),
            }
        )

    rationale = str(data.get("rationale") or "").strip()
    if not rationale:
        rationale = (
            "Active departments: " + ", ".join(known) if known else "No supported department identified."
        )

    deduped: list[str] = []
    for item in unrecognized:
        if item and item not in deduped:
            deduped.append(item)

    return {
        "departments": tasks,
        "unrecognized_departments": deduped,
        "rationale": rationale,
    }
