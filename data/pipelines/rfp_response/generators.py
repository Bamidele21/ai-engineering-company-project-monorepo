"""Per-department proposal generators.

Each department has its own public generator with its own prompt/template; the
shared helper only handles JSON validation and the one semantic repair retry.
"""

from __future__ import annotations

from typing import Any

from data.pipelines.rfp_response.models import DraftError, SectionDraft, normalize_draft
from data.pipelines.rfp_response.prompts import generator_messages

_GENERATOR_MAX_TOKENS = 2_400
_GENERATOR_TEMPERATURE = 0.3
_REPAIR_FEEDBACK = (
    "Your previous response was invalid. Return a single JSON object with a "
    "non-empty string field `content_markdown` and a list of strings field "
    "`open_questions`. No prose, no code fences."
)


def _generate_section(
    department_id: str,
    metadata: dict[str, Any],
    department: dict[str, Any],
    *,
    llm: Any,
    attempt: int = 1,
    previous_draft: str | None = None,
    feedback: str | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> SectionDraft:
    system, user = generator_messages(
        department_id,
        metadata,
        department,
        attempt=attempt,
        previous_draft=previous_draft,
        feedback=feedback,
        knowledge=knowledge,
    )
    purpose = f"rfp_response:{department_id}"

    data = llm.complete_json(
        purpose=purpose,
        system=system,
        user=user,
        temperature=_GENERATOR_TEMPERATURE,
        max_tokens=_GENERATOR_MAX_TOKENS,
    )
    try:
        return normalize_draft(data)
    except DraftError:
        data = llm.complete_json(
            purpose=purpose,
            system=system,
            user=user,
            temperature=0.0,
            max_tokens=_GENERATOR_MAX_TOKENS,
            feedback=_REPAIR_FEEDBACK,
        )
        return normalize_draft(data)


def generate_seleccion(
    metadata: dict[str, Any],
    department: dict[str, Any],
    *,
    llm: Any,
    attempt: int = 1,
    previous_draft: str | None = None,
    feedback: str | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> SectionDraft:
    return _generate_section(
        "seleccion",
        metadata,
        department,
        llm=llm,
        attempt=attempt,
        previous_draft=previous_draft,
        feedback=feedback,
        knowledge=knowledge,
    )


def generate_capacitacion(
    metadata: dict[str, Any],
    department: dict[str, Any],
    *,
    llm: Any,
    attempt: int = 1,
    previous_draft: str | None = None,
    feedback: str | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> SectionDraft:
    return _generate_section(
        "capacitacion",
        metadata,
        department,
        llm=llm,
        attempt=attempt,
        previous_draft=previous_draft,
        feedback=feedback,
        knowledge=knowledge,
    )


def generate_soporte(
    metadata: dict[str, Any],
    department: dict[str, Any],
    *,
    llm: Any,
    attempt: int = 1,
    previous_draft: str | None = None,
    feedback: str | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> SectionDraft:
    return _generate_section(
        "soporte",
        metadata,
        department,
        llm=llm,
        attempt=attempt,
        previous_draft=previous_draft,
        feedback=feedback,
        knowledge=knowledge,
    )


GENERATORS = {
    "seleccion": generate_seleccion,
    "capacitacion": generate_capacitacion,
    "soporte": generate_soporte,
}


def generate_section(
    department_id: str,
    metadata: dict[str, Any],
    department: dict[str, Any],
    *,
    llm: Any,
    attempt: int = 1,
    previous_draft: str | None = None,
    feedback: str | None = None,
    knowledge: list[dict[str, Any]] | None = None,
) -> SectionDraft:
    generator = GENERATORS.get(str(department_id).strip().lower())
    if generator is None:
        raise DraftError(f"Unknown department id: {department_id}")
    return generator(
        metadata,
        department,
        llm=llm,
        attempt=attempt,
        previous_draft=previous_draft,
        feedback=feedback,
        knowledge=knowledge,
    )


__all__ = [
    "GENERATORS",
    "generate_capacitacion",
    "generate_section",
    "generate_seleccion",
    "generate_soporte",
]
