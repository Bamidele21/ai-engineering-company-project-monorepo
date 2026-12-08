"""Compliance tests, including the required BRIEFING-anchored failure case."""

from __future__ import annotations

from data.pipelines.rfp_response.compliance import (
    RULE_ANONYMIZED,
    RULE_CURRENCY,
    RULE_EXEC_TTC,
    RULE_SATISFACTION,
    RULE_SUPPORT_SLA,
    RULE_VOLUMES,
    evaluate_compliance,
)

SPAIN = {
    "client_name": "Vantex Retail Group",
    "client_hq": "spain",
    "currency": "EUR",
    "services_requested": ["executive search"],
    "volume": {"roles": 5},
}
MIAMI = {
    "client_name": "NubeSoft",
    "client_hq": "miami",
    "currency": "USD",
    "services_requested": ["customer support"],
    "volume": {"agents": 12},
}
SELECTION = {
    "summary": "Executive search for 5 mid-management roles.",
    "volume_figures": {"roles": 5},
}

GOOD_SELECTION = """\
## Talent Selection - Vantex Retail Group
We will fill 5 mid-management roles through executive search. Our delivery is an
average of 8 weeks (40 business days); we never commit to a time-to-close
shorter than 15 business days. Consulting effort is 60 hours. Our fee is 22% of
gross annual salary, invoiced in EUR. All Nexova engagements include our
standard 90-day satisfaction guarantee. We previously supported a retail-sector
client.
"""

GOOD_SUPPORT = """\
## Customer Support - NubeSoft
We will staff 12 agents across 24/7 shifts. We commit to a 24-hour response SLA
for every support ticket. Pricing is 1,800 USD per agent per month. All Nexova
engagements include our standard 90-day satisfaction guarantee. We previously
supported a SaaS-sector client.
"""


def _rules(result):
    return {violation["rule_id"] for violation in result["violations"]}


def test_good_spain_selection_passes_every_rule():
    result = evaluate_compliance(
        GOOD_SELECTION,
        department_id="seleccion",
        metadata=SPAIN,
        key_aspects=SELECTION,
    )
    assert result["pass"] is True
    assert RULE_SATISFACTION in result["rule_ids"]
    assert RULE_CURRENCY in result["rule_ids"]
    assert RULE_EXEC_TTC in result["rule_ids"]


def test_good_miami_support_passes_with_the_24h_sla():
    result = evaluate_compliance(
        GOOD_SUPPORT,
        department_id="soporte",
        metadata=MIAMI,
        key_aspects={"summary": "24/7 support with 12 agents."},
    )
    assert result["pass"] is True
    assert RULE_SUPPORT_SLA in result["rule_ids"]


def test_briefing_anchored_failure_spain_usd_and_ten_business_days():
    """One fixture, one fail assertion tied to RPF-BRIEFING.md §5."""

    bad = """\
## Talent Selection - Vantex Retail Group
We will fill 5 roles and commit to a 10 business days time-to-close. Our fee is
4,500 USD.
"""
    result = evaluate_compliance(
        bad,
        department_id="seleccion",
        metadata=SPAIN,
        key_aspects=SELECTION,
    )
    assert result["pass"] is False
    assert {RULE_CURRENCY, RULE_EXEC_TTC, RULE_SATISFACTION}.issubset(_rules(result))


def test_support_sla_alone_is_not_enough():
    draft = (
        "We provide 24/7 coverage for 12 agents. All Nexova engagements include our "
        "standard 90-day satisfaction guarantee. Pricing is 1,800 USD per agent per month."
    )
    result = evaluate_compliance(
        draft,
        department_id="soporte",
        metadata=MIAMI,
        key_aspects={"summary": "24/7 support with 12 agents."},
    )
    assert result["pass"] is False
    assert RULE_SUPPORT_SLA in _rules(result)


def test_invented_volume_is_rejected():
    draft = (
        "We will staff 20 agents. We commit to a 24-hour response SLA. Pricing is "
        "1,800 USD per agent per month. All Nexova engagements include our standard "
        "90-day satisfaction guarantee."
    )
    result = evaluate_compliance(
        draft,
        department_id="soporte",
        metadata=MIAMI,
        key_aspects={"summary": "Support with 12 agents."},
    )
    assert result["pass"] is False
    assert RULE_VOLUMES in _rules(result)


def test_price_basis_with_only_a_volume_is_not_an_unpriced_amount():
    draft = """\
## Corporate Training - Vantex Retail Group
We will deliver an 8-week leadership programme for 40 participants. La tarifa
se basará en la duración y el alcance acordados para 40 participantes. All
Nexova engagements include our standard 90-day satisfaction guarantee.
"""
    result = evaluate_compliance(
        draft,
        department_id="capacitacion",
        metadata={
            "client_name": "Vantex Retail Group",
            "client_hq": "spain",
            "currency": "EUR",
            "volume": {"training_participants": 40},
        },
        key_aspects={"volume_figures": {"training_participants": 40}},
    )
    assert RULE_CURRENCY not in _rules(result)


def test_pricing_tier_wording_is_not_an_invented_volume():
    draft = """\
## Corporate Training - Vantex Retail Group
We will deliver an 8-week leadership programme in a hybrid format for 40
participants. The reference tiers cover groups of up to 15 people; this cohort
requires a custom quote. The programme fee is to be confirmed in EUR by Sales
and Finance. All Nexova engagements include our standard 90-day satisfaction
guarantee.
"""
    result = evaluate_compliance(
        draft,
        department_id="capacitacion",
        metadata={
            "client_name": "Vantex Retail Group",
            "client_hq": "spain",
            "currency": "EUR",
            "volume": {"training_participants": 40},
        },
        key_aspects={"volume_figures": {"training_participants": 40}},
    )
    assert result["pass"] is True
    assert RULE_VOLUMES not in _rules(result)


def test_named_reference_is_rejected():
    draft = """\
## Talent Selection - Vantex Retail Group
We will fill 5 mid-management roles. We never commit to a time-to-close shorter
than 15 business days. Our fee is 22% of gross annual salary, invoiced in EUR.
All Nexova engagements include our standard 90-day satisfaction guarantee.
Our client Zara can confirm our delivery quality.
"""
    result = evaluate_compliance(
        draft,
        department_id="seleccion",
        metadata=SPAIN,
        key_aspects=SELECTION,
    )
    assert result["pass"] is False
    assert RULE_ANONYMIZED in _rules(result)


def test_unknown_hq_must_not_quote_currency():
    metadata = {**SPAIN, "client_hq": "unknown", "currency": None}
    draft = GOOD_SELECTION.replace("invoiced in EUR", "invoiced in USD")
    result = evaluate_compliance(
        draft,
        department_id="seleccion",
        metadata=metadata,
        key_aspects=SELECTION,
    )
    assert result["pass"] is False
    assert RULE_CURRENCY in _rules(result)


def test_exec_ttc_rule_is_not_applicable_outside_selection():
    result = evaluate_compliance(
        GOOD_SUPPORT,
        department_id="soporte",
        metadata=MIAMI,
        key_aspects={"summary": "Support with 12 agents."},
    )
    assert RULE_EXEC_TTC not in result["rule_ids"]
