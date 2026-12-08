"""Unit tests for deterministic department extract selection."""

from __future__ import annotations

from data.pipelines.rfp_intake.extract import (
    filter_unsupported_departments,
    select_department_extracts,
)

MARKDOWN = """
Our leadership training program must reach 40 managers every quarter.

We need a partner to design and deliver the workshops in a blended format.

We also need five mid-management roles filled within three weeks.

The support team currently handles incidents by email only.
"""


def test_relevant_paragraph_is_selected_for_capacitacion():
    extracts = select_department_extracts(MARKDOWN, ["capacitacion"])["capacitacion"]
    assert extracts
    assert any("training program" in paragraph for paragraph in extracts)
    assert all(paragraph in MARKDOWN for paragraph in extracts)


def test_no_keyword_match_falls_back_to_bounded_context():
    extracts = select_department_extracts("A plain document without service keywords.", ["soporte"])
    assert extracts["soporte"]
    assert extracts["soporte"][0] == "A plain document without service keywords."


def test_empty_document_yields_no_extracts():
    assert select_department_extracts("", ["seleccion"]) == {"seleccion": []}


def test_unknown_department_yields_no_extracts():
    assert select_department_extracts(MARKDOWN, ["legal"]) == {"legal": []}


def test_filter_unsupported_departments_keeps_only_evidence():
    kept, dropped = filter_unsupported_departments(
        "We need 12 support agents covering 24/7.",
        ["seleccion", "capacitacion", "soporte"],
    )
    assert kept == ["soporte"]
    assert dropped == ["seleccion", "capacitacion"]
