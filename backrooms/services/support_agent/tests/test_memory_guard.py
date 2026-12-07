"""Guard tests: only BRIEFING-eligible facts may enter memory."""

from __future__ import annotations

from services.support_agent.memory.guard import evaluate, normalize_text


def test_allows_a_corrected_escalation_procedure():
    result = evaluate(
        "Payroll tickets for retail clients now resolve in 24 hours, not 48.",
        "corrected_escalation_procedure",
        "support_outsourcing",
    )

    assert result.allowed is True


def test_blocks_candidate_personal_data():
    result = evaluate(
        "Interview notes for the candidate mention a strong rating.",
        "client_preference",
        "headhunting",
    )

    assert result.allowed is False
    assert result.reason == "candidate_personal_data"


def test_blocks_salary_and_negotiation():
    result = evaluate(
        "The negotiated salary for the candidate is 60k.",
        "incident_pattern",
        "headhunting",
    )

    assert result.allowed is False
    assert result.reason == "salary_or_negotiation"


def test_blocks_commercial_terms():
    result = evaluate(
        "The 8-week training now costs 6,000 USD.",
        "client_preference",
        "corporate_training",
    )

    assert result.allowed is False
    assert result.reason == "commercial_terms"


def test_blocks_one_off_correction():
    result = evaluate(
        "Only this ticket needs a different approver.",
        "corrected_escalation_procedure",
        "support_outsourcing",
    )

    assert result.allowed is False
    assert result.reason == "one_off_correction"


def test_blocks_single_incident_reference():
    result = evaluate(
        "Incident 3f2a9c4e-1b2d-4e5f-8a6b-7c8d9e0f1a2b needs follow-up by email.",
        "incident_pattern",
        "support_outsourcing",
    )

    assert result.allowed is False
    assert result.reason == "single_incident_reference"


def test_rejects_unknown_kind_or_business_line():
    assert evaluate("A repeatable pattern for retail clients.", "random_kind", "support_outsourcing").reason == "kind_not_allowed"
    assert evaluate("A repeatable pattern for retail clients.", "client_preference", "sales").reason == "business_line_not_allowed"


def test_rejects_too_short_and_too_long():
    assert evaluate("short", "client_preference", "support_outsourcing").reason == "fact_too_short"
    assert evaluate("x" * 700, "client_preference", "support_outsourcing").reason == "fact_too_long"


def test_normalize_text_collapses_whitespace_and_case():
    assert normalize_text("  Payroll   TICKETS now  ") == "payroll tickets now"
