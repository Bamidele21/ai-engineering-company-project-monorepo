"""Pure tests for the Part 3 deterministic arbitration rules."""

from __future__ import annotations

from data.pipelines.rfp_approval.arbitration import (
    ARBITER_MARCOS,
    ARBITER_ROBERTO,
    TRIGGER_CURRENCY,
    TRIGGER_SLA,
    TRIGGER_TTC,
    conflicts_for_department,
    detect_conflicts,
    escalation_outcome,
    expected_currency,
    section_facts,
    training_start_business_days,
)

EU_METADATA = {
    "client_name": "Vantex Retail Group",
    "client_hq": "spain",
    "currency": "EUR",
    "volume": {"roles": 5, "participants": 40},
}
US_METADATA = {
    "client_name": "NubeSoft",
    "client_hq": "miami",
    "currency": "USD",
    "volume": {"agents": 12},
}


def section(
    department_id: str,
    draft: str,
    *,
    ttc: float | None = None,
    training_weeks: float | None = None,
    sla: int | None = None,
    exec_search: bool = False,
    violations: list[dict[str, str]] | None = None,
    key_aspects: dict | None = None,
) -> dict:
    commitments = {
        "currency": "EUR",
        "time_to_close_business_days": ttc,
        "training_weeks": training_weeks,
        "response_sla_hours": sla,
    }
    return {
        "department_id": department_id,
        "owner": department_id,
        "draft_content": draft,
        "key_aspects": key_aspects or ({"summary": "executive search"} if exec_search else {}),
        "commitments": commitments,
        "evaluation_result": {
            "overall_pass": not violations,
            "compliance": {
                "pass": not violations,
                "violations": violations or [],
                "commitments": commitments,
            },
        },
    }


COMPLIANT_SELECCION = (
    "We will fill the 5 mid-management roles. We commit to a time-to-close of "
    "20 business days. All Nexova engagements include our standard 90-day "
    "satisfaction guarantee. Pricing is quoted in EUR."
)
COMPLIANT_CAPACITACION = (
    "The leadership program runs for 8 weeks and starts in 6 weeks. All Nexova "
    "engagements include our standard 90-day satisfaction guarantee. Pricing is "
    "quoted in EUR."
)


def test_expected_currency_follows_headquarters() -> None:
    assert expected_currency(EU_METADATA) == "EUR"
    assert expected_currency(US_METADATA) == "USD"
    assert expected_currency({"client_hq": "unknown"}) is None


def test_training_start_extraction_english_and_spanish() -> None:
    assert training_start_business_days("The program starts in 4 weeks.") == 20
    assert training_start_business_days("Training begins within the first 3 weeks.") == 15
    assert training_start_business_days("El programa comienza en 2 semanas.") == 10
    assert training_start_business_days("No schedule is stated.") is None


def test_no_conflicts_for_a_compliant_seleccion_and_capacitacion() -> None:
    sections = [
        section("seleccion", COMPLIANT_SELECCION, ttc=20, exec_search=True),
        section("capacitacion", COMPLIANT_CAPACITACION, training_weeks=8),
    ]
    assert detect_conflicts(sections, EU_METADATA) == []


def test_currency_mismatch_fires_on_a_foreign_currency() -> None:
    sections = [
        section(
            "seleccion",
            COMPLIANT_SELECCION + " The fee is 10,000 USD.",
            ttc=20,
            exec_search=True,
        ),
        section("capacitacion", COMPLIANT_CAPACITACION, training_weeks=8),
    ]
    conflicts = detect_conflicts(sections, EU_METADATA)
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict["trigger_id"] == TRIGGER_CURRENCY
    assert conflict["arbiter"] == ARBITER_MARCOS
    assert conflict["affected_departments"] == ["seleccion"]
    assert "EUR" in conflicts_for_department(conflicts, "seleccion")[0]["feedback"]
    assert escalation_outcome(conflicts, "seleccion") == "rejected"


def test_currency_disagreement_when_hq_is_unknown() -> None:
    sections = [
        section("seleccion", "The fee is 10,000 EUR."),
        section("capacitacion", "The fee is 12,000 USD."),
    ]
    conflicts = detect_conflicts(
        sections, {"client_name": "Unknown", "client_hq": "unknown"}
    )
    assert [item["trigger_id"] for item in conflicts] == [TRIGGER_CURRENCY]
    assert conflicts[0]["details"]["expected_currency"] is None


