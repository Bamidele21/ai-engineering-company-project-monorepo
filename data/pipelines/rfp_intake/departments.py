"""Canonical Nexova departments for the RFP intake workflow.

These identifiers, names, and owners come verbatim from RPF-BRIEFING.md §2.1.
Pure standard library so both the backend and the root-env tests can import it.
"""

from __future__ import annotations

from typing import Any, Iterable

DEPARTMENT_CATALOG: dict[str, dict[str, Any]] = {
    "seleccion": {
        "department_id": "seleccion",
        "name": "Talent Selection Operations",
        "owner": "Javier Almeida",
        "contribution": (
            "Roles to fill, estimated time-to-close, and consulting hours needed."
        ),
        "keywords": (
            "executive search",
            "headhunt",
            "headhunting",
            "selection",
            "recruit",
            "recruitment",
            "talent",
            "role",
            "position",
            "candidate",
            "shortlist",
            "búsqueda",
            "busqueda",
            "selección",
            "seleccion",
            "mandos",
            "posiciones",
            "candidato",
            "incorporación",
        ),
    },
    "capacitacion": {
        "department_id": "capacitacion",
        "name": "Corporate Training",
        "owner": "Elena Vargas",
        "contribution": (
            "Applicable training programs, duration, and delivery format."
        ),
        "keywords": (
            "training",
            "program",
            "programme",
            "workshop",
            "course",
            "leadership",
            "learning",
            "reskilling",
            "upskilling",
            "formación",
            "formacion",
            "programa",
            "liderazgo",
            "curso",
            "capacitación",
            "capacitacion",
            "taller",
        ),
    },
    "soporte": {
        "department_id": "soporte",
        "name": "Customer Support (outsourcing)",
        "owner": "Roberto Díaz",
        "contribution": (
            "Agent staffing, shifts, and the committed response SLA."
        ),
        "keywords": (
            "support",
            "support team",
            "agent",
            "24/7",
            "sla",
            "helpdesk",
            "service desk",
            "shift",
            "customer service",
            "soporte",
            "agentes",
            "turnos",
            "atención al cliente",
            "atencion al cliente",
            "incidencias",
        ),
    },
}

DEPARTMENT_IDS: tuple[str, ...] = tuple(DEPARTMENT_CATALOG)


def department_name(department_id: str) -> str:
    entry = DEPARTMENT_CATALOG.get(department_id)
    return str(entry["name"]) if entry else department_id


def department_owner(department_id: str) -> str:
    entry = DEPARTMENT_CATALOG.get(department_id)
    return str(entry["owner"]) if entry else ""


def department_keywords(department_id: str) -> tuple[str, ...]:
    entry = DEPARTMENT_CATALOG.get(department_id)
    return tuple(entry["keywords"]) if entry else ()


def is_known_department(department_id: str) -> bool:
    return department_id in DEPARTMENT_CATALOG


def split_known(ids: Iterable[str]) -> tuple[list[str], list[str]]:
    """Return (known, unknown) while preserving order and removing duplicates."""

    known: list[str] = []
    unknown: list[str] = []
    for department_id in ids:
        value = str(department_id).strip().lower()
        if not value:
            continue
        if value in DEPARTMENT_CATALOG:
            if value not in known:
                known.append(value)
        elif value not in unknown:
            unknown.append(value)
    return known, unknown


def ordered_department_ids(ids: Iterable[str]) -> list[str]:
    """Keep catalog order (seleccion, capacitacion, soporte), unknowns last."""

    present = {str(value).strip().lower() for value in ids}
    ordered = [department_id for department_id in DEPARTMENT_IDS if department_id in present]
    ordered.extend(sorted(present - set(DEPARTMENT_IDS)))
    return ordered


def normalize_hq(raw: str | None) -> tuple[str, str | None]:
    """Map free-form headquarters text to the briefing's Spain/Miami rule."""

    text = (raw or "").strip().lower()
    if not text:
        return "unknown", None
    spain_terms = (
        "spain",
        "españa",
        "espana",
        "madrid",
        "barcelona",
        "valencia",
        "seville",
        "sevilla",
        "bilbao",
    )
    miami_terms = (
        "miami",
        "florida",
        "usa",
        "u.s.",
        "united states",
        "america",
        "nyc",
        "new york",
        "california",
    )
    if any(term in text for term in spain_terms):
        return "spain", "EUR"
    if any(term in text for term in miami_terms):
        return "miami", "USD"
    return "unknown", None


def currency_for_hq(client_hq: str | None) -> str | None:
    normalized, currency = normalize_hq(client_hq)
    return currency if normalized != "unknown" else None
