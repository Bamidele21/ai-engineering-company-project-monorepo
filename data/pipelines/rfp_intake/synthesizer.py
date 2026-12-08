"""Synthesizer agent: turn department sections into a Sales-facing handoff."""

from __future__ import annotations

import logging
from typing import Any

from data.pipelines.rfp_intake.departments import (
    department_name,
    department_owner,
)
from data.pipelines.rfp_intake.json_utils import string_list
from data.pipelines.rfp_intake.prompts import synthesizer_messages

logger = logging.getLogger("nexova.rfp.synthesizer")


def _ask_for_section(section: dict[str, Any]) -> str:
    key_aspects = section.get("key_aspects") or {}
    needs = string_list(key_aspects.get("what_nexova_needs"))
    if needs:
        return "; ".join(needs)
    return str(key_aspects.get("summary") or "").strip()


def deterministic_synthesis(
    metadata: dict[str, Any],
    sections: list[dict[str, Any]],
    routing_plan: dict[str, Any],
) -> dict[str, Any]:
    """A safe summary used for zero sections or unusable model output."""

    unknown = string_list(routing_plan.get("unrecognized_departments"))
    if not sections:
        return {
            "summary": (
                "No supported Nexova department was identified for this RFP. "
                "Escalate to Marcos Ibáñez (Sales Director) before proceeding."
            ),
            "what_to_ask": [],
            "coordination_notes": [
                "The document was accepted as an RFP but did not clearly request "
                "talent selection, corporate training, or customer support."
            ]
            + [f"Unrecognized request: {item}" for item in unknown],
            "unknown_departments": unknown,
        }

    asks: list[dict[str, str]] = []
    notes: list[str] = []
    for section in sections:
        department_id = str(section.get("department_id") or "")
        owner = str(section.get("owner") or department_owner(department_id))
        ask = _ask_for_section(section)
        asks.append(
            {
                "department_id": department_id,
                "owner": owner,
                "ask": ask or "Confirm the inputs listed in the department section.",
            }
        )
        for question in string_list(section.get("open_questions")):
            notes.append(f"{owner} ({department_name(department_id)}): {question}")

    client = str(metadata.get("client_name") or "the client")
    departments = ", ".join(
        f"{department_name(str(section.get('department_id') or ''))} "
        f"({section.get('owner') or department_owner(str(section.get('department_id') or ''))})"
        for section in sections
    )
    return {
        "summary": (
            f"For {client}, Sales must gather inputs from {departments}. "
            "See what_to_ask for the owner-specific requests."
        ),
        "what_to_ask": asks,
        "coordination_notes": notes + [f"Unrecognized request: {item}" for item in unknown],
        "unknown_departments": unknown,
    }


def normalize_synthesis(
    data: dict[str, Any],
    sections: list[dict[str, Any]],
    routing_plan: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Synthesizer response was not a JSON object")
    summary = str(data.get("summary") or "").strip()
    if not summary:
        raise ValueError("Synthesizer response has no summary")

    active = {str(section.get("department_id")): section for section in sections}
    asks: list[dict[str, str]] = []
    for entry in data.get("what_to_ask") or []:
        if not isinstance(entry, dict):
            continue
        department_id = str(entry.get("department_id") or "").strip().lower()
        if department_id not in active:
            continue
        owner = str(entry.get("owner") or active[department_id].get("owner") or "").strip()
        if not owner:
            owner = department_owner(department_id)
        ask = str(entry.get("ask") or "").strip()
        if ask:
            asks.append(
                {
                    "department_id": department_id,
                    "owner": owner,
                    "ask": ask,
                }
            )
    if not asks:
        raise ValueError("Synthesizer response has no usable what_to_ask entries")

    unknown = string_list(routing_plan.get("unrecognized_departments"))
    for item in string_list(data.get("unknown_departments")):
        if item not in unknown:
            unknown.append(item)

    return {
        "summary": summary,
        "what_to_ask": asks,
        "coordination_notes": string_list(data.get("coordination_notes")),
        "unknown_departments": unknown,
    }


def synthesize(
    metadata: dict[str, Any],
    sections: list[dict[str, Any]],
    routing_plan: dict[str, Any],
    llm: Any,
) -> dict[str, Any]:
    """Use the model when possible; fall back deterministically on bad output."""

    if not sections:
        return deterministic_synthesis(metadata, sections, routing_plan)

    system, user = synthesizer_messages(metadata, sections, routing_plan)
    try:
        data = llm.complete_json(
            purpose="synthesis",
            system=system,
            user=user,
            temperature=0.2,
            max_tokens=1_600,
        )
        return normalize_synthesis(data, sections, routing_plan)
    except Exception as error:  # noqa: BLE001 - fallback keeps intake truthful
        logger.warning(
            "RFP synthesizer fallback: %s: %s", type(error).__name__, error
        )
        return deterministic_synthesis(metadata, sections, routing_plan)
