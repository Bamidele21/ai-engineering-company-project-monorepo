"""Pure tests for deterministic final-document synthesis."""

from __future__ import annotations

import pytest

from data.pipelines.rfp_approval.final_document import (
    FinalDocumentError,
    build_final_document,
)

EU_METADATA = {
    "client_name": "Vantex Retail Group",
    "client_hq": "spain",
    "currency": "EUR",
    "volume": {"roles": 5, "participants": 40},
}

EU_HANDOFF = {
    "schema": "rfp_response.handoff.v1",
    "ticket_id": "ticket-1",
    "rfp_id": "NXV-RFP-1",
    "client": {
        "client_name": "Vantex Retail Group",
        "client_hq": "spain",
        "currency": "EUR",
    },
    "metadata": EU_METADATA,
    "departments": [
        {"department_id": "seleccion"},
        {"department_id": "capacitacion"},
    ],
}

SELECCION = {
    "department_id": "seleccion",
    "department_name": "Talent Selection Operations",
    "owner": "Javier Almeida",
    "draft_content": (
        "We will fill the 5 mid-management roles. We commit to a time-to-close "
        "of 20 business days. All Nexova engagements include our standard 90-day "
        "satisfaction guarantee. Pricing is quoted in EUR."
    ),
    "approval_status": "approved",
    "outcome": "approved",
    "review_status": "passed",
    "approver": "Javier Almeida",
    "approved_at": "2026-12-08T10:00:00+00:00",
    "evaluation_result": {"overall_pass": True},
    "open_questions": [],
    "key_aspects": {"summary": "executive search for mid-management roles"},
}

CAPACITACION = {
    "department_id": "capacitacion",
    "department_name": "Corporate Training",
    "owner": "Elena Vargas",
    "draft_content": (
        "The leadership program runs for 8 weeks. All Nexova engagements include "
        "our standard 90-day satisfaction guarantee. Pricing is quoted in EUR."
    ),
    "approval_status": "approved",
    "outcome": "approved",
    "review_status": "passed",
    "approver": "Elena Vargas",
    "approved_at": "2026-12-08T10:05:00+00:00",
    "evaluation_result": {"overall_pass": True},
    "open_questions": [],
}


def test_builds_document_from_all_approved_sections() -> None:
    document = build_final_document(EU_HANDOFF, [CAPACITACION, SELECCION])
    assert document["currency"] == "EUR"
    assert document["ticket_id"] == "ticket-1"
    assert [section["department_id"] for section in document["sections"]] == [
        "seleccion",
        "capacitacion",
    ]
    text = document["content_markdown"]
    assert "# Pricing proposal — Vantex Retail Group" in text
    assert "**Currency:** EUR" in text
    assert "## Talent Selection Operations — approved by Javier Almeida" in text
    assert "90-day satisfaction guarantee" in text
    assert "20 business days" in text


def test_missing_active_department_blocks_the_document() -> None:
    with pytest.raises(FinalDocumentError):
        build_final_document(EU_HANDOFF, [SELECCION])


def test_unapproved_section_blocks_the_document() -> None:
    pending = {**SELECCION, "approval_status": "needs_human_review"}
    with pytest.raises(FinalDocumentError):
        build_final_document(EU_HANDOFF, [pending, CAPACITACION])


def test_wrong_currency_blocks_the_document() -> None:
    wrong = {
        **CAPACITACION,
        "draft_content": CAPACITACION["draft_content"].replace("EUR", "USD"),
    }
    with pytest.raises(FinalDocumentError):
        build_final_document(EU_HANDOFF, [SELECCION, wrong])


def test_unrealistic_executive_ttc_blocks_the_document() -> None:
    fast = {
        **SELECCION,
        "draft_content": SELECCION["draft_content"].replace(
            "20 business days", "10 business days"
        ),
    }
    with pytest.raises(FinalDocumentError):
        build_final_document(EU_HANDOFF, [fast, CAPACITACION])


def test_footer_adds_the_guarantee_when_a_section_omits_it() -> None:
    missing_guarantee = {
        **CAPACITACION,
        "draft_content": "The leadership program runs for 8 weeks. Pricing is quoted in EUR.",
    }
    document = build_final_document(EU_HANDOFF, [SELECCION, missing_guarantee])
    assert "90-day satisfaction guarantee" in document["content_markdown"]


def test_support_footer_adds_the_24h_sla_when_omitted() -> None:
    handoff = {
        **EU_HANDOFF,
        "client": {"client_name": "NubeSoft", "client_hq": "miami", "currency": "USD"},
        "metadata": {
            "client_name": "NubeSoft",
            "client_hq": "miami",
            "currency": "USD",
            "volume": {"agents": 12},
        },
        "departments": [{"department_id": "soporte"}],
    }
    soporte = {
        "department_id": "soporte",
        "department_name": "Customer Support (outsourcing)",
        "owner": "Roberto Díaz",
        "draft_content": "We assign 12 agents. Pricing is quoted in USD.",
        "approval_status": "approved",
        "approver": "Roberto Díaz",
        "evaluation_result": {"overall_pass": False},
        "open_questions": [],
    }
    document = build_final_document(handoff, [soporte])
    assert "24-hour response SLA" in document["content_markdown"]
    assert "90-day satisfaction guarantee" in document["content_markdown"]


def test_conflicting_support_sla_blocks_the_document() -> None:
    handoff = {
        **EU_HANDOFF,
        "client": {"client_name": "NubeSoft", "client_hq": "miami", "currency": "USD"},
        "metadata": {
            "client_name": "NubeSoft",
            "client_hq": "miami",
            "currency": "USD",
            "volume": {"agents": 12},
        },
        "departments": [{"department_id": "soporte"}],
    }
    soporte = {
        "department_id": "soporte",
        "department_name": "Customer Support (outsourcing)",
        "owner": "Roberto Díaz",
        "draft_content": (
            "We assign 12 agents and commit to a 48-hour response SLA. Pricing is "
            "quoted in USD."
        ),
        "approval_status": "approved",
        "approver": "Roberto Díaz",
        "evaluation_result": {"overall_pass": True},
        "open_questions": [],
    }
    with pytest.raises(FinalDocumentError):
        build_final_document(handoff, [soporte])