def test_support_sla_missing_fires_and_present_does_not() -> None:
    missing = section("soporte", "We staff the support desk with 12 agents.", sla=None)
    conflicts = detect_conflicts([missing], US_METADATA)
    assert [item["trigger_id"] for item in conflicts] == [TRIGGER_SLA]
    assert conflicts[0]["arbiter"] == ARBITER_ROBERTO
    assert escalation_outcome(conflicts, "soporte") == "needs_human_review"

    present = section(
        "soporte",
        "We staff the support desk with 12 agents and commit to a 24-hour "
        "response SLA for every support ticket.",
        sla=24,
    )
    assert detect_conflicts([present], US_METADATA) == []


def test_support_compliance_violation_triggers_even_without_commitment() -> None:
    violated = section(
        "soporte",
        "We staff the support desk with 12 agents.",
        sla=24,
        violations=[{"rule_id": "support-24h-response-sla", "message": "missing"}],
    )
    conflicts = detect_conflicts([violated], US_METADATA)
    assert [item["trigger_id"] for item in conflicts] == [TRIGGER_SLA]


def test_ttc_below_fifteen_business_days_for_executive_search() -> None:
    sections = [
        section(
            "seleccion",
            COMPLIANT_SELECCION.replace("20 business days", "10 business days"),
            ttc=10,
            exec_search=True,
        ),
        section("capacitacion", COMPLIANT_CAPACITACION, training_weeks=8),
    ]
    conflicts = detect_conflicts(sections, EU_METADATA)
    ttc_conflicts = [item for item in conflicts if item["trigger_id"] == TRIGGER_TTC]
    assert len(ttc_conflicts) == 1
    assert ttc_conflicts[0]["affected_departments"] == ["seleccion"]
    assert "15 business days" in ttc_conflicts[0]["feedback"]["seleccion"]
    assert ttc_conflicts[0]["arbiter"] == ARBITER_MARCOS


def test_training_starting_before_selection_close() -> None:
    sections = [
        section("seleccion", COMPLIANT_SELECCION, ttc=30, exec_search=True),
        section(
            "capacitacion",
            "The leadership program starts in 3 weeks and runs for 8 weeks. All "
            "Nexova engagements include our standard 90-day satisfaction "
            "guarantee. Pricing is quoted in EUR.",
            training_weeks=8,
        ),
    ]
    conflicts = detect_conflicts(sections, EU_METADATA)
    ttc_conflicts = [item for item in conflicts if item["trigger_id"] == TRIGGER_TTC]
    assert len(ttc_conflicts) == 1
    assert ttc_conflicts[0]["affected_departments"] == ["capacitacion"]
    assert "cannot start before" in ttc_conflicts[0]["feedback"]["capacitacion"]


def test_training_window_ending_before_selection_close_uses_duration_fallback() -> None:
    sections = [
        section("seleccion", COMPLIANT_SELECCION, ttc=50, exec_search=True),
        section("capacitacion", COMPLIANT_CAPACITACION, training_weeks=4),
    ]
    conflicts = detect_conflicts(sections, EU_METADATA)
    ttc_conflicts = [item for item in conflicts if item["trigger_id"] == TRIGGER_TTC]
    assert len(ttc_conflicts) == 1
    assert ttc_conflicts[0]["affected_departments"] == ["capacitacion"]


def test_missing_figures_do_not_invent_conflicts() -> None:
    sections = [
        section("seleccion", "Roles and timing will be confirmed.", ttc=None),
        section("capacitacion", "Training details to be confirmed.", training_weeks=None),
    ]
    assert detect_conflicts(sections, EU_METADATA) == []


def test_section_facts_uses_structured_commitments() -> None:
    facts = section_facts(
        section("seleccion", COMPLIANT_SELECCION, ttc=20, exec_search=True),
        EU_METADATA,
    )
    assert facts["time_to_close_business_days"] == 20
    assert facts["is_exec_search"] is True
    assert facts["currencies"] == {"EUR"}
